#include "VerifyLibrary.h"

#include "RenderingThread.h"
#include "ShaderCompiler.h"
#include "SkinVertices.h"

#include "Animation/AnimSequence.h"
#include "Animation/MorphTarget.h"
#include "AssetCompilingManager.h"
#include "Components/PoseableMeshComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Editor.h"
#include "Engine/SkeletalMesh.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "Misc/FileHelper.h"
#include "Modules/ModuleManager.h"
#include "Rendering/SkeletalMeshLODRenderData.h"
#include "Rendering/SkeletalMeshRenderData.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, ModularCharVerify)

namespace
{
	const FSkeletalMeshLODRenderData* GetLod(USkeletalMesh* Mesh)
	{
		if (!Mesh)
		{
			return nullptr;
		}
		FAssetCompilingManager::Get().FinishAllCompilation();
		const FSkeletalMeshRenderData* Data = Mesh->GetResourceForRendering();
		return Data && Data->LODRenderData.Num() > 0 ? &Data->LODRenderData[0] : nullptr;
	}

	/** An actor in the editor world that goes away with this object. */
	struct FScopedActor
	{
		AActor* Actor = nullptr;

		FScopedActor()
		{
			FActorSpawnParameters Parameters;
			Parameters.ObjectFlags = RF_Transient;
			Actor = GEditor->GetEditorWorldContext().World()->SpawnActor<AActor>(Parameters);
		}
		~FScopedActor() { Actor->Destroy(); }

		template <typename T>
		T* Add(USkeletalMesh* Mesh)
		{
			T* Component = NewObject<T>(Actor, NAME_None, RF_Transient);
			Component->SetSkinnedAssetAndUpdate(Mesh);
			Component->RegisterComponent();
			return Component;
		}
	};
}

/** Reference pose vertices with the component's active morph targets, through its bone matrices. */
bool SkinVertices(USkeletalMeshComponent* Component, TArray<FVector3f>& Out)
{
	USkeletalMesh* Mesh = Component->GetSkeletalMeshAsset();
	const FSkeletalMeshLODRenderData* Lod = GetLod(Mesh);
	if (!Lod)
	{
		return false;
	}
	const FPositionVertexBuffer& Positions = Lod->StaticVertexBuffers.PositionVertexBuffer;
	const FSkinWeightVertexBuffer& Weights = Lod->SkinWeightVertexBuffer;
	const uint32 Count = Positions.GetNumVertices();
	if (Count == 0 || !Positions.GetVertexData() || !Weights.GetDataVertexBuffer()->GetWeightData())
	{
		return false;
	}
	TArray<FVector3f> Rest;
	Rest.SetNumUninitialized(Count);
	for (uint32 Index = 0; Index < Count; ++Index)
	{
		Rest[Index] = Positions.VertexPosition(Index);
	}
	for (const auto& Active : Component->ActiveMorphTargets)
	{
		const float Weight = Component->MorphTargetWeights[Active.Value];
		for (const FMorphTargetDelta& Delta : Active.Key->GetMorphTargetDeltas(0))
		{
			Rest[Delta.SourceIdx] += Delta.PositionDelta * Weight;
		}
	}
	TArray<FMatrix44f> Matrices;
	Component->GetCurrentRefToLocalMatrices(Matrices, 0);
	Out.SetNumZeroed(Count);
	for (const FSkelMeshRenderSection& Section : Lod->RenderSections)
	{
		for (uint32 Index = Section.BaseVertexIndex; Index < Section.BaseVertexIndex + Section.NumVertices; ++Index)
		{
			FVector3f Sum = FVector3f::ZeroVector;
			float Total = 0.f;
			for (uint32 Slot = 0; Slot < Weights.GetMaxBoneInfluences(); ++Slot)
			{
				const float Weight = Weights.GetBoneWeight(Index, Slot);
				if (Weight > 0.f)
				{
					const int32 Bone = Section.BoneMap[Weights.GetBoneIndex(Index, Slot)];
					Sum += FVector3f(Matrices[Bone].TransformPosition(Rest[Index])) * Weight;
					Total += Weight;
				}
			}
			Out[Index] = Total > 0.f ? Sum / Total : Rest[Index];
		}
	}
	return true;
}

void UVerifyLibrary::GetReferenceBones(USkeletalMesh* Mesh, TArray<FName>& Names, TArray<FName>& Parents, TArray<FVector>& Heads)
{
	if (!Mesh)
	{
		return;
	}
	const FReferenceSkeleton& Skeleton = Mesh->GetRefSkeleton();
	TArray<FTransform> Global;
	for (int32 Index = 0; Index < Skeleton.GetRawBoneNum(); ++Index)
	{
		const int32 Parent = Skeleton.GetRawParentIndex(Index);
		const FTransform& Local = Skeleton.GetRawRefBonePose()[Index];
		Global.Add(Parent == INDEX_NONE ? Local : Local * Global[Parent]);
		Names.Add(Skeleton.GetBoneName(Index));
		Parents.Add(Parent == INDEX_NONE ? NAME_None : Skeleton.GetBoneName(Parent));
		Heads.Add(Global.Last().GetLocation());
	}
}

bool UVerifyLibrary::GetMeshCounts(USkeletalMesh* Mesh, int32& Triangles, int32& Vertices, int32& BoneInfluences)
{
	const FSkeletalMeshLODRenderData* Lod = GetLod(Mesh);
	if (!Lod)
	{
		return false;
	}
	Triangles = Lod->GetTotalFaces();
	Vertices = Lod->GetNumVertices();
	BoneInfluences = 0;
	const FSkinWeightVertexBuffer& Weights = Lod->SkinWeightVertexBuffer;
	for (int32 Index = 0; Index < Vertices; ++Index)
	{
		int32 Used = 0;
		for (uint32 Slot = 0; Slot < Weights.GetMaxBoneInfluences(); ++Slot)
		{
			Used += Weights.GetBoneWeight(Index, Slot) > 0 ? 1 : 0;
		}
		BoneInfluences = FMath::Max(BoneInfluences, Used);
	}
	return true;
}

double UVerifyLibrary::GetSignedVolume(USkeletalMesh* Mesh)
{
	const FSkeletalMeshLODRenderData* Lod = GetLod(Mesh);
	if (!Lod)
	{
		return 0.0;
	}
	const FPositionVertexBuffer& Positions = Lod->StaticVertexBuffers.PositionVertexBuffer;
	TArray<uint32> Indices;
	Lod->MultiSizeIndexContainer.GetIndexBuffer(Indices);
	double Sum = 0.0;
	for (int32 Index = 0; Index + 2 < Indices.Num(); Index += 3)
	{
		const FVector A(Positions.VertexPosition(Indices[Index]));
		const FVector B(Positions.VertexPosition(Indices[Index + 1]));
		const FVector C(Positions.VertexPosition(Indices[Index + 2]));
		Sum += FVector::DotProduct(A, FVector::CrossProduct(B, C));
	}
	return Sum / 6.0;
}

bool UVerifyLibrary::WritePosedVertices(USkeletalMesh* Mesh, USkeletalMesh* Leader, const TMap<FName, float>& Morphs,
	const TArray<FName>& Bones, const TArray<FVector>& Offsets, const TArray<FQuat>& Rotations, const FString& File)
{
	if (!GetLod(Mesh) || Bones.Num() != Offsets.Num() || Bones.Num() != Rotations.Num())
	{
		return false;
	}
	FScopedActor Scope;
	UPoseableMeshComponent* Pose = Scope.Add<UPoseableMeshComponent>(Leader ? Leader : Mesh);
	for (int32 Index = 0; Index < Bones.Num(); ++Index)
	{
		if (Pose->GetBoneIndex(Bones[Index]) == INDEX_NONE)
		{
			return false;
		}
		FTransform Bone = Pose->GetBoneTransformByName(Bones[Index], EBoneSpaces::ComponentSpace);
		Bone.SetRotation(Rotations[Index] * Bone.GetRotation());
		Bone.AddToTranslation(Offsets[Index]);
		Pose->SetBoneTransformByName(Bones[Index], Bone, EBoneSpaces::ComponentSpace);
	}
	Pose->RefreshBoneTransforms();
	USkeletalMeshComponent* Component = Scope.Add<USkeletalMeshComponent>(Mesh);
	Component->SetLeaderPoseComponent(Pose, true);
	for (const TPair<FName, float>& Morph : Morphs)
	{
		Component->SetMorphTarget(Morph.Key, Morph.Value);
	}
	// A leader that is not a USkeletalMeshComponent hands over no curves, so the
	// component's own values are made active here the way the engine does.
	Component->ActiveMorphTargets.Reset();
	Component->MorphTargetWeights.SetNumZeroed(Mesh->GetMorphTargets().Num());
	for (const TPair<FName, float>& Morph : Component->GetMorphTargetCurves())
	{
		int32 Index = INDEX_NONE;
		if (const UMorphTarget* Target = Mesh->FindMorphTargetAndIndex(Morph.Key, Index))
		{
			Component->ActiveMorphTargets.Add(Target, Index);
			Component->MorphTargetWeights[Index] = Morph.Value;
		}
	}
	TArray<FVector3f> Vertices;
	return SkinVertices(Component, Vertices)
		&& FFileHelper::SaveArrayToFile(TArrayView<const uint8>(
			reinterpret_cast<const uint8*>(Vertices.GetData()), Vertices.Num() * sizeof(FVector3f)), *File);
}

bool UVerifyLibrary::PoseByAnimation(USkeletalMeshComponent* Component, UAnimSequence* Animation, float Time)
{
	if (!Component || !Animation || Time < 0.f || Time > Animation->GetPlayLength() + UE_KINDA_SMALL_NUMBER)
	{
		return false;
	}
	FAssetCompilingManager::Get().FinishAllCompilation();
	Component->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
	Component->SetUpdateAnimationInEditor(true);
	Component->SetAnimationMode(EAnimationMode::AnimationSingleNode);
	Component->SetAnimation(Animation);
	Component->SetPosition(Time, false);
	Component->TickAnimation(0.f, false);
	Component->RefreshBoneTransforms();
	Component->UpdateBounds();
	Component->MarkRenderTransformDirty();
	Component->MarkRenderDynamicDataDirty();
	Component->DoDeferredRenderUpdates_Concurrent();
	return true;
}

bool UVerifyLibrary::WriteAnimatedVertices(USkeletalMesh* Mesh, USkeletalMesh* Leader, UAnimSequence* Animation, float Time, const FString& File)
{
	if (!GetLod(Mesh) || !GetLod(Leader))
	{
		return false;
	}
	FScopedActor Scope;
	USkeletalMeshComponent* Pose = Scope.Add<USkeletalMeshComponent>(Leader);
	if (!PoseByAnimation(Pose, Animation, Time))
	{
		return false;
	}
	USkeletalMeshComponent* Component = Scope.Add<USkeletalMeshComponent>(Mesh);
	Component->SetLeaderPoseComponent(Pose, true);
	TArray<FVector3f> Vertices;
	return SkinVertices(Component, Vertices)
		&& FFileHelper::SaveArrayToFile(TArrayView<const uint8>(
			reinterpret_cast<const uint8*>(Vertices.GetData()), Vertices.Num() * sizeof(FVector3f)), *File);
}

void UVerifyLibrary::FinishCompilation()
{
	FAssetCompilingManager::Get().FinishAllCompilation();
	if (GShaderCompilingManager)
	{
		GShaderCompilingManager->FinishAllCompilation();
	}
	FlushRenderingCommands();
}

float UVerifyLibrary::GetMorphWeightThroughLeader(USkeletalMesh* Mesh, USkeletalMesh* Leader, FName Morph)
{
	int32 Index = INDEX_NONE;
	if (!GetLod(Mesh) || !GetLod(Leader) || !Mesh->FindMorphTargetAndIndex(Morph, Index))
	{
		return -1.f;
	}
	FScopedActor Scope;
	USkeletalMeshComponent* LeaderComponent = Scope.Add<USkeletalMeshComponent>(Leader);
	USkeletalMeshComponent* Component = Scope.Add<USkeletalMeshComponent>(Mesh);
	Component->SetLeaderPoseComponent(LeaderComponent, true);
	LeaderComponent->SetMorphTarget(Morph, 1.f);
	Component->UpdateFollowerComponent();
	return Component->MorphTargetWeights.IsValidIndex(Index) ? Component->MorphTargetWeights[Index] : 0.f;
}
