using UnrealBuildTool;

public class ModularCharacterVerify : ModuleRules
{
	public ModularCharacterVerify(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
		PrivateDependencyModuleNames.AddRange(new[] { "UnrealEd", "RenderCore", "PhysicsCore", "PhysicsUtilities" });
	}
}
