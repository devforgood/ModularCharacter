#include "CapeLibrary.h"

#include "Animation/AnimSequence.h"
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

	/**
	 * For every two boxes of different cloths, the second within the outline of the first or beside it: whether it is
	 * in front of the first. A pair that changes sides has come through.
	 */
	TMap<FIntPoint, bool> BoxesOver(const USkeletalMeshComponent* Component)
	{
		const UPhysicsAsset* Asset = Component->GetPhysicsAsset();
		TMap<FIntPoint, bool> Found;
		const auto Box = [&](int32 Index) -> const FKBoxElem*
		{
			const TArray<FKBoxElem>& Boxes = Asset->SkeletalBodySetups[Index]->AggGeom.BoxElems;
			return Boxes.IsEmpty() ? nullptr : &Boxes[0];
		};
		for (int32 A = 0; A < Component->Bodies.Num(); ++A)
		{
			for (int32 B = 0; B < Component->Bodies.Num(); ++B)
			{
				if (A == B || !Box(A) || !Box(B) || !Asset->IsCollisionEnabled(A, B))
				{
					continue;
				}
				const FTransform First = Box(A)->GetTransform() * Component->Bodies[A]->GetUnrealWorldTransform();
				const FTransform Second = Box(B)->GetTransform() * Component->Bodies[B]->GetUnrealWorldTransform();
				const FVector At = First.InverseTransformPosition(Second.GetLocation());
				// At the start any pair is taken down, so that one that meets later has a side it came from.
				if (Component->GetWorld()->GetTimeSeconds() < 0.05f
					|| (FMath::Abs(At.X) < Box(A)->X / 2.0 && FMath::Abs(At.Z) < Box(A)->Z / 2.0 && FMath::Abs(At.Y) > 1.0))
				{
					Found.Add(FIntPoint(A, B), At.Y > 0.0);
				}
			}
		}
		return Found;
	}

	/** How thick the mesh is around a bone: the distance that share of its vertices stay within. */
	TArray<double> BoneRadii(USkeletalMesh* Mesh, const TArray<FLink>& Links, float Covered)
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
			Radii.Add(Found.Num() ? Found[FMath::Min(int32(Found.Num() * Covered), Found.Num() - 1)] : 0.0);
		}
		return Radii;
	}
}

namespace
{
	/** The chains of one cloth and where they hang at rest. */
	struct FChains
	{
		const FCapeCloth& Cloth;
		TArray<TArray<int32>> Bones;
		int32 Rows = 0;
		int32 Holder = INDEX_NONE;
		double Half = 0.0;  // half the thickness of a box
		TArray<TArray<int32>> Bodies;

		explicit FChains(const FCapeCloth& InCloth) : Cloth(InCloth) {}

		bool Find(const FRest& Rest)
		{
			for (const FName Root : Cloth.ChainRoots)
			{
				TArray<int32>& Chain = Bones.AddDefaulted_GetRef();
				for (int32 Bone = Rest.Skeleton.FindRawBoneIndex(Root); Bone != INDEX_NONE;)
				{
					Chain.Add(Bone);
					const TArray<int32> Below = Rest.Children(Bone);
					Bone = Below.IsEmpty() ? INDEX_NONE : Below[0];
				}
				if (Chain.Num() < 2 || Chain.Num() != Bones[0].Num())
				{
					return false;
				}
			}
			if (Bones.Num() < 2)
			{
				return false;
			}
			Rows = Bones[0].Num();
			Holder = Rest.Skeleton.GetRawParentIndex(Bones[0][0]);
			Half = Cloth.Settings.HalfThickness * Rest.Height;
			return Holder != INDEX_NONE;
		}

		/** A chain's joints; its last segment goes on as the one before it. */
		FVector Joint(const FRest& Rest, int32 Chain, int32 Row) const
		{
			if (Row < Rows)
			{
				return Rest.Global[Bones[Chain][Row]].GetLocation();
			}
			return 2.0 * Rest.Global[Bones[Chain][Rows - 1]].GetLocation() - Rest.Global[Bones[Chain][Rows - 2]].GetLocation();
		}

		/** From the chain before to the chain after, per step between chains. */
		FVector Side(const FRest& Rest, int32 Chain, int32 Row) const
		{
			const int32 Count = Bones.Num();
			if (Cloth.bClosed)
			{
				return (Joint(Rest, (Chain + 1) % Count, Row) - Joint(Rest, (Chain + Count - 1) % Count, Row)) / 2.0;
			}
			const int32 After = FMath::Min(Chain + 1, Count - 1), Before = FMath::Max(Chain - 1, 0);
			return (Joint(Rest, After, Row) - Joint(Rest, Before, Row)) / (After - Before);
		}
	};

	void AddBoxes(UPhysicsAsset* Asset, const FRest& Rest, FChains& Chains)
	{
		for (int32 Chain = 0; Chain < Chains.Bones.Num(); ++Chain)
		{
			TArray<int32>& Made = Chains.Bodies.AddDefaulted_GetRef();
			for (int32 Row = 0; Row < Chains.Rows; ++Row)
			{
				const FVector Start = Chains.Joint(Rest, Chain, Row), End = Chains.Joint(Rest, Chain, Row + 1);
				const FVector Side = Chains.Side(Rest, Chain, Row);
				const int32 Bone = Chains.Bones[Chain][Row];
				const int32 Body = AddBody(Asset, Rest.Skeleton.GetBoneName(Bone), PhysType_Simulated, Chains.Cloth.Settings.Mass, Chains.Cloth.Settings);
				const FTransform Box(FRotationMatrix::MakeFromZX(End - Start, Side).ToQuat(), (Start + End) / 2.0);
				FKBoxElem Shape(Chains.Cloth.Settings.BoxWidth * Side.Size(), 2.0 * Chains.Half, 0.9 * FVector::Dist(Start, End));
				Shape.SetTransform(Box.GetRelativeTransform(Rest.Global[Bone]));
				Asset->SkeletalBodySetups[Body]->AggGeom.BoxElems.Add(Shape);
				Made.Add(Body);
			}
		}
	}

	void AddJoints(UPhysicsAsset* Asset, const FRest& Rest, const FChains& Chains, const TArray<FLink>& Links)
	{
		const FCapeSettings& Settings = Chains.Cloth.Settings;
		const FVector Center = Rest.Global[Chains.Holder].GetLocation();
		const int32 Count = Chains.Bones.Num();
		for (int32 Chain = 0; Chain < Count; ++Chain)
		{
			for (int32 Row = 0; Row < Chains.Rows; ++Row)
			{
				const FVector Start = Chains.Joint(Rest, Chain, Row);
				const int32 Bone = Chains.Bones[Chain][Row];
				const FName Name = Rest.Skeleton.GetBoneName(Bone);
				// X runs down the chain and Y sideways: swing 2 is towards and away from the body. Its limit is the same
				// both ways, so the parent's frame is turned to the middle of the range wanted.
				const FVector Away = (Start - Center).GetSafeNormal2D();
				// The character faces +Y.
				const float Root = Settings.OutwardInFront < 0.f ? Settings.Outward
					: FMath::Lerp(Settings.Outward, Settings.OutwardInFront, FMath::Max(0.f, float(Away.Y)));
				const float Out = Row ? Settings.OutwardBelow : Root, In = Row ? Settings.InwardBelow : Settings.Inward;
				const FTransform Frame(FRotationMatrix::MakeFromXY(Chains.Joint(Rest, Chain, Row + 1) - Start, Chains.Side(Rest, Chain, Row)).ToQuat(), Start);
				const float Sign = FVector::DotProduct(FQuat(Frame.GetUnitAxis(EAxis::Y), 0.1).RotateVector(Frame.GetUnitAxis(EAxis::X)), Away)
					> FVector::DotProduct(Frame.GetUnitAxis(EAxis::X), Away) ? 1.f : -1.f;
				const int32 Above = Row ? Chains.Bones[Chain][Row - 1] : Chains.Holder;
				FConstraintInstance& Hinge = AddJoint(Asset, Rest, Name, Bone, Above, Frame);
				const FTransform Middle(FQuat(Frame.GetUnitAxis(EAxis::Y), FMath::DegreesToRadians(Sign * (Out - In) / 2.f)) * Frame.GetRotation(), Start);
				Hinge.SetRefFrame(EConstraintFrame::Frame2, Middle.GetRelativeTransform(Rest.Global[Above]));
				Hinge.SetLinearLimits(LCM_Locked, LCM_Locked, LCM_Locked, 0.f);
				Hinge.SetAngularSwing1Limit(ACM_Limited, Settings.Sideways * (Row ? 1.f : 1.5f));
				Hinge.SetAngularSwing2Limit(ACM_Limited, (Out + In) / 2.f);
				Hinge.SetAngularTwistLimit(ACM_Limited, Settings.Sideways);
				FinishJoint(Asset);
				if (Settings.LegSlack >= 0.f && Away.Y > -0.2)
				{
					const FVector Low = Chains.Joint(Rest, Chain, Row + 1);
					for (const FLink& Link : Links)
					{
						// Thighs hang down from the same bone. A chain in the middle goes with neither.
						const bool bThigh = Rest.Skeleton.GetRawParentIndex(Link.Bone) == Chains.Holder && Link.End.Z < Link.Start.Z - 0.1 * Rest.Height;
						if (bThigh && Low.Z > Link.End.Z - 0.05 * Rest.Height && (Link.Start.X - Center.X) * Away.X > 0.0 && FMath::Abs(Away.X) > 0.3)
						{
							FConstraintInstance& Leg = AddJoint(Asset, Rest, FName(Name.ToString() + TEXT("_leg")), Bone, Link.Bone, FTransform(Low));
							Leg.SetDisableCollision(false);
							const float Slack = Settings.LegSlack * Rest.Height;
							Leg.SetLinearLimits(LCM_Limited, LCM_Limited, LCM_Limited, Slack);
							Leg.SetAngularSwing1Limit(ACM_Free, 0.f);
							Leg.SetAngularSwing2Limit(ACM_Free, 0.f);
							Leg.SetAngularTwistLimit(ACM_Free, 0.f);
							FinishJoint(Asset);
						}
					}
				}
				if ((Chain + 1 < Count || Chains.Cloth.bClosed) && Settings.TieSlack >= 0.f)
				{
					const int32 Next = (Chain + 1) % Count;
					const FVector Low = Chains.Joint(Rest, Chain, Row + 1), Beside = Chains.Joint(Rest, Next, Row + 1);
					const FTransform Between(FRotationMatrix::MakeFromX(Beside - Low).ToQuat(), (Low + Beside) / 2.0);
					FConstraintInstance& Tie = AddJoint(Asset, Rest, FName(Name.ToString() + TEXT("_tie")), Chains.Bones[Next][Row], Bone, Between);
					Tie.SetLinearLimits(LCM_Limited, LCM_Limited, LCM_Limited, Settings.TieSlack * FVector::Dist(Low, Beside));
					Tie.SetAngularSwing1Limit(ACM_Free, 0.f);
					Tie.SetAngularSwing2Limit(ACM_Free, 0.f);
					Tie.SetAngularTwistLimit(ACM_Free, 0.f);
					FinishJoint(Asset);
				}
			}
		}
	}
}

bool UCapeLibrary::BuildCapePhysics(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const TArray<FCapeCloth>& Cloths)
{
	if (!Mesh || !Asset || Cloths.IsEmpty())
	{
		return false;
	}
	const FRest Rest(Mesh);
	TArray<FChains> All;
	TSet<int32> ClothBones, Holders;
	int32 Iterations = 1;
	float Covered = 0.f;
	for (const FCapeCloth& Cloth : Cloths)
	{
		FChains& Chains = All.Emplace_GetRef(Cloth);
		if (!Chains.Find(Rest))
		{
			return false;
		}
		for (const TArray<int32>& Chain : Chains.Bones)
		{
			ClothBones.Append(Chain);
		}
		Holders.Add(Chains.Holder);
		Iterations = FMath::Max(Iterations, Cloth.Settings.PositionIterations);
		Covered = FMath::Max(Covered, Cloth.Settings.BodyCovered);
	}

	Asset->SkeletalBodySetups.Empty();
	Asset->ConstraintSetup.Empty();
	Asset->CollisionDisableTable.Empty();
	Asset->UpdateBodySetupIndexMap();

	// The body: every bone line long enough to matter, but no thicker than leaves the cloth free at rest.
	TArray<FLink> Links;
	for (int32 Bone = 0; Bone < Rest.Skeleton.GetRawBoneNum(); ++Bone)
	{
		if (ClothBones.Contains(Bone))
		{
			continue;
		}
		FLink Longest{Bone, Rest.Global[Bone].GetLocation(), Rest.Global[Bone].GetLocation()};
		for (const int32 Child : Rest.Children(Bone))
		{
			const FVector End = Rest.Global[Child].GetLocation();
			if (!ClothBones.Contains(Child) && FVector::Dist(Longest.Start, End) > FVector::Dist(Longest.Start, Longest.End))
			{
				Longest.End = End;
			}
		}
		if (Holders.Contains(Bone) || FVector::Dist(Longest.Start, Longest.End) > 0.05 * Rest.Height)
		{
			Links.Add(Longest);
		}
	}
	const TArray<double> Thickness = BoneRadii(Mesh, Links, Covered);
	TArray<int32> BodyIndices;
	for (int32 Index = 0; Index < Links.Num(); ++Index)
	{
		const FLink& Link = Links[Index];
		double Clearance = TNumericLimits<double>::Max();
		for (const FChains& Chains : All)
		{
			for (int32 Chain = 0; Chain < Chains.Bones.Num(); ++Chain)
			{
				// The first boxes lie on the hips or shoulders and do not count: they do not touch what hangs on
				// the same bone.
				const bool bBeside = Chains.Holder == Link.Bone || Rest.Skeleton.GetRawParentIndex(Link.Bone) == Chains.Holder;
				for (int32 Row = bBeside ? 1 : 0; Row < Chains.Rows; ++Row)
				{
					FVector A, B;
					FMath::SegmentDistToSegmentSafe(Link.Start, Link.End, Chains.Joint(Rest, Chain, Row), Chains.Joint(Rest, Chain, Row + 1), A, B);
					Clearance = FMath::Min(Clearance, FVector::Dist(A, B) - 2.0 * Chains.Half);
				}
			}
		}
		const double Radius = FMath::Clamp(FMath::Min(Thickness[Index], Clearance), 0.015 * Rest.Height, 0.12 * Rest.Height);
		const int32 Body = AddBody(Asset, Rest.Skeleton.GetBoneName(Link.Bone), PhysType_Kinematic, 10.f, FCapeSettings());
		const FVector Along = Link.End - Link.Start;
		const FTransform Capsule(Along.IsNearlyZero() ? FQuat::Identity : FRotationMatrix::MakeFromZ(Along).ToQuat(), (Link.Start + Link.End) / 2.0);
		FKSphylElem Shape(Radius, Along.Size());
		Shape.SetTransform(Capsule.GetRelativeTransform(Rest.Global[Link.Bone]));
		Asset->SkeletalBodySetups[Body]->AggGeom.SphylElems.Add(Shape);
		BodyIndices.Add(Body);
	}
	for (FChains& Chains : All)
	{
		AddBoxes(Asset, Rest, Chains);
	}
	Asset->UpdateBodySetupIndexMap();
	for (const FChains& Chains : All)
	{
		AddJoints(Asset, Rest, Chains, Links);
	}

	// A cloth does not collide with itself, nor where it is fastened; the body does not collide with the body.
	const auto DisableAmong = [Asset](const TArray<int32>& Bodies)
	{
		for (int32 A = 0; A < Bodies.Num(); ++A)
		{
			for (int32 B = A + 1; B < Bodies.Num(); ++B)
			{
				Asset->DisableCollision(Bodies[A], Bodies[B]);
			}
		}
	};
	DisableAmong(BodyIndices);
	for (const FChains& Chains : All)
	{
		TArray<int32> Own;
		for (const TArray<int32>& Made : Chains.Bodies)
		{
			Own.Append(Made);
			for (int32 Index = 0; Index < Links.Num(); ++Index)
			{
				if (Links[Index].Bone == Chains.Holder || Rest.Skeleton.GetRawParentIndex(Links[Index].Bone) == Chains.Holder)
				{
					Asset->DisableCollision(Made[0], BodyIndices[Index]);
				}
			}
		}
		DisableAmong(Own);
	}
	for (USkeletalBodySetup* Body : Asset->SkeletalBodySetups)
	{
		Body->InvalidatePhysicsData();
		Body->CreatePhysicsMeshes();
	}
	Asset->SolverSettings.PositionIterations = Iterations;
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

int32 UCapeLibrary::RunCapeTrial(USkeletalMesh* Mesh, UPhysicsAsset* Asset, UAnimSequence* Animation, const FCapeTrialBones& Bones, bool bSimulate,
	int32 EveryNth, const FString& Folder, TArray<float>& Depths, TArray<int32>& Crossed)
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
	UCapeTrialInstance* Pose = nullptr;
	if (Animation)
	{
		Component->PlayAnimation(Animation, false);
	}
	else
	{
		Component->SetAnimInstanceClass(UCapeTrialInstance::StaticClass());
		Pose = Cast<UCapeTrialInstance>(Component->GetAnimInstance());
	}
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
	TMap<FIntPoint, bool> AtStart;
	const auto Ease = [](float Time, float From, float To) { return FMath::SmoothStep(From, To, Time); };
	const int32 Steps = Animation ? FMath::FloorToInt32(Animation->GetPlayLength() / Step) : 570;
	for (int32 Index = 0; Index <= Steps && (Animation || Pose); ++Index)
	{
		if (Pose)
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
		}
		const int32 Substeps = FMath::Max(1, Bones.Substeps);
		for (int32 Part = 0; Part < Substeps; ++Part)
		{
			World->Tick(LEVELTICK_All, Step / Substeps);
			++GFrameCounter;
		}
		Depths.Add(DepthInBody(Component, Bones.ChainRoots));
		if (Index == 0)
		{
			AtStart = BoxesOver(Component);
		}
		int32 Through = 0;
		for (const TPair<FIntPoint, bool>& Now : BoxesOver(Component))
		{
			const bool* Before = AtStart.Find(Now.Key);
			Through += Before ? *Before != Now.Value : 0;
		}
		Crossed.Add(Through);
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
