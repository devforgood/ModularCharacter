"""Scale and root bones, measured from what a source holds."""
from __future__ import annotations

from modularcharacter.core.export.naming import same_unreal_names
from modularcharacter.core.inspection.structure import root_bones, scale_findings


def test_scale() -> None:
    assert scale_findings([1, 1, 1]) == [] and scale_findings([0.01, 0.01, 0.01]) == []
    assert scale_findings([1, 1.00005, 1]) == []  # within what counts as one scale
    assert scale_findings([-1, 1, 1]) == ["mirrored"]
    assert scale_findings([-1, -1, 1]) == []  # two negative axes are a rotation
    assert scale_findings([-1, -1, -1]) == ["mirrored"]
    assert scale_findings([1, 1, 2]) == ["non_uniform"]
    assert scale_findings([-0.01, 0.01, 0.02]) == ["mirrored", "non_uniform"]


def bone(name: str, parent: str | None, deform: bool = True) -> dict:
    return {"name": name, "parent": parent, "use_deform": deform}


def test_roots_with_and_without_the_bones_an_export_drops() -> None:
    one = [bone("Hip", None), bone("Spine", "Hip")]
    assert root_bones(one) == {"root_bones": ["Hip"], "deform_root_bones": ["Hip"]}
    # A control root above deform bones is written; a root with none under it is not.
    rig = [bone("Root", None, deform=False), bone("Hip", "Root"),
           bone("IK_Target", None, deform=False), bone("IK_Pole", "IK_Target", deform=False),
           bone("Prop", None)]
    assert root_bones(rig) == {"root_bones": ["IK_Target", "Prop", "Root"],
                               "deform_root_bones": ["Prop", "Root"]}
    assert root_bones([]) == {"root_bones": [], "deform_root_bones": []}


def test_names_unreal_takes_for_one() -> None:
    assert same_unreal_names(["Skin", "Cloth"]) == []
    assert same_unreal_names(["Skin.001", "Skin_001", "Cloth", "cloth", "Hair"]) == [
        ["Cloth", "cloth"], ["Skin.001", "Skin_001"]]
    assert same_unreal_names(["mixamorig:Head", "Head", "Hand L", "Hand-L"], bone=True) == [
        ["Hand L", "Hand-L"], ["Head", "mixamorig:Head"]]
    assert same_unreal_names(["Hand L", "Hand-L"]) == []  # a space is a dash in bone names only
    assert same_unreal_names(["Skin", "Skin"]) == []  # one name given twice is one name
