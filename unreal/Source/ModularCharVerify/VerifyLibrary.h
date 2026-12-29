#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "VerifyLibrary.generated.h"

class UAnimSequence;
class USkeletalMesh;
class USkeletalMeshComponent;

/** What the import check needs from a skeletal mesh and Unreal's Python API does not give. */
UCLASS()
class UVerifyLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/** Bones in index order: names, parent names (None for a root) and reference pose heads in component space. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static void GetReferenceBones(USkeletalMesh* Mesh, TArray<FName>& Names, TArray<FName>& Parents, TArray<FVector>& Heads);

	/** Triangles of LOD 0 and the most bones any of its vertices is weighted to. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static bool GetMeshCounts(USkeletalMesh* Mesh, int32& Triangles, int32& Vertices, int32& BoneInfluences);

	/** The volume the triangles of LOD 0 enclose at rest, in cm3. Its sign says which way the faces look: negative is outwards in these axes. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static double GetSignedVolume(USkeletalMesh* Mesh);

	/**
	 * Put a mesh on a component, pose it and write the skinned LOD 0 vertices (component space,
	 * three 32-bit floats each) to a file.
	 *
	 * With a Leader, the bones of a poseable component using that mesh are posed and Mesh follows it
	 * by Leader Pose; without one Mesh is its own leader. Bones are turned by RotationQuat about their
	 * heads and moved by Offset, both in component space. The transform goes through the engine's own
	 * reference-to-local matrices, and morph targets are the ones the component holds as active.
	 */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static bool WritePosedVertices(USkeletalMesh* Mesh, USkeletalMesh* Leader, const TMap<FName, float>& Morphs,
		const TArray<FName>& Bones, const TArray<FVector>& Offsets, const TArray<FQuat>& Rotations, const FString& File);

	/** Put a component into the pose an animation has at a time in seconds, bones and picture both. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static bool PoseByAnimation(USkeletalMeshComponent* Component, UAnimSequence* Animation, float Time);

	/** As WritePosedVertices, with the Leader in the pose an animation has at a time in seconds. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static bool WriteAnimatedVertices(USkeletalMesh* Mesh, USkeletalMesh* Leader, UAnimSequence* Animation, float Time, const FString& File);

	/** Wait for shaders and assets that are still compiling, so that a picture shows them. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static void FinishCompilation();

	/** Weight of a morph target that is active on a mesh following a leader on which it was set. */
	UFUNCTION(BlueprintCallable, Category = "Verify")
	static float GetMorphWeightThroughLeader(USkeletalMesh* Mesh, USkeletalMesh* Leader, FName Morph);
};
