"""Skeleton fingerprints of real imports, against a real Blender."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
ASSETS = [
    "fixture.fbx", "fixture.glb", "fixture.blend", "fixture.obj",
    "same_rig.fbx", "moved_bone.fbx", "renamed_bone.fbx",
    "helper_bone.fbx", "helper_bone.blend",
]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def inspected(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Workspace directory of each asset after `modularcharacter inspect`."""
    root = tmp_path_factory.mktemp("skeletons")
    workspaces = {}
    for name in ASSETS:
        out = root / name.replace(".", "_")
        assert main(["inspect", str(assets / name), "--output-root", str(out),
                     "--blender", blender]) == 0
        workspaces[name] = next(path for path in out.iterdir() if path.is_dir())
    return workspaces


def profile_of(inspected: dict, name: str) -> dict:
    listed = read(inspected[name] / "character.json")["skeleton_profiles"]
    assert len(listed) == 1
    profile = read(inspected[name] / listed[0]["record"])
    for key in ("skeleton_profile_id", "skeleton_fingerprint", "bind_pose_fingerprint"):
        assert profile[key] == listed[0][key]
    return profile


def test_profile_matches_the_schema_and_lists_the_bones(inspected: dict) -> None:
    profile = profile_of(inspected, "fixture.fbx")
    schema = read(SCHEMAS / "skeleton-profile.schema.json")
    assert [e.message for e in Draft202012Validator(schema).iter_errors(profile)] == []
    assert [(b["name"], b["parent_name"]) for b in profile["bones"]] == [
        ("Root", None), ("Tip", "Root"),
    ]
    tip = profile["bones"][1]["rest_matrix"]
    assert [row[3] for row in tip[:3]] == pytest.approx([0.0, 0.0, 0.5], abs=1e-5)
    assert profile["source_asset_id"] == inspected["fixture.fbx"].name
    assert profile["provenance"]["deform_bone_count"] == 2


def test_same_rig_under_a_different_mesh_is_the_same_skeleton(inspected: dict) -> None:
    base = profile_of(inspected, "fixture.fbx")
    other = profile_of(inspected, "same_rig.fbx")
    assert other["source_asset_id"] != base["source_asset_id"]
    assert other["skeleton_profile_id"] == base["skeleton_profile_id"]
    assert other["skeleton_fingerprint"] == base["skeleton_fingerprint"]
    assert other["bind_pose_fingerprint"] == base["bind_pose_fingerprint"]


def test_moved_bone_keeps_the_structure_and_changes_the_bind_pose(inspected: dict) -> None:
    base = profile_of(inspected, "fixture.fbx")
    moved = profile_of(inspected, "moved_bone.fbx")
    assert moved["skeleton_fingerprint"] == base["skeleton_fingerprint"]
    assert moved["bind_pose_fingerprint"] != base["bind_pose_fingerprint"]
    assert moved["skeleton_profile_id"] != base["skeleton_profile_id"]


def test_renamed_bone_is_a_different_skeleton(inspected: dict) -> None:
    base = profile_of(inspected, "fixture.fbx")
    renamed = profile_of(inspected, "renamed_bone.fbx")
    assert renamed["skeleton_fingerprint"] != base["skeleton_fingerprint"]
    assert renamed["bind_pose_fingerprint"] != base["bind_pose_fingerprint"]


@pytest.mark.parametrize("other", ["fixture.glb", "fixture.blend"])
def test_this_simple_rig_matches_across_formats(inspected: dict, other: str) -> None:
    """Holds for this fixture's axis-aligned bones; importers may orient real rigs differently."""
    base = profile_of(inspected, "fixture.fbx")
    assert profile_of(inspected, other)["skeleton_profile_id"] == base["skeleton_profile_id"]


def test_helper_bone_is_ignored_only_where_the_deform_flag_survives(inspected: dict) -> None:
    base = profile_of(inspected, "fixture.fbx")
    from_blend = profile_of(inspected, "helper_bone.blend")
    assert from_blend["provenance"] == {**from_blend["provenance"],
                                        "bone_count": 3, "deform_bone_count": 2}
    assert from_blend["skeleton_profile_id"] == base["skeleton_profile_id"]

    # FBX has no deform flag: Blender imports every bone as a deform bone, so the
    # helper becomes part of the skeleton and the fingerprints differ.
    from_fbx = profile_of(inspected, "helper_bone.fbx")
    assert from_fbx["provenance"]["deform_bone_count"] == 3
    assert from_fbx["skeleton_fingerprint"] != base["skeleton_fingerprint"]


def test_asset_without_armature_has_no_profile(inspected: dict) -> None:
    workspace = inspected["fixture.obj"]
    assert read(workspace / "character.json")["skeleton_profiles"] == []
    assert not (workspace / "skeletons").exists()


def test_inspecting_twice_is_stable(blender: str, assets: Path, inspected: dict) -> None:
    workspace = inspected["fixture.fbx"]
    before = profile_of(inspected, "fixture.fbx")
    assert main(["inspect", str(assets / "fixture.fbx"), "--output-root",
                 str(workspace.parent), "--blender", blender]) == 0
    assert profile_of(inspected, "fixture.fbx") == before
    assert [path.name for path in (workspace / "skeletons").iterdir()] == [
        before["skeleton_profile_id"] + ".json"
    ]
