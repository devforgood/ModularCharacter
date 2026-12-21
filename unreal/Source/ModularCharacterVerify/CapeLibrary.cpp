#include "CapeLibrary.h"

#include "Components/SkeletalMeshComponent.h"
#include "Engine/Engine.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "GameFramework/WorldSettings.h"
#include "Misc/FileHelper.h"
#include "PhysicsAssetUtils.h"
#include "PhysicsEngine/PhysicsAsset.h"
#include "PhysicsEngine/PhysicsConstraintTemplate.h"
#include "PhysicsEngine/SkeletalBodySetup.h"
#include "Rendering/SkeletalMeshLODRenderData.h"
#include "Rendering/SkeletalMeshRenderData.h"
#include "SkinVertices.h"

namespace
{
	/** Reference pose of a mesh in component space. */
	struct FRest
	{
		const FReferenceSkeleton& Skeleton;
		TArray<FTransform> Global;
		double Height = 0.0;

		explicit FRest(USkeletalMesh* Mesh) : Skeleton(Mesh->GetRefSkeleton())
		{
			FBox Box(ForceInit);
			for (int32 Index = 0; Index < Skeleton.GetRawBoneNum(); ++Index)
			{
				const int32 Parent = Skeleton.GetRawParentIndex(Index);
				const FTransform& Local = Skeleton.GetRawRefBonePose()[Index];
				Global.Add(Parent == INDEX_NONE ? Local : Local * Global[Parent]);
				Box += Global.Last().GetLocation();
			}
			Height = Box.GetSize().Z;
		}

		TArray<int32> Children(int32 Bone) const
		{
			TArray<int32> Found;
			for (int32 Index = Bone + 1; Index < Skeleton.GetRawBoneNum(); ++Index)
			{
				if (Skeleton.GetRawParentIndex(Index) == Bone)
				{
					Found.Add(Index);
				}
			}
			return Found;
		}
	};

	struct FLink
	{
		int32 Bone;
		FVector Start;
		FVector End;
	};

	int32 AddBody(UPhysicsAsset* Asset, FName Bone, EPhysicsType Type, float Mass, const FCapeSettings& Settings)
	{
		FPhysAssetCreateParams Parameters;
		Parameters.bDisableCollisionsByDefault = false;  // on, a new body touches none of the others
		const int32 Index = FPhysicsAssetUtils::CreateNewBody(Asset, Bone, Parameters);
		USkeletalBodySetup* Body = Asset->SkeletalBodySetups[Index];
		Body->AggGeom.EmptyElements();
		Body->PhysicsType = Type;
		Body->CollisionTraceFlag = CTF_UseSimpleAsComplex;
		Body->DefaultInstance.SetMassOverride(Mass, true);
		Body->DefaultInstance.LinearDamping = Settings.LinearDamping;
		Body->DefaultInstance.AngularDamping = Settings.AngularDamping;
		return Index;
	}

	/** Joint between two bodies at a place given in component space; X of Frame is the twist axis. */
	FConstraintInstance& AddJoint(UPhysicsAsset* Asset, const FRest& Rest, FName Name, int32 Child, int32 Parent, const FTransform& Frame)
	{
		const int32 Index = FPhysicsAssetUtils::CreateNewConstraint(Asset, Name);
		FConstraintInstance& Joint = Asset->ConstraintSetup[Index]->DefaultInstance;
		Joint.JointName = Name;
		Joint.ConstraintBone1 = Rest.Skeleton.GetBoneName(Child);
		Joint.ConstraintBone2 = Rest.Skeleton.GetBoneName(Parent);
		Joint.SetRefFrame(EConstraintFrame::Frame1, Frame.GetRelativeTransform(Rest.Global[Child]));
		Joint.SetRefFrame(EConstraintFrame::Frame2, Frame.GetRelativeTransform(Rest.Global[Parent]));
		Joint.SetDisableCollision(true);
		return Joint;
	}

	void FinishJoint(UPhysicsAsset* Asset)
	{
		// What the asset was given above becomes its default profile.
		Asset->ConstraintSetup.Last()->SetDefaultProfile(Asset->ConstraintSetup.Last()->DefaultInstance);
	}

	/** How far the middle line of any simulated box reaches into a capsule of the body it may touch. */
	float DepthInBody(const USkeletalMeshComponent* Component, const TArray<FName>& ChainRoots)
	{
		const UPhysicsAsset* Asset = Component->GetPhysicsAsset();
		double Deepest = 0.0;
		for (int32 Box = 0; Box < Component->Bodies.Num(); ++Box)
		{
			const FKAggregateGeom& Shape = Asset->SkeletalBodySetups[Box]->AggGeom;
			if (Shape.BoxElems.IsEmpty())
			{
				continue;
			}
			const FTransform At = Shape.BoxElems[0].GetTransform() * Component->Bodies[Box]->GetUnrealWorldTransform();
			const FVector Reach = At.GetUnitAxis(EAxis::Z) * Shape.BoxElems[0].Z / 2.0;
			for (int32 Capsule = 0; Capsule < Component->Bodies.Num(); ++Capsule)
			{
				const FKAggregateGeom& Body = Asset->SkeletalBodySetups[Capsule]->AggGeom;
				if (Body.SphylElems.IsEmpty() || !Asset->IsCollisionEnabled(Box, Capsule))
				{
					continue;
				}
				const FTransform Place = Body.SphylElems[0].GetTransform() * Component->Bodies[Capsule]->GetUnrealWorldTransform();
				const FVector Axis = Place.GetUnitAxis(EAxis::Z) * Body.SphylElems[0].Length / 2.0;
				FVector A, B;
				FMath::SegmentDistToSegmentSafe(At.GetLocation() - Reach, At.GetLocation() + Reach, Place.GetLocation() - Axis, Place.GetLocation() + Axis, A, B);
				Deepest = FMath::Max(Deepest, Body.SphylElems[0].Radius - FVector::Dist(A, B));
			}
		}
		return Deepest;
	}

	/** How thick the mesh is around a bone: the distance three quarters of its vertices stay within. */
	TArray<double> BoneRadii(USkeletalMesh* Mesh, const TArray<FLink>& Links)
	{
		TMap<int32, int32> LinkOf;
		for (int32 Index = 0; Index < Links.Num(); ++Index)
		{
			LinkOf.Add(Links[Index].Bone, Index);
		}
		TArray<TArray<double>> Distances;
		Distances.SetNum(Links.Num());
		const FSkeletalMeshLODRenderData& Lod = Mesh->GetResourceForRendering()->LODRenderData[0];
		for (const FSkelMeshRenderSection& Section : Lod.RenderSections)
		{
			for (uint32 Vertex = Section.BaseVertexIndex; Vertex < Section.BaseVertexIndex + Section.NumVertices; ++Vertex)
			{
				int32 Best = 0;
				for (uint32 Slot = 1; Slot < Lod.SkinWeightVertexBuffer.GetMaxBoneInfluences(); ++Slot)
				{
					if (Lod.SkinWeightVertexBuffer.GetBoneWeight(Vertex, Slot) > Lod.SkinWeightVertexBuffer.GetBoneWeight(Vertex, Best))
					{
						Best = Slot;
					}
				}
				if (const int32* Link = LinkOf.Find(Section.BoneMap[Lod.SkinWeightVertexBuffer.GetBoneIndex(Vertex, Best)]))
				{
					Distances[*Link].Add(FMath::PointDistToSegment(
						FVector(Lod.StaticVertexBuffers.PositionVertexBuffer.VertexPosition(Vertex)), Links[*Link].Start, Links[*Link].End));
				}
			}
		}
		TArray<double> Radii;
		for (TArray<double>& Found : Distances)
		{
			Found.Sort();
			Radii.Add(Found.Num() ? Found[Found.Num() * 3 / 4] : 0.0);
		}
		return Radii;
	}
}

bool UCapeLibrary::BuildCapePhysics(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const TArray<FName>& ChainRoots, const FCapeSettings& Settings)
{
	if (!Mesh || !Asset || ChainRoots.IsEmpty())
	{
		return false;
	}
	const FRest Rest(Mesh);
	TArray<TArray<int32>> Chains;
	TSet<int32> Cape;
	for (const FName Root : ChainRoots)
	{
		TArray<int32>& Chain = Chains.AddDefaulted_GetRef();
		for (int32 Bone = Rest.Skeleton.FindRawBoneIndex(Root); Bone != INDEX_NONE;)
		{
			Chain.Add(Bone);
			const TArray<int32> Below = Rest.Children(Bone);
			Bone = Below.IsEmpty() ? INDEX_NONE : Below[0];
		}
		if (Chain.Num() < 2 || Chain.Num() != Chains[0].Num())
		{
			return false;
		}
		Cape.Append(Chain);
	}
	const int32 Rows = Chains[0].Num();
	const int32 Holder = Rest.Skeleton.GetRawParentIndex(Chains[0][0]);

	// A chain's segments; the last goes on as the one before it.
	const auto Joint = [&](int32 Chain, int32 Row)
	{
		if (Row < Rows)
		{
			return Rest.Global[Chains[Chain][Row]].GetLocation();
		}
		return 2.0 * Rest.Global[Chains[Chain][Rows - 1]].GetLocation() - Rest.Global[Chains[Chain][Rows - 2]].GetLocation();
	};

	Asset->SkeletalBodySetups.Empty();
	Asset->ConstraintSetup.Empty();
	Asset->CollisionDisableTable.Empty();
	Asset->UpdateBodySetupIndexMap();

	// The body: every bone line long enough to matter, but no thicker than leaves the cape free at rest.
	TArray<FLink> Links;
	for (int32 Bone = 0; Bone < Rest.Skeleton.GetRawBoneNum(); ++Bone)
	{
		if (Cape.Contains(Bone))
		{
			continue;
		}
		FLink Longest{Bone, Rest.Global[Bone].GetLocation(), Rest.Global[Bone].GetLocation()};
		for (const int32 Child : Rest.Children(Bone))
		{
			const FVector End = Rest.Global[Child].GetLocation();
			if (!Cape.Contains(Child) && FVector::Dist(Longest.Start, End) > FVector::Dist(Longest.Start, Longest.End))
			{
				Longest.End = End;
			}
		}
		if (Bone == Holder || FVector::Dist(Longest.Start, Longest.End) > 0.05 * Rest.Height)
		{
			Links.Add(Longest);
		}
	}
	const TArray<double> Thickness = BoneRadii(Mesh, Links);
	const double Half = Settings.HalfThickness * Rest.Height;  // half the thickness of a cape box
	TArray<int32> BodyIndices;
	for (int32 Index = 0; Index < Links.Num(); ++Index)
	{
		const FLink& Link = Links[Index];
		double Clearance = TNumericLimits<double>::Max();
		for (int32 Chain = 0; Chain < Chains.Num(); ++Chain)
		{
			for (int32 Row = 0; Row < Rows; ++Row)
			{
				FVector A, B;
				FMath::SegmentDistToSegmentSafe(Link.Start, Link.End, Joint(Chain, Row), Joint(Chain, Row + 1), A, B);
				Clearance = FMath::Min(Clearance, FVector::Dist(A, B));
			}
		}
		const double Radius = FMath::Clamp(FMath::Min(Thickness[Index], Clearance - 2.0 * Half), 0.015 * Rest.Height, 0.12 * Rest.Height);
		const int32 Body = AddBody(Asset, Rest.Skeleton.GetBoneName(Link.Bone), PhysType_Kinematic, 10.f, Settings);
		const FVector Along = Link.End - Link.Start;
		const FTransform Capsule(Along.IsNearlyZero() ? FQuat::Identity : FRotationMatrix::MakeFromZ(Along).ToQuat(), (Link.Start + Link.End) / 2.0);
		FKSphylElem Shape(Radius, Along.Size());
		Shape.SetTransform(Capsule.GetRelativeTransform(Rest.Global[Link.Bone]));
		Asset->SkeletalBodySetups[Body]->AggGeom.SphylElems.Add(Shape);
		BodyIndices.Add(Body);
	}

	TArray<TArray<int32>> CapeBodies;
	for (int32 Chain = 0; Chain < Chains.Num(); ++Chain)
	{
		TArray<int32>& Made = CapeBodies.AddDefaulted_GetRef();
		for (int32 Row = 0; Row < Rows; ++Row)
		{
			const FVector Start = Joint(Chain, Row), End = Joint(Chain, Row + 1);
			const FVector Side = Joint(FMath::Min(Chain + 1, Chains.Num() - 1), Row) - Joint(FMath::Max(Chain - 1, 0), Row);
			const double Width = Side.Size() / (FMath::Min(Chain + 1, Chains.Num() - 1) - FMath::Max(Chain - 1, 0));
			const int32 Body = AddBody(Asset, Rest.Skeleton.GetBoneName(Chains[Chain][Row]), PhysType_Simulated, 0.5f, Settings);
			const FTransform Box(FRotationMatrix::MakeFromZX(End - Start, Side).ToQuat(), (Start + End) / 2.0);
			FKBoxElem Shape(0.8 * Width, 2.0 * Half, 0.9 * FVector::Dist(Start, End));
			Shape.SetTransform(Box.GetRelativeTransform(Rest.Global[Chains[Chain][Row]]));
			Asset->SkeletalBodySetups[Body]->AggGeom.BoxElems.Add(Shape);
			Made.Add(Body);
		}
	}
	Asset->UpdateBodySetupIndexMap();

	for (int32 Chain = 0; Chain < Chains.Num(); ++Chain)
	{
		for (int32 Row = 0; Row < Rows; ++Row)
		{
			const FVector Start = Joint(Chain, Row);
			const FVector Side = Joint(FMath::Min(Chain + 1, Chains.Num() - 1), Row) - Joint(FMath::Max(Chain - 1, 0), Row);
			const int32 Bone = Chains[Chain][Row];
			const FName Name = Rest.Skeleton.GetBoneName(Bone);
			// X runs down the chain and Y sideways: swing 2 is towards and away from the body. Its limit is the same
			// both ways, so the parent's frame is turned to the middle of the range wanted.
			const float Out = Row ? 25.f : 70.f, In = Row ? Settings.InwardBelow : Settings.Inward;
			const FTransform Frame(FRotationMatrix::MakeFromXY(Joint(Chain, Row + 1) - Start, Side).ToQuat(), Start);
			const FVector Away = FVector::CrossProduct(Side, FVector::UpVector).GetSafeNormal();
			const float Sign = FVector::DotProduct(FQuat(Frame.GetUnitAxis(EAxis::Y), 0.1).RotateVector(Frame.GetUnitAxis(EAxis::X)), Away)
				> FVector::DotProduct(Frame.GetUnitAxis(EAxis::X), Away) ? 1.f : -1.f;
			const int32 Above = Row ? Chains[Chain][Row - 1] : Holder;
			FConstraintInstance& Hinge = AddJoint(Asset, Rest, Name, Bone, Above, Frame);
			const FTransform Middle(FQuat(Frame.GetUnitAxis(EAxis::Y), FMath::DegreesToRadians(Sign * (Out - In) / 2.f)) * Frame.GetRotation(), Start);
			Hinge.SetRefFrame(EConstraintFrame::Frame2, Middle.GetRelativeTransform(Rest.Global[Above]));
			Hinge.SetLinearLimits(LCM_Locked, LCM_Locked, LCM_Locked, 0.f);
			Hinge.SetAngularSwing1Limit(ACM_Limited, Row ? 10.f : 15.f);
			Hinge.SetAngularSwing2Limit(ACM_Limited, (Out + In) / 2.f);
			Hinge.SetAngularTwistLimit(ACM_Limited, 10.f);
			FinishJoint(Asset);
			if (Chain + 1 < Chains.Num() && Settings.TieSlack >= 0.f)
			{
				const FVector Low = Joint(Chain, Row + 1), Beside = Joint(Chain + 1, Row + 1);
				const FTransform Between(FRotationMatrix::MakeFromX(Beside - Low).ToQuat(), (Low + Beside) / 2.0);
				FConstraintInstance& Tie = AddJoint(Asset, Rest, FName(Name.ToString() + TEXT("_tie")), Chains[Chain + 1][Row], Bone, Between);
				Tie.SetLinearLimits(LCM_Limited, LCM_Limited, LCM_Limited, Settings.TieSlack * FVector::Dist(Low, Beside));
				Tie.SetAngularSwing1Limit(ACM_Free, 0.f);
				Tie.SetAngularSwing2Limit(ACM_Free, 0.f);
				Tie.SetAngularTwistLimit(ACM_Free, 0.f);
				FinishJoint(Asset);
			}
		}
	}

	// The cape does not collide with itself, nor where it is fastened; the body does not collide with the body.
	const int32 HolderBody = Asset->FindBodyIndex(Rest.Skeleton.GetBoneName(Holder));
	TArray<int32> AllCape;
	for (const TArray<int32>& Made : CapeBodies)
	{
		AllCape.Append(Made);
		Asset->DisableCollision(Made[0], HolderBody);
	}
	for (int32 A = 0; A < AllCape.Num(); ++A)
	{
		for (int32 B = A + 1; B < AllCape.Num(); ++B)
		{
			Asset->DisableCollision(AllCape[A], AllCape[B]);
		}
	}
	for (int32 A = 0; A < BodyIndices.Num(); ++A)
	{
		for (int32 B = A + 1; B < BodyIndices.Num(); ++B)
		{
			Asset->DisableCollision(BodyIndices[A], BodyIndices[B]);
		}
	}
	for (USkeletalBodySetup* Body : Asset->SkeletalBodySetups)
	{
		Body->InvalidatePhysicsData();
		Body->CreatePhysicsMeshes();
	}
	Asset->SolverSettings.PositionIterations = Settings.PositionIterations;
	Asset->UpdateBoundsBodiesArray();
	Asset->MarkPackageDirty();
	return true;
}

void FCapeTrialProxy::PreUpdate(UAnimInstance* Instance, float DeltaSeconds)
{
	FAnimInstanceProxy::PreUpdate(Instance, DeltaSeconds);
	Turns = CastChecked<UCapeTrialInstance>(Instance)->Turns;
}

bool FCapeTrialProxy::Evaluate(FPoseContext& Output)
{
	Output.ResetToRefPose();
	const FBoneContainer& Bones = Output.Pose.GetBoneContainer();
	for (const TPair<FName, FQuat>& Turn : Turns)
	{
		const FCompactPoseBoneIndex Bone = Bones.MakeCompactPoseIndex(FMeshPoseBoneIndex(Bones.GetPoseBoneIndexForBoneName(Turn.Key)));
		if (Bone == INDEX_NONE)
		{
			continue;
		}
		// The turn is about the component's axes as the parent stands in the reference pose.
		FQuat Parent = FQuat::Identity;
		for (FCompactPoseBoneIndex Above = Bones.GetParentBoneIndex(Bone); Above != INDEX_NONE; Above = Bones.GetParentBoneIndex(Above))
		{
			Parent = Bones.GetRefPoseTransform(Above).GetRotation() * Parent;
		}
		FTransform& Local = Output.Pose[Bone];
		Local.SetRotation((Parent.Inverse() * Turn.Value * Parent * Local.GetRotation()).GetNormalized());
	}
	return true;
}

int32 UCapeLibrary::RunCapeTrial(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const FCapeTrialBones& Bones, bool bSimulate,
	int32 EveryNth, const FString& Folder, TArray<float>& Depths)
{
	if (!Mesh || !Asset || EveryNth < 1)
	{
		return 0;
	}
	UWorld* World = UWorld::CreateWorld(EWorldType::Game, false, TEXT("CapeTrial"));
	FWorldContext& Context = GEngine->CreateNewWorldContext(EWorldType::Game);
	Context.SetCurrentWorld(World);
	World->InitializeActorsForPlay(FURL());
	World->BeginPlay();
	World->GetWorldSettings()->NotifyBeginPlay();  // a game mode would; there is none here

	AActor* Actor = World->SpawnActor<AActor>();
	USkeletalMeshComponent* Component = NewObject<USkeletalMeshComponent>(Actor);
	Actor->SetRootComponent(Component);
	Component->SetSkeletalMesh(Mesh);
	Component->SetPhysicsAsset(Asset);
	Component->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
	Component->SetCollisionProfileName(TEXT("PhysicsActor"));
	Component->KinematicBonesUpdateType = EKinematicBonesUpdateToPhysics::SkipSimulatingBones;
	Component->RegisterComponent();
	Component->SetAnimInstanceClass(UCapeTrialInstance::StaticClass());
	UCapeTrialInstance* Pose = Cast<UCapeTrialInstance>(Component->GetAnimInstance());
	if (bSimulate)
	{
		for (const FName Root : Bones.ChainRoots)
		{
			Component->SetAllBodiesBelowSimulatePhysics(Root, true);
			Component->SetAllBodiesBelowPhysicsBlendWeight(Root, 1.f);
		}
	}

	const float Step = 1.f / 60.f;
	FVector Place = FVector::ZeroVector;
	float Speed = 0.f;
	int32 Written = 0;
	const auto Ease = [](float Time, float From, float To) { return FMath::SmoothStep(From, To, Time); };
	for (int32 Index = 0; Index <= 570 && Pose; ++Index)
	{
		const float Time = Index * Step;
		// Stand; run at 4 m/s from 1 s to 3 s; stop; bow from 4.5 s to 6 s; turn about at 7 s; stand.
		const float Wanted = Time > 1.f && Time < 3.f ? 400.f : 0.f;
		Speed = FMath::FInterpConstantTo(Speed, Wanted, Step, 1600.f);
		Place.Y += Speed * Step;  // the character faces +Y in Unreal
		const float Yaw = 180.f * Ease(Time, 7.f, 7.4f);
		const float Bow = 45.f * (Ease(Time, 4.5f, 5.f) - Ease(Time, 6.f, 6.5f));
		const float Swing = Speed / 400.f * FMath::Sin((Time - 1.f) * 2.f * PI * 1.6f);
		Pose->Turns.Reset();
		const auto Lean = [&](FName Bone, float Degrees) { Pose->Turns.Add(Bone, FQuat(FVector::XAxisVector, FMath::DegreesToRadians(Degrees))); };
		for (const FName Bone : Bones.Spine)
		{
			Lean(Bone, -Bow / Bones.Spine.Num());
		}
		Lean(Bones.LeftThigh, 35.f * Swing);
		Lean(Bones.RightThigh, -35.f * Swing);
		Lean(Bones.LeftCalf, -40.f * FMath::Max(0.f, -Swing) - 10.f * Speed / 400.f);
		Lean(Bones.RightCalf, -40.f * FMath::Max(0.f, Swing) - 10.f * Speed / 400.f);
		Actor->SetActorLocationAndRotation(Place, FRotator(0.f, Yaw, 0.f), false, nullptr, ETeleportType::None);
		World->Tick(LEVELTICK_All, Step);
		++GFrameCounter;
		Depths.Add(DepthInBody(Component, Bones.ChainRoots));
		if (Index % EveryNth == 0)
		{
			if (Folder.IsEmpty())
			{
				++Written;
				continue;
			}
			TArray<FVector3f> Vertices, Joints;
			for (const FTransform& Bone : Component->GetComponentSpaceTransforms())
			{
				Joints.Add(FVector3f(Bone.GetLocation()));
			}
			const auto Save = [&](const TArray<FVector3f>& Points, const TCHAR* Kind)
			{
				return FFileHelper::SaveArrayToFile(TArrayView<const uint8>(reinterpret_cast<const uint8*>(Points.GetData()),
					Points.Num() * sizeof(FVector3f)), *FString::Printf(TEXT("%s/%s_%03d.f32"), *Folder, Kind, Written));
			};
			if (!SkinVertices(Component, Vertices) || !Save(Vertices, TEXT("frame")) || !Save(Joints, TEXT("bones")))
			{
				break;
			}
			++Written;
		}
	}
	World->EndPlay(EEndPlayReason::Quit);
	GEngine->DestroyWorldContext(World);
	World->DestroyWorld(false);
	return Written;
}
