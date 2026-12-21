#pragma once

#include "Animation/AnimInstance.h"
#include "Animation/AnimInstanceProxy.h"
#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"
#include "CapeLibrary.generated.h"

class UAnimSequence;
class UPhysicsAsset;
class USkeletalMesh;

/** The bones a trial motion turns, by their part in the body. */
USTRUCT(BlueprintType)
struct FCapeTrialBones
{
	GENERATED_BODY()

	/** First bone of each simulated chain; the others are found below it. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	TArray<FName> ChainRoots;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	TArray<FName> Spine;

	/** Physics steps to a frame of 1/60 s, as a project's physics substepping gives. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	int32 Substeps = 1;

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

	/** How far a chain's root may swing away from the body, in degrees. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float Outward = 70.f;

	/** The same for a chain straight in front, where a thigh lifts it; in between it goes from one to the other. Below 0 it is the same as Outward. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float OutwardInFront = -1.f;

	/** How far the joints further down bend away from the body. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float OutwardBelow = 25.f;

	/** How far a chain's root may swing towards the body. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float Inward = 70.f;

	/** The same for the joints further down. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float InwardBelow = 25.f;

	/** Of the vertices around a bone of the body, the share its capsule covers. The thickest cloth's value counts. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float BodyCovered = 0.75f;

	/** Half the thickness of a cape box as a share of the skeleton's height. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float HalfThickness = 0.01f;

	/** How far a bone may swing sideways and twist, in degrees; a chain's root half as far again to the side. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float Sideways = 10.f;

	/**
	 * How far the chains in front may drift from the thigh behind them, as a share of the skeleton's height; below 0
	 * they are not tied to it. Collision alone does not hold a skirt: a knee thrust between two chains parts them and
	 * ends up outside. Less than the thigh is thick, and the chain cannot change sides.
	 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float LegSlack = -1.f;

	/** Width of a box as a share of the distance between chains. Above 1 the boxes overlap and leave no gap for a leg. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float BoxWidth = 0.8f;

	/** Of each box, in kg. A heavy skirt pushes a light cape aside and not the other way round. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	float Mass = 0.5f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	int32 PositionIterations = 8;
};

/** One piece of cloth: chains side by side, in order. */
USTRUCT(BlueprintType)
struct FCapeCloth
{
	GENERATED_BODY()

	/** First bone of each chain; all hang on one bone and have the same length. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	TArray<FName> ChainRoots;

	/** The last chain is beside the first, as in a skirt. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	bool bClosed = false;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Cape")
	FCapeSettings Settings;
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
	 * Fill a physics asset for a mesh with capes and skirts: a flat simulated box for every bone of theirs, jointed
	 * along its chain and loosely tied to the chain beside it, and kinematic capsules for the body inside.
	 */
	UFUNCTION(BlueprintCallable, Category = "Cape")
	static bool BuildCapePhysics(USkeletalMesh* Mesh, UPhysicsAsset* Asset, const TArray<FCapeCloth>& Cloths);

	/**
	 * Run an animation, or without one the trial motion, at 60 steps a second with the cape simulated, and write every EveryNth step the skinned
	 * vertices (frame_<n>.f32) and the bone positions (bones_<n>.f32, reference skeleton order) in component space.
	 * With bSimulate off the cape follows its parent bone rigidly. Without a folder nothing is written. Returns the
	 * number of steps written, or that would have been; Depths gets for each step how deep the cape's boxes reach
	 * into the body's capsules, in cm, measured from the middle of the box, and Crossed how many boxes of one cloth
	 * have come through a box of another.
	 */
	UFUNCTION(BlueprintCallable, Category = "Cape")
	static int32 RunCapeTrial(USkeletalMesh* Mesh, UPhysicsAsset* Asset, UAnimSequence* Animation, const FCapeTrialBones& Bones, bool bSimulate,
		int32 EveryNth, const FString& Folder, TArray<float>& Depths, TArray<int32>& Crossed);
};
