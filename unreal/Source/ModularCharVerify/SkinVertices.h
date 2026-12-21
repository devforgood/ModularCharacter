#pragma once

#include "CoreMinimal.h"

class USkeletalMeshComponent;

/** LOD 0 vertices of a component in component space, as its current bone matrices and active morph targets place them. */
bool SkinVertices(USkeletalMeshComponent* Component, TArray<FVector3f>& Out);
