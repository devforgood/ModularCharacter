"""`modularcharacter plan` on parts extracted by a real Blender."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
ASSETS = ["fixture.fbx", "same_rig.fbx", "moved_bone.fbx", "renamed_bone.fbx", "fixture.glb"]
RULES = (
    "extraction:\n"
    "  category_rules:\n"
    "    - {match: body, category: body, applies_to: object}\n"
    "    - {match: suit, category: clothing, applies_to: object}\n"
)


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def extracted(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Job workspace of each asset after `modularcharacter extract`."""
    root = tmp_path_factory.mktemp("plan")
    config = root / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    workspaces = {}
    for name in ASSETS:
        out = root / name.replace(".", "_")
        assert main(["extract", str(assets / name), "--output-root", str(out),
                     "--blender", blender, "--config", str(config)]) == 0
        workspaces[name] = next(path for path in out.iterdir() if path.is_dir())
    return workspaces


def part_id(workspace: Path, object_name: str) -> str:
    for entry in read(workspace / "character.json")["parts"]:
        record = read(workspace / entry["record"])
        if record["extraction"]["object_name"] == object_name:
            return record["part_id"]
    raise AssertionError(object_name)


def run_plan(tmp_path: Path, *args: object) -> tuple[int, dict]:
    output = tmp_path / "plan.json"
    code = main(["plan", *map(str, args), "--output", str(output)])
    plan = read(output)
    schema = read(SCHEMAS / "assembly-plan.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(plan)] == []
    return code, plan


def entry(plan: dict, wanted: str) -> dict:
    return next(item for item in plan["parts"] if item["part_id"] == wanted)


def test_exact_skeleton_match_is_rejected_without_a_passed_pose_profile(
    extracted: dict, tmp_path: Path
) -> None:
    """Default policy: the two-bone test rig is no humanoid, so its pose needs review."""
    target, donor = extracted["fixture.fbx"], extracted["same_rig.fbx"]
    code, plan = run_plan(tmp_path, donor, "--target", target)
    assert code == 1 and plan["status"] == "rejected"
    assert plan["summary"] == {"part_count": 3, "accepted": 0, "rejected": 3}
    body = entry(plan, part_id(donor, "Body"))
    assert body["compatibility_class"] == "exact"
    assert body["reason_codes"] == ["pose_not_validated"]
    assert entry(plan, part_id(donor, "Prop"))["reason_codes"] == [
        "not_rigged", "category_unknown", "pose_not_validated"]
    assert entry(plan, part_id(donor, "Suit"))["compatibility_class"] == "unknown"


def test_body_from_another_asset_on_the_same_rig_is_planned(
    extracted: dict, tmp_path: Path
) -> None:
    target, donor = extracted["fixture.fbx"], extracted["same_rig.fbx"]
    bodies = [part_id(target, "Body"), part_id(donor, "Body")]
    code, plan = run_plan(
        tmp_path, target, donor, "--target", target, "--allow-unknown-pose",
        "--part", bodies[0], "--part", bodies[1],
    )
    assert code == 0 and plan["status"] == "planned"
    assert {item["part_id"] for item in plan["parts"]} == set(bodies)
    assert {item["source_asset_id"] for item in plan["parts"]} == {target.name, donor.name}
    assert all(item["accepted"] and item["attachment_anchor"] == "skeleton"
               for item in plan["parts"])
    assert plan["policy"]["require_pose_profile"] is False
    assert plan["policy"]["experimental_override"] is True
    assert "Experimental override" in plan["warnings"][0]
    profile = read(target / read(target / "character.json")["skeleton_profiles"][0]["record"])
    assert plan["target_skeleton_profile_id"] == profile["skeleton_profile_id"]


@pytest.mark.parametrize(("asset", "expected"), [
    ("moved_bone.fbx", ["bind_pose_mismatch"]),
    ("renamed_bone.fbx", ["skeleton_structure_mismatch", "bind_pose_mismatch"]),
])
def test_other_rigs_are_incompatible(
    extracted: dict, tmp_path: Path, asset: str, expected: list[str]
) -> None:
    donor = extracted[asset]
    body = part_id(donor, "Body")
    code, plan = run_plan(tmp_path, donor, "--target", extracted["fixture.fbx"],
                          "--allow-unknown-pose", "--part", body)
    assert code == 1 and plan["status"] == "rejected"
    assert entry(plan, body)["compatibility_class"] == "incompatible"
    assert entry(plan, body)["reason_codes"] == expected
    assert entry(plan, body)["attachment_anchor"] is None
    difference = entry(plan, body)["skeleton_difference"]
    if "skeleton_structure_mismatch" in expected:
        assert difference["missing"] and difference["extra"]
    else:
        assert difference is None and entry(plan, body)["bind_pose_match"]["bone"]


def test_same_rig_through_another_format_matches_for_the_test_rig(
    extracted: dict, tmp_path: Path
) -> None:
    donor = extracted["fixture.glb"]
    body = part_id(donor, "Body")
    code, plan = run_plan(tmp_path, donor, "--target", extracted["fixture.fbx"],
                          "--allow-unknown-pose", "--part", body)
    assert code == 0 and entry(plan, body)["compatibility_class"] == "exact"


def test_target_may_be_a_profile_file(extracted: dict, tmp_path: Path) -> None:
    target = extracted["fixture.fbx"]
    record = read(target / "character.json")["skeleton_profiles"][0]["record"]
    body = part_id(target, "Body")
    code, plan = run_plan(tmp_path, target, "--target", target / record,
                          "--allow-unknown-pose", "--part", body)
    assert code == 0 and plan["summary"]["accepted"] == 1


def test_changed_part_file_is_rejected(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out"
    assert main(["extract", str(assets / "fixture.fbx"), "--output-root", str(out),
                 "--blender", blender]) == 0
    workspace = next(path for path in out.iterdir() if path.is_dir())
    body = part_id(workspace, "Body")
    part_file = workspace / read(workspace / "parts" / f"{body}.json")["file"]["path"]
    part_file.write_bytes(part_file.read_bytes() + b"\0")
    code, plan = run_plan(tmp_path, workspace, "--target", workspace,
                          "--allow-unknown-pose", "--part", body)
    assert code == 1
    assert entry(plan, body)["reason_codes"] == ["category_unknown", "part_file_changed"]


def test_usage_errors(extracted: dict, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    target = extracted["fixture.fbx"]
    output = tmp_path / "plan.json"
    assert main(["plan", str(tmp_path), "--target", str(target), "--output", str(output)]) == 2
    assert "Not a job workspace" in capsys.readouterr().err
    assert main(["plan", str(target), "--target", str(tmp_path), "--output", str(output)]) == 2
    assert "neither a skeleton profile nor a job workspace" in capsys.readouterr().err
    assert main(["plan", str(target), "--target", str(target), "--part", "part-nope",
                 "--output", str(output)]) == 2
    assert "No such part" in capsys.readouterr().err
    assert not output.exists()
