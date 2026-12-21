using UnrealBuildTool;

public class ModularCharacterVerifyEditorTarget : TargetRules
{
	public ModularCharacterVerifyEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("ModularCharacterVerify");
	}
}
