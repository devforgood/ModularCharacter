"""Pose classification of real imports, and the default-policy path it opens."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
# Conversion is off here: these tests are about classification alone.
RULES = ("pose: {convert: false}\n"
         "extraction:\n  category_rules:\n    - {match: body, category: body, applies_to: object}\n")
EXPECTED = {
    "humanoid_a.fbx": ("a_pose", "passed", 45.0),
    "humanoid_a.glb": ("a_pose", "passed", 45.0),
    "humanoid_a_plain.fbx": ("a_pose", "passed", 45.0),
    "humanoid_a_outfit.fbx": ("a_pose", "passed", 45.0),
    "humanoid_t.fbx": ("t_pose", "needs_review", 0.0),
    "humanoid_down.fbx": ("other", "needs_review", 85.0),
    "humanoid_uneven.fbx": ("other", "needs_review", 22.5),
}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("pose")
    (path / "pipeline.yaml").write_text(RULES, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def extracted(blender: str, assets: Path, root: Path) -> dict:
    workspaces = {}
    for name in EXPECTED:
        assert main(["extract", str(assets / name), "--output-root", str(root),
                     "--blender", blender, "--config", str(root / "pipeline.yaml")]) == 0
        asset_id = "asset-" + hashlib.sha256((assets / name).read_bytes()).hexdigest()[:16]
        workspaces[name] = root / asset_id
    return workspaces


def body(workspace: Path) -> dict:
    entry = read(workspace / "character.json")["parts"][0]
    return read(workspace / entry["record"])


@pytest.mark.parametrize("name", EXPECTED)
def test_pose_of_imported_rigs(extracted: dict, name: str) -> None:
    label, status, angle = EXPECTED[name]
    workspace = extracted[name]
    profile = read(workspace / "pose-profile.json")
    assert errors("pose-profile.schema.json", profile) == []
    assert (profile["source_pose"], profile["status"]) == (label, status)
    assert profile["rig_status"] == "rigged"
    assert profile["parameters"]["arm_angles"]["mean"] == pytest.approx(angle, abs=0.01)
    assert len(profile["joint_landmarks"]) == 12
    stage = read(workspace / "manifest.json")["stages"]["pose_normalization"]
    assert (stage["status"], stage["result"], stage["source_pose"]) == ("completed", status, label)
    part = body(workspace)
    assert errors("part.schema.json", part) == []
    assert part["pose_profile_id"] == profile["pose_profile_id"]
    assert part["pose_status"] == status
    assert part["transform"]["pose"] == part["rig"]["pose"] == label


def test_landmarks_are_where_the_fixture_put_the_joints(extracted: dict) -> None:
    profile = read(extracted["humanoid_a.fbx"] / "pose-profile.json")
    landmarks = {item["name"]: item["position"] for item in profile["joint_landmarks"]}
    assert landmarks["left_shoulder"] == pytest.approx([0.18, 0.0, 1.45], abs=1e-4)
    assert landmarks["right_shoulder"] == pytest.approx([-0.18, 0.0, 1.45], abs=1e-4)
    assert landmarks["left_knee"] == pytest.approx([0.1, 0.0, 0.55], abs=1e-4)


def test_pose_command_classifies_without_extracting(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("pose: {convert: false}\n", encoding="utf-8")
    assert main(["pose", str(assets / "humanoid_t.fbx"), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    output = capsys.readouterr().out
    assert "pose t_pose, profile needs_review" in output
    assert "The asset was not converted to the target pose." in output
    workspace = next(path for path in tmp_path.iterdir() if path.is_dir())
    assert (workspace / "pose-profile.json").is_file() and not (workspace / "parts").exists()
    manifest = read(workspace / "manifest.json")
    assert set(manifest["stages"]) == {"inspection", "skeleton_profiling", "pose_normalization"}
    assert errors("manifest.schema.json", manifest) == []


def test_a_pose_parts_of_two_assets_assemble_under_the_default_policy(
    blender: str, extracted: dict, root: Path, capsys: pytest.CaptureFixture
) -> None:
    """The normal path: no override anywhere."""
    hero, outfit = extracted["humanoid_a.fbx"], extracted["humanoid_a_outfit.fbx"]
    plan_path = root / "default" / "assembly-plan.json"
    assert main(["plan", str(hero), str(outfit), "--target", str(hero),
                 "--output", str(plan_path)]) == 0
    plan = read(plan_path)
    assert plan["status"] == "planned" and plan["warnings"] == []
    assert plan["policy"] == {"accepted_classes": ["exact"], "require_pose_profile": True,
                              "experimental_override": False, "approvals_used": [], "conversions_used": []}
    assert main(["assemble", str(plan_path), "--output-root", str(root),
                 "--blender", blender]) == 0
    assert "EXPERIMENTAL" not in capsys.readouterr().out
    done = read(plan_path)
    assert done["status"] == "assembled" and errors("assembly-plan.schema.json", done) == []
    assert done["validation"]["pose_profiles"] == "passed"
    assert len(done["assembly"]["parts"]) == 2


@pytest.mark.parametrize("name", ["humanoid_t.fbx", "humanoid_down.fbx"])
def test_other_poses_are_rejected_under_the_default_policy(
    extracted: dict, root: Path, name: str
) -> None:
    workspace = extracted[name]
    plan_path = root / "rejected" / name / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 1
    entry = read(plan_path)["parts"][0]
    assert entry["compatibility_class"] == "exact"
    assert entry["reason_codes"] == ["pose_not_validated"]


def test_t_pose_part_does_not_fit_an_a_pose_skeleton(extracted: dict, root: Path) -> None:
    plan_path = root / "mixed" / "assembly-plan.json"
    assert main(["plan", str(extracted["humanoid_t.fbx"]),
                 "--target", str(extracted["humanoid_a.fbx"]), "--output", str(plan_path)]) == 1
    entry = read(plan_path)["parts"][0]
    assert entry["compatibility_class"] == "incompatible"
    assert entry["reason_codes"] == ["bind_pose_mismatch", "pose_not_validated"]


def test_override_run_is_announced_as_experimental(
    blender: str, extracted: dict, root: Path, capsys: pytest.CaptureFixture
) -> None:
    workspace = extracted["humanoid_t.fbx"]
    plan_path = root / "override" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan_path),
                 "--allow-unknown-pose"]) == 0
    assert "EXPERIMENTAL" in capsys.readouterr().out
    assert main(["assemble", str(plan_path), "--output-root", str(root),
                 "--blender", blender]) == 0
    assert "Not a production assembly" in capsys.readouterr().out
    assert read(plan_path)["validation"]["pose_profiles"] == "not_run"
