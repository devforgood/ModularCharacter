using UnrealBuildTool;

public class ModularCharVerify : ModuleRules
{
	public ModularCharVerify(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
		PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine" });
		PrivateDependencyModuleNames.AddRange(new[] { "UnrealEd", "RenderCore", "PhysicsCore", "PhysicsUtilities" });
	}
}
