using UnrealBuildTool;

public class ModularCharVerifyEditorTarget : TargetRules
{
	public ModularCharVerifyEditorTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Editor;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("ModularCharVerify");
	}
}
