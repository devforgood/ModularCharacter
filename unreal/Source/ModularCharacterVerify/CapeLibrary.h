#pragma once

#include "Animation/AnimInstance.h"
#include "Animation/AnimInstanceProxy.h"
#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "CapeLibrary.generated.h"

class UPhysicsAsset;
class USkeletalMesh;

/** The bones a trial motion turns, by their part in the body. */
USTRUCT(BlueprintType)
struct FCapeTrialBones
{
	GENERATED_BODY()

	/** First bone of each chain of the cape; the others are found below it. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	TArray<FName> ChainRoots;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	TArray<FName> Spine;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	FName LeftThigh;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	FName LeftCalf;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	FName RightThigh;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	FName RightCalf;
};

/** How the cape's bodies and joints are set up. */
USTRUCT(BlueprintType)
struct FCapeSettings
{
	GENERATED_BODY()

	/** Stands in for the air: without it a cape hangs straight down at any steady speed. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float LinearDamping = 1.5f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float AngularDamping = 4.f;

	/** How far a chain may drift from the one beside it, as a share of their distance; below 0 they are not tied. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float TieSlack = 0.1f;

	/** How far a chain's root may swing towards the body, in degrees; away from it, it may swing 70. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float Inward = 70.f;

	/** The same for the joints further down; away from the body they bend up to 25. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float InwardBelow = 25.f;

	/** Half the thickness of a cape box as a share of the skeleton's height. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float HalfThickness = 0.01f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	int32 PositionIterations = 8;
};

/** Holds the reference pose with some bones turned in component space. */
USTRUCT()
struct FCapeTrialProxy : public FAnimInstanceProxy
{
	GENERATED_BODY()

	FCapeTrialProxy() = default;
	explicit FCapeTrialProxy(UAnimInstance* Instance) : FAnimInstanceProxy(Instance) {}

	virtual void PreUpdate(UAnimInstance* Instance, float DeltaSeconds) override;
	virtual bool Evaluate(FPoseContext& Output) override;

	TMap<FName, FQuat> Turns;
};

UCLASS(Transient, NotBlueprintable)
class UCapeTrialInstance : public UAnimInstance
{
	GENERATED_BODY()

public:
	TMap<FName, FQuat> Turns;

protected:
	virtual FAnimInstanceProxy* CreateAnimInstanceProxy() override { return new FCapeTrialProxy(this); }
	virtual void DestroyAnimInstanceProxy(FAnimInstanceProxy* Proxy) override { delete static_cast<FCapeTrialProxy*>(Proxy); }
};

UCLASS()
class UCapeLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()

public:
	/**
	 * Fill a physics asset for a mesh with cape chains: a flat simulated box for every cape bone, jointed along
	 * its chain and loosely tied to the chain beside it, and kinematic capsules for the body it hangs on.
	 */
	UFUNCTION(BlueprintCallable, Category = "Cape")
	static bool BuildCapePhysics(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const TArray<FName>& ChainRoots,
		const FCapeSettings& Settings);

	/**
	 * Run the trial motion at 60 steps a second with the cape simulated, and write every EveryNth step the skinned
	 * vertices (frame_<n>.f32) and the bone positions (bones_<n>.f32, reference skeleton order) in component space.
	 * With bSimulate off the cape follows its parent bone rigidly. Without a folder nothing is written. Returns the
	 * number of steps written, or that would have been; Depths gets for each step how deep the cape's boxes reach
	 * into the body's capsules, in cm, measured from the middle of the box.
	 */
	UFUNCTION(BlueprintCallable, Category = "Cape")
	static int32 RunCapeTrial(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const FCapeTrialBones& Bones, bool bSimulate,
		int32 EveryNth, const FString& Folder, TArray<float>& Depths);
};
