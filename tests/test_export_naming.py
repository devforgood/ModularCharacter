"""Names of exported files and meshes."""
from __future__ import annotations

import pytest

from modularcharacter.core.export.naming import (
    check_name,
    export_plan,
    part_names,
    unreal_name,
)


def entries(*pairs: tuple[str, str]) -> list[dict]:
    return [{"part_id": part_id, "category": category} for part_id, category in pairs]


def test_parts_are_numbered_per_category_in_assembly_order() -> None:
    plan = entries(("part-z", "clothing"), ("part-b", "body"), ("part-a", "clothing"),
                   ("part-h", "hair"))
    assert part_names("Hero", plan) == {
        "part-b": "SK_Hero_Body01", "part-h": "SK_Hero_Hair01",
        "part-a": "SK_Hero_Clothing01", "part-z": "SK_Hero_Clothing02",
    }
    assert part_names("Hero", list(reversed(plan))) == part_names("Hero", plan)


def test_export_plan_lists_files_and_object_names() -> None:
    names = export_plan("Hero_01", entries(("part-b", "body"), ("part-u", "unknown")))
    assert names["armature"] == "Armature"
    assert names["combined"] == "SK_Hero_01.fbx" and names["review"] == "Hero_01_review.glb"
    assert names["parts"] == [
        {"part_id": "part-b", "mesh_name": "SK_Hero_01_Body01", "file": "SK_Hero_01_Body01.fbx"},
        {"part_id": "part-u", "mesh_name": "SK_Hero_01_Unknown01",
         "file": "SK_Hero_01_Unknown01.fbx"},
    ]


@pytest.mark.parametrize("name", ["", "9lives", "my hero", "héro", "a/b", "..", "x" * 49, "a-b"])
def test_names_that_cannot_be_asset_names_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="Invalid character name"):
        check_name(name)
    with pytest.raises(ValueError):
        export_plan(name, entries(("part-b", "body")))


def test_valid_names() -> None:
    for name in ("Hero", "hero_2", "A", "x" * 48):
        assert check_name(name) == name


@pytest.mark.parametrize(("name", "bone", "expected"), [
    ("mixamorig:Head", True, "Head"), ("a:b:Hip", True, "Hip"),
    ("Bip01 L Thigh", True, "Bip01-L-Thigh"), ("Bip01-Head", True, "Bip01-Head"),
    ("Material.001", False, "Material_001"), ("Skin tone", False, "Skin_tone"),
    ("SK_Hero_Body01", False, "SK_Hero_Body01"),
])
def test_names_as_unreal_writes_them(name: str, bone: bool, expected: str) -> None:
    assert unreal_name(name, bone=bone) == expected
