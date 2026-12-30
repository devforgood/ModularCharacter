"""`modularcharacter validate` against a real Blender."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from jsonschema import Draft202012Validator

from modularcharacter.adapters.blender.runner import BlenderRunError
from modularcharacter.cli import main

sys.path.insert(0, str(REPO_ROOT / "tools"))
import render_views  # noqa: E402

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n"
         "    - {match: sleeve, category: body, applies_to: object}\n"
         "    - {match: prop0, category: accessory, applies_to: object}\n")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def schema_errors(plan: dict) -> list[str]:
    schema = read(SCHEMAS / "assembly-plan.schema.json")
    return [error.message for error in Draft202012Validator(schema).iter_errors(plan)]


class Setup:
    def __init__(self, root: Path, blender: str, assets: Path) -> None:
        self.root, self.blender, self.assets = root, blender, assets
        self.config = root / "pipeline.yaml"
        self.config.write_text(RULES, encoding="utf-8")
        self.workspaces = {}
        for name in ("humanoid_a", "humanoid_a_outfit", "humanoid_a_shifted",
                     "humanoid_a_all_influences"):
            source = assets / f"{name}.fbx"
            assert main(["extract", str(source), "--output-root", str(root),
                         "--blender", blender, "--config", str(self.config)]) == 0
            asset_id = "asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16]
            self.workspaces[name] = root / asset_id

    def assembled(self, label: str, *names: str, export_format: str = "glb") -> Path:
        plan_path = self.root / "plans" / label / "assembly-plan.json"
        assert main(["plan", *(str(self.workspaces[name]) for name in names),
                     "--target", str(self.workspaces[names[0]]),
                     "--output", str(plan_path)]) == 0
        assert main(["assemble", str(plan_path), "--output-root", str(self.root),
                     "--blender", self.blender, "--format", export_format]) == 0
        return plan_path

    def validate(self, plan_path: Path) -> tuple[int, dict]:
        code = main(["validate", str(plan_path), "--blender", self.blender,
                     "--config", str(self.config)])
        plan = read(plan_path)
        assert schema_errors(plan) == []
        return code, plan


@pytest.fixture(scope="module")
def setup(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Setup:
    return Setup(tmp_path_factory.mktemp("validate"), blender, assets)


def test_sound_assembly_is_validated(setup: Setup) -> None:
    plan_path = setup.assembled("single", "humanoid_a")
    before = hashlib.sha256((plan_path.parent / read(plan_path)["output"]["path"]).read_bytes())
    code, plan = setup.validate(plan_path)
    checks = plan["validation"]
    assert code == 0 and plan["status"] == "validated" and checks["result"] == "passed"
    for check in ("structure", "weight_integrity", "bone_influences", "materials", "pose_deformation",
                  "intersections", "seams", "shared_skeleton", "categories", "garment_slots",
                  "pose_profiles"):
        assert checks[check] == "passed", check
    assert checks["findings"] == {}
    assert checks["bones_tested"] == 3  # baseline fixture weights hips, spine and chest
    body = checks["measurements"]["meshes"][0]
    assert body["max_bone_influences"] == 3 and body["small_weight_count"] == 0
    assert body["bone_influence_counts"] == {"3": body["vertex_count"]}
    assert checks["engine_notes"] == []
    # Three equal weights are 85 of 255 each: 8 bits hold them exactly.
    assert checks["unreal_import"]["high_precision_skin_weights"] is False
    assert checks["unreal_import"]["largest_distance_cm"] < 0.01
    pose = checks["measurements"]["pose"]
    assert pose["finite"] and max(pose["follow_error"].values()) <= 1e-4
    assert pose["torn_poses"] == [] and pose["tears"]["torn"] is False
    assert pose["skeleton_size"] == pytest.approx(1.5, abs=0.01)
    assert pose["edge_changes"]["edge_count"] >= 12 and pose["edge_changes"]["limit"] == 1.5
    assert pose["edge_changes"]["max"] == pytest.approx(pose["max_edge_stretch"], abs=1e-5)
    assert pose["surface_area_ratio"] > 0 and pose["volume_ratio"] > 0
    [part] = plan["assembly"]["parts"]
    assert part["source_geometry"]["boundary_edge_count"] == 0
    assert checks["seam_origins"] == [{
        "mesh": part["part_id"], "boundary_edge_count": 0, "part_boundary_edge_count": 0,
        "cut_boundary_edge_count": 0, "origin": "none",
        "open_edges": {"compared_with": "source", "count": 0, "as_given": 0,
                       "opened_by_cut": 0, "not_in_part": 0, "missing": 0, "at_folds": 0,
                       "tolerance": checks["seam_origins"][0]["open_edges"]["tolerance"],
                       "max_offset": 0.0}}]
    output = plan_path.parent / plan["output"]["path"]
    assert hashlib.sha256(output.read_bytes()).hexdigest() == before.hexdigest()
    assert sorted(path.name for path in plan_path.parent.iterdir()) == sorted(
        ["assembly-plan.json", output.name, "logs", "seam-baseline.json"])
    assert set(plan["logs"]) == {"assemble", "validate"}
    assert all((plan_path.parent / log["path"]).is_file() for log in plan["logs"].values())


def test_every_bone_of_the_skeleton_is_turned(setup: Setup) -> None:
    """The base fixture follows three bones; here each of the 19 carries a part of the body."""
    source = setup.assets / "humanoid_a_every_bone.fbx"
    assert main(["extract", str(source), "--output-root", str(setup.root),
                 "--blender", setup.blender, "--config", str(setup.config)]) == 0
    setup.workspaces["every_bone"] = setup.root / (
        "asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    code, plan = setup.validate(setup.assembled("every-bone", "every_bone"))
    checks = plan["validation"]
    assert code == 0 and checks["result"] == "passed", checks["findings"]
    assert checks["bones_tested"] == 19
    pose = checks["measurements"]["pose"]
    assert pose["finite"] and pose["torn_poses"] == [] and pose["max_edge_stretch"] > 1.0


OUT_OF_RANGE = """
import sys
import bpy
source, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.fbx(filepath=source)
[body] = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
body.data.vertices[0].co = (3e38, 3e38, 3e38)    # a number at rest, too large for one once turned
bpy.ops.wm.save_as_mainfile(filepath=out)
"""


def test_a_position_that_stops_being_a_number_is_a_verdict_and_not_a_script_error(
        setup: Setup, tmp_path: Path) -> None:
    script, broken = tmp_path / "break.py", tmp_path / "broken.blend"
    script.write_text(OUT_OF_RANGE, encoding="utf-8")
    result = tmp_path / "result.json"
    for command in (
            ["--python", str(script), "--", str(setup.assets / "humanoid_a.fbx"), str(broken)],
            [str(broken), "--python", str(REPO_ROOT / "scripts" / "blender_validate.py"), "--",
             "--result", str(result)]):
        ran = subprocess.run(
            [setup.blender, "--background", "--factory-startup", "--python-exit-code", "1",
             *command], capture_output=True, text=True, timeout=300, check=False)
        assert ran.returncode == 0, ran.stdout + ran.stderr

    def refuse(token: str) -> None:
        raise AssertionError(f"{token} is not JSON")

    measured = json.loads(result.read_text(encoding="utf-8"), parse_constant=refuse)
    assert measured["pose"]["finite"] is False
    assert any(pose["finite"] is False for pose in measured["compound_poses"]["poses"])


def test_eight_influences_remain_valid_for_unreal(setup: Setup) -> None:
    source = setup.assets / "humanoid_a_unreal_eight_influences.fbx"
    assert source.is_file()
    assert main(["extract", str(source), "--output-root", str(setup.root),
                 "--blender", setup.blender, "--config", str(setup.config)]) == 0
    asset_id = "asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    workspace = setup.root / asset_id
    plan_path = setup.root / "plans" / "eight-influences" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 0
    assert main(["assemble", str(plan_path), "--output-root", str(setup.root),
                 "--blender", setup.blender]) == 0
    code, plan = setup.validate(plan_path)
    assert code == 0 and plan["validation"]["bone_influences"] == "passed"
    [mesh] = plan["validation"]["measurements"]["meshes"]
    assert mesh["max_bone_influences"] == 8
    assert mesh["bone_influence_counts"] == {"8": mesh["vertex_count"]}


def test_more_than_eight_influences_requires_review(setup: Setup) -> None:
    # This intentionally invalid asset is kept separate from normal pipeline fixtures.
    # The session fixture generated this intentionally invalid source beside the others.
    # It has one part: two bodies would keep it from export whatever was approved.
    many_source = setup.assets / "humanoid_a_all_influences.fbx"
    assert many_source.is_file()
    code = main(["extract", str(many_source), "--output-root", str(setup.root),
                 "--blender", setup.blender, "--config", str(setup.config)])
    assert code == 0
    asset_id = "asset-" + hashlib.sha256(many_source.read_bytes()).hexdigest()[:16]
    workspace = setup.root / asset_id
    plan_path = setup.root / "plans" / "many-influences" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 0
    assert main(["assemble", str(plan_path), "--output-root", str(setup.root),
                 "--blender", setup.blender]) == 0
    code, plan = setup.validate(plan_path)
    assert code == 1 and plan["status"] == "assembled"
    assert plan["validation"]["bone_influences"] == "needs_review"
    assert plan["validation"]["weight_integrity"] == "passed"
    finding = " ".join(plan["validation"]["findings"]["bone_influences"])
    assert "more than 8 bone influences" in finding
    assert "19" in finding

    # A person decides: without an approval it is not exported, with one it is.
    export = ["export", str(plan_path), "--output-root", str(setup.root),
              "--blender", setup.blender, "--config", str(setup.config)]
    assert main(export) == 2
    assert main(["approve", str(plan_path), "--subject", "validation",
                 "--check", "bone_influences", "--reviewer", "Kim"]) == 0
    assert main(export) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    schema = json.loads((SCHEMAS / "export-manifest.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(manifest)] == []
    assert manifest["validated"] is False
    assert [entry["check"] for entry in manifest["validation_approvals"]] == ["bone_influences"]


def test_what_unreal_breaks_on_import_does_not_pass(
        setup: Setup, capsys: pytest.CaptureFixture) -> None:
    def assembled(name: str) -> tuple[Path, list[str]]:
        source = setup.assets / f"{name}.fbx"
        assert main(["extract", str(source), "--output-root", str(setup.root),
                     "--blender", setup.blender, "--config", str(setup.config)]) == 0
        setup.workspaces[name] = setup.root / (
            "asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
        plan_path = setup.assembled(name, name, export_format="blend")
        return plan_path, ["export", str(plan_path), "--output-root", str(setup.root),
                           "--blender", setup.blender, "--config", str(setup.config)]

    # A second root bone would be dropped with everything on it: nobody can approve that.
    plan_path, export = assembled("humanoid_a_two_roots")
    code, plan = setup.validate(plan_path)
    assert code == 1 and plan["validation"]["engine_import"] == "failed"
    assert set(plan["validation"]["findings"]) == {"engine_import"}
    assert "Bone01, Bone20" in plan["validation"]["findings"]["engine_import"][0]
    assert main(["approve", str(plan_path), "--subject", "validation",
                 "--check", "engine_import", "--reviewer", "Kim"]) == 2
    assert main(export) == 2

    # A mirrored mesh is whole; whether its faces show the wrong way is for a person.
    plan_path, export = assembled("humanoid_a_mirrored_prop")
    code, plan = setup.validate(plan_path)
    assert code == 1 and plan["validation"]["engine_import"] == "needs_review"
    assert set(plan["validation"]["findings"]) == {"engine_import"}
    assert sorted(mesh["mirrored_in_scene"]
                  for mesh in plan["validation"]["measurements"]["meshes"]) == [False, True]
    assert main(export) == 2
    assert main(["approve", str(plan_path), "--subject", "validation",
                 "--check", "engine_import", "--reviewer", "Kim"]) == 0
    assert main(export) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    schema = read(SCHEMAS / "export-manifest.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(manifest)] == []
    assert [entry["check"] for entry in manifest["validation_approvals"]] == ["engine_import"]

    # The export's own settings decide which bones are written: a plan that was
    # validated for other settings, or before the check existed, is not let through.
    plan_path = setup.assembled("one-root", "humanoid_a", export_format="blend")
    code, plan = setup.validate(plan_path)
    assert code == 0
    plan["validation"]["measurements"]["skeleton"]["root_bones"].append("Helper")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    every_bone = setup.root / "every-bone.yaml"
    every_bone.write_text(setup.config.read_text(encoding="utf-8")
                          + "export:\n  deform_bones_only: false\n", encoding="utf-8")
    export = ["export", str(plan_path), "--output-root", str(setup.root),
              "--blender", setup.blender, "--config"]
    capsys.readouterr()
    assert main([*export, str(every_bone)]) == 2
    assert "2 root bones (Bone01, Helper)" in capsys.readouterr().err
    assert main([*export, str(every_bone), "--allow-unvalidated"]) == 0
    assert read(plan_path.parent / "export" / "export.json")["validated"] is False
    assert main([*export, str(setup.config)]) == 0
    assert read(plan_path.parent / "export" / "export.json")["validated"] is True


def test_duplicate_category_keeps_the_plan_from_being_validated(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    plan_path = setup.assembled("two-bodies", "humanoid_a", "humanoid_a_outfit")
    code, plan = setup.validate(plan_path)
    assert code == 1 and plan["status"] == "assembled"
    assert plan["validation"]["result"] == "needs_review"
    assert plan["validation"]["categories"] == "needs_review"
    assert plan["validation"]["intersections"] == "passed"  # one box lies inside the other
    assert "needs_review categories" in capsys.readouterr().out


def test_garments_of_two_assets_in_one_slot_wait_for_a_person(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    root, garments = setup.root / "garments", []
    for name, worn in (("humanoid_a_outfit", "jacket"), ("humanoid_a_shifted", "shirt")):
        config = setup.root / f"{worn}.yaml"
        config.write_text("extraction:\n  category_rules:\n    - {match: '*', category: clothing, "
                          f"subcategory: {worn}}}\n", encoding="utf-8")
        assert main(["extract", str(setup.assets / f"{name}.fbx"), "--output-root", str(root),
                     "--blender", setup.blender, "--config", str(config)]) == 0
        garments.append(root / setup.workspaces[name].name)
    body = setup.workspaces["humanoid_a"]
    plan_path = setup.root / "plans" / "two-tops" / "assembly-plan.json"
    assert main(["plan", str(body), *map(str, garments), "--target", str(body),
                 "--output", str(plan_path)]) == 0
    # The garments were extracted once more under this root, with other categories.
    options = ["--output-root", str(root), "--workspace", str(body), "--blender", setup.blender]
    capsys.readouterr()
    assert main(["assemble", str(plan_path), *options]) == 0
    assert "in the slot top" in capsys.readouterr().out
    assembled = read(plan_path)
    assert schema_errors(assembled) == []
    assert assembled["validation"]["garment_slots"] == "needs_review"

    # An assembly from before the check is judged when it is validated.
    for key in ("garment_slots", "garment_slot_parts", "findings"):
        del assembled["validation"][key]
    plan_path.write_text(json.dumps(assembled), encoding="utf-8")
    code, plan = setup.validate(plan_path)
    checks = plan["validation"]
    assert code == 1 and checks["categories"] == "passed"
    assert checks["garment_slots"] == checks["result"] == "needs_review"
    [said] = checks["findings"]["garment_slots"]
    assert "(jacket)" in said and "(shirt)" in said
    assert len(checks["garment_slot_parts"]["slots"]["top"]) == 2

    waiting = [name for name, result in checks.items() if result == "needs_review"
               and name not in ("result", "garment_slots")]
    for check in waiting:
        assert main(["approve", str(plan_path), "--subject", "validation", "--check", check,
                     "--reviewer", "Kim"]) == 0
    capsys.readouterr()
    assert main(["export", str(plan_path), *options]) == 2
    assert "garment_slots" in capsys.readouterr().err
    assert main(["approve", str(plan_path), "--subject", "validation", "--check",
                 "garment_slots", "--reviewer", "Kim"]) == 0
    approvals = read(plan_path.parent / "validation-approvals.json")
    schema = read(SCHEMAS / "validation-approvals.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(approvals)] == []
    assert main(["export", str(plan_path), *options]) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    schema = read(SCHEMAS / "export-manifest.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(manifest)] == []
    assert "garment_slots" in [entry["check"] for entry in manifest["validation_approvals"]]


def test_intersecting_parts_need_review(setup: Setup, capsys: pytest.CaptureFixture) -> None:
    plan_path = setup.assembled("crossing", "humanoid_a", "humanoid_a_shifted")
    code, plan = setup.validate(plan_path)
    checks = plan["validation"]
    assert code == 1 and plan["status"] == "assembled"
    assert checks["intersections"] == "needs_review" and checks["structure"] == "passed"
    assert checks["measurements"]["intersections"][0]["face_pairs"] > 0
    assert "intersect in" in checks["findings"]["intersections"][0]
    assert "needs_review intersections" in capsys.readouterr().out
    # Where the parts cross and how far: for the person who reviews, not for the verdict.
    crossing = checks["measurements"]["intersections"][0]
    for side in (crossing["in_a"], crossing["in_b"]):
        assert 0 < side["faces"] and 0 < side["area_share"] <= 1
        # One box is the other moved by less than its width.
        assert 0 < side["max_distance"] < crossing["extent"]
        assert side["bones"] and sum(entry["faces"] for entry in side["bones"]) <= side["faces"]
    assert "of its area" in checks["findings"]["intersections"][0]
    [review] = checks["review_files"]
    assert review["check"] == "intersections"
    review_file = plan_path.parent / review["file"]
    assert review["file"] == "review/intersections.blend" and review_file.is_file()
    assert hashlib.sha256(review_file.read_bytes()).hexdigest() == review["sha256"]


def test_a_crossing_a_person_asked_to_keep_is_not_asked_about_again(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    root, body = setup.root / "kept", setup.workspaces["humanoid_a"]
    config = setup.root / "worn.yaml"
    config.write_text("extraction:\n  category_rules:\n    - {match: '*', category: clothing, "
                      "subcategory: shirt}\n", encoding="utf-8")
    assert main(["extract", str(setup.assets / "humanoid_a_shifted.fbx"), "--output-root",
                 str(root), "--blender", setup.blender, "--config", str(config)]) == 0
    worn = root / setup.workspaces["humanoid_a_shifted"].name

    def assembled(root: Path, label: str) -> Path:
        plan_path = root / "assemblies" / label / "assembly-plan.json"
        assert main(["plan", str(body), str(worn), "--target", str(body),
                     "--output", str(plan_path)]) == 0
        assert main(["assemble", str(plan_path), "--output-root", str(root), "--workspace",
                     str(body), "--blender", setup.blender]) == 0
        return plan_path

    first = assembled(root, "first")
    approve = ["approve", str(first), "--subject", "validation", "--check", "intersections"]
    assert setup.validate(first)[1]["validation"]["intersections"] == "needs_review"
    assert main([*approve, "--reviewer", "Kim", "--kind", "development", "--keep-pairs"]) == 0
    [record] = (root / "pair-baselines").glob("pair-*.json")

    second = assembled(root, "second")
    capsys.readouterr()
    _, plan = setup.validate(second)
    checks = plan["validation"]
    assert checks["intersections"] == "passed"
    [used] = checks["approved_pairs"]
    assert used["pair_id"] == record.stem and used["approval"]["reviewer"] == "Kim"
    assert f"({record.stem}, development)" in capsys.readouterr().out
    [origin] = checks["intersection_origins"]
    assert (origin["origin"], origin["measured_on"]) == ("approved_pair", "approved_in_assembly")

    # The export names it; what else is open here is approved first.
    for check in [name for name, result in checks.items()
                  if result == "needs_review" and name != "result"]:
        assert main(["approve", str(second), "--subject", "validation", "--check", check,
                     "--reviewer", "Kim"]) == 0
    export = ["export", str(second), "--output-root", str(root), "--blender", setup.blender]
    assert main(export) == 0
    manifest = read(second.parent / "export" / "export.json")
    schema = read(SCHEMAS / "export-manifest.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(manifest)] == []
    assert [pair["pair_id"] for pair in manifest["approved_pairs"]] == [record.stem]
    assert any("development" in warning for warning in manifest["warnings"])

    # A smaller crossing on record than there is now: asked about again.
    kept = read(record)
    grown = json.loads(json.dumps(kept))
    grown["standing"]["pair"]["in_a"]["area"] *= 0.9
    record.write_text(json.dumps(grown), encoding="utf-8")
    checks = setup.validate(second)[1]["validation"]
    assert checks["intersections"] == "needs_review" and checks["approved_pairs"] == []
    assert "More than in the assembly in which a person approved it" in (
        checks["findings"]["intersections"][0])
    record.write_text(json.dumps(kept), encoding="utf-8")
    assert setup.validate(second)[1]["validation"]["intersections"] == "passed"

    # Taken back where it was given: the export is refused, and validation asks again.
    assert main([*approve, "--withdraw"]) == 0
    capsys.readouterr()
    assert main(export) == 2
    assert "no longer stands" in capsys.readouterr().err
    assert setup.validate(second)[1]["validation"]["intersections"] == "needs_review"


def test_parts_that_do_not_cross_leave_no_review_file(setup: Setup) -> None:
    plan_path = setup.assembled("alone", "humanoid_a")
    code, plan = setup.validate(plan_path)
    assert code == 0 and plan["validation"]["review_files"] == []
    assert not (plan_path.parent / "review" / "intersections.blend").exists()


def test_revalidating_and_reassembling(setup: Setup) -> None:
    plan_path = setup.assembled("again", "humanoid_a")
    assert setup.validate(plan_path)[0] == 0
    assert setup.validate(plan_path)[0] == 0  # a validated plan can be validated again
    assert main(["assemble", str(plan_path), "--output-root", str(setup.root),
                 "--blender", setup.blender]) == 0
    again = read(plan_path)
    assert again["status"] == "assembled" and "result" not in again["validation"]


def test_changed_or_unassembled_input_is_refused(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    plan_path = setup.assembled("tampered", "humanoid_a")
    output = plan_path.parent / read(plan_path)["output"]["path"]
    output.write_bytes(output.read_bytes() + b"\0")
    assert main(["validate", str(plan_path), "--blender", setup.blender]) == 2
    assert "changed since it was assembled" in capsys.readouterr().err
    assert read(plan_path)["status"] == "assembled"

    planned = tmp_path / "assembly-plan.json"
    assert main(["plan", str(setup.workspaces["humanoid_a"]),
                 "--target", str(setup.workspaces["humanoid_a"]), "--output", str(planned)]) == 0
    assert main(["validate", str(planned), "--blender", setup.blender]) == 2
    assert "Only an assembled plan" in capsys.readouterr().err


@pytest.mark.parametrize("export_format", ["fbx", "blend"])
def test_other_output_formats(setup: Setup, export_format: str) -> None:
    plan_path = setup.assembled(export_format, "humanoid_a", export_format=export_format)
    code, plan = setup.validate(plan_path)
    assert plan["validation"]["structure"] == "passed", plan["validation"]["findings"]
    assert plan["validation"]["pose_deformation"] == "passed"
    assert code == 0


def test_a_bend_over_the_limit_leaves_a_file_to_look_at(
    setup: Setup, blender: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    plan_path = setup.assembled("review", "humanoid_a")
    tight = tmp_path / "tight.yaml"
    tight.write_text(RULES + "validation:\n  max_pose_edge_stretch: 1.0001\n"
                     "deformation: {max_length_change: 0.00001}\n", encoding="utf-8")
    assert main(["validate", str(plan_path), "--blender", blender, "--config", str(tight)]) == 1
    plan = read(plan_path)
    assert schema_errors(plan) == []
    assert plan["validation"]["pose_deformation"] == "needs_review"
    [review] = plan["validation"]["review_files"]
    assert review["file"] == "review/pose_deformation.blend"
    assert review["check"] == "pose_deformation"
    written = plan_path.parent / review["file"]
    assert written.read_bytes()[:7] == b"BLENDER"
    assert hashlib.sha256(written.read_bytes()).hexdigest() == review["sha256"]
    assert str(written) in capsys.readouterr().out

    # The picture tool draws it with its colours and adds a close-up of the red part.
    try:
        done = render_views.render(blender, [("bend", written)], tmp_path / "views",
                                   width=64, height=96, color_attribute="edge_change")
    except BlenderRunError as error:
        done = None
        print(f"not rendered: {str(error)[-200:]}")
    if done is not None:
        [entry] = done["files"]
        assert entry["color_attribute"] == "edge_change"
        assert entry["detail"]["sheet"] == "bend_detail.png"
        assert (tmp_path / "views" / "bend_detail.png").is_file()

    # Validating within the limit again removes the file: it described another run.
    code, plan = setup.validate(plan_path)
    assert code == 0 and plan["validation"]["review_files"] == []
    assert not (plan_path.parent / "review").exists()


def test_a_point_far_below_the_floor_does_not_make_a_character_tall(
    blender: str, tmp_path: Path
) -> None:
    """Against a height of 24 metres nothing tears; two game rigs had such a bone."""
    script = tmp_path / "size.py"
    script.write_text(f"""
import sys
sys.path.insert(0, {str(REPO_ROOT / "src")!r})
import bpy
from modularcharacter.adapters.blender.scene import character_size
armature = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
bpy.context.scene.collection.objects.link(armature)
bpy.context.view_layer.objects.active = armature
bpy.ops.object.mode_set(mode="EDIT")
made = {{}}
for name, parent, z in (("root", None, 0), ("hips", "root", 1), ("head", "hips", 1.6),
                        ("drone", "root", 1), ("gunfire", "drone", -22)):
    bone = made[name] = armature.data.edit_bones.new(name)
    bone.head, bone.tail = (0, 0, z), (0, 0, z + 0.1)
    bone.parent = made.get(parent)
bpy.ops.object.mode_set(mode="OBJECT")
mesh = bpy.data.meshes.new("body")
mesh.from_pydata([(0, 0, 1), (1, 0, 1), (0, 0, 1.6)], [], [(0, 1, 2)])
body = bpy.data.objects.new("body", mesh)
body.vertex_groups.new(name="hips").add([0, 1], 1.0, "REPLACE")
body.vertex_groups.new(name="head").add([2], 1.0, "REPLACE")
body.vertex_groups.new(name="gunfire").add([0], 0.0, "REPLACE")
print("size", round(character_size(armature, [body]), 4))
""", encoding="utf-8")
    done = subprocess.run([blender, "--background", "--factory-startup",
                           "--python-exit-code", "1", "--python", str(script)],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-500:] + done.stderr[-500:]
    assert "size 1.6\n" in done.stdout.replace("\r\n", "\n")


def test_several_bones_posed_at_once_are_measured_and_not_judged(setup: Setup) -> None:
    plan_path = setup.assembled("compound", "humanoid_a_all_influences", "humanoid_a_shifted")
    code, plan = setup.validate(plan_path)
    measured = plan["validation"]["measurements"]
    compound = measured["compound_poses"]
    assert compound["status"] == "measured" and compound["missing"] == []
    poses = {pose["name"]: pose for pose in compound["poses"]}
    assert list(poses) == ["arms_raised_elbows_bent", "arms_forward", "crouch", "spine_twist"]
    # The limbs were found by where the bones are: the fixture's names say nothing.
    assert [turn["role"] for turn in poses["crouch"]["turns"]] == [
        "left_thigh", "right_thigh", "left_calf", "right_calf"]
    assert len({turn["bone"] for pose in poses.values() for turn in pose["turns"]}) >= 9
    meshes = {mesh["name"] for mesh in measured["meshes"]}
    for pose in poses.values():
        assert pose["finite"] and pose["skipped"] == [] and set(pose["meshes"]) == meshes
        assert all(entry["max_edge_stretch"] >= 1.0 and "torn" in entry["tears"]
                   for entry in pose["meshes"].values())
    assert max(entry["max_edge_stretch"] for pose in poses.values()
               for entry in pose["meshes"].values()) > 1.0     # the poses did move the meshes
    # Where the parts cross in a pose, with what they cross at rest beside it.
    at_rest = measured["intersections"][0]["face_pairs"]
    [raised] = poses["arms_raised_elbows_bent"]["intersections"]
    assert raised["face_pairs_at_rest"] == at_rest and raised["face_pairs"] > 0
    assert raised["in_a"]["faces"] > 0
    # Two bodies: nothing says which of them a garment would be worn on, and there is none.
    assert measured["fit"]["status"] == "not_measured" and measured["fit"]["garments"] == []
    symmetry = measured["weight_symmetry"]
    assert symmetry["mirrored_bone_pairs"] >= 6 and set(symmetry["meshes"]) == meshes
    compared = [entry for entry in symmetry["meshes"].values()
                if entry["pairs_compared"]]
    assert compared  # the all-influences mesh carries both sides of every mirrored pair
    for entry in compared:
        assert entry["pairs_compared"] == symmetry["mirrored_bone_pairs"]
        assert 0 <= entry["max_difference"] <= 1
    for entry in symmetry["meshes"].values():
        if not entry["pairs_compared"]:
            assert entry["max_difference"] is None and entry["worst"] == []
    # None of it is judged: the verdict is what it was without these measurements.
    checks = plan["validation"]
    assert checks["pose_deformation"] == "passed" and code == 1
    assert checks["bone_influences"] == "needs_review"
    assert set(checks["findings"]) == {"intersections", "bone_influences"}
