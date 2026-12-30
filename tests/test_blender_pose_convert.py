"""T-pose to A-pose conversion of a rigged asset, against a real Blender."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter import cli
from modularcharacter.adapters.blender.runner import BlenderRunError
from modularcharacter.cli import main
from conftest import REPO_ROOT, run_blender

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n"
         "    - {match: sleeve, category: clothing, applies_to: object}\n")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def asset_id(path: Path) -> str:
    return "asset-" + hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class Run:
    """`extract` of the T-pose fixture with a given `pose` configuration."""

    def __init__(self, root: Path, blender: str, assets: Path, pose: str = "",
                 source_name: str = "humanoid_t_sleeve") -> None:
        self.root = root
        self.config = root / "pipeline.yaml"
        self.config.write_text(RULES + pose, encoding="utf-8")
        self.source_file = assets / f"{source_name}.fbx"
        before = hashlib.sha256(self.source_file.read_bytes()).hexdigest()
        self.code = main(["extract", str(self.source_file), "--output-root", str(root),
                          "--blender", blender, "--config", str(self.config)])
        assert hashlib.sha256(self.source_file.read_bytes()).hexdigest() == before
        self.source = root / asset_id(self.source_file)
        self.profile = read(self.source / "pose-profile.json")
        self.derived = root / str(self.profile["derived_asset_id"])

    def parts(self, workspace: Path) -> dict[str, dict]:
        records = [read(workspace / entry["record"])
                   for entry in read(workspace / "character.json")["parts"]]
        return {record["extraction"]["object_name"]: record for record in records}


@pytest.fixture(scope="module")
def run(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Run:
    return Run(tmp_path_factory.mktemp("convert"), blender, assets)


def test_conversion_is_recorded_and_needs_review_by_default(run: Run) -> None:
    assert run.code == 0
    profile = run.profile
    assert errors("pose-profile.schema.json", profile) == []
    assert (profile["source_pose"], profile["result_pose"]) == ("t_pose", "a_pose")
    assert profile["normalization_method"] == "bone_transform" and profile["bind_pose_baked"]
    assert profile["status"] == "needs_review" and profile["review_required"] is True
    assert "pose.accept_converted is off" in profile["validation"]["reasons"][-1]
    assert profile["parameters"]["source_arm_angles"]["mean"] == pytest.approx(0.0, abs=0.01)
    assert profile["parameters"]["arm_angles"]["left"] == pytest.approx(45.0, abs=0.01)
    assert profile["parameters"]["arm_angles"]["right"] == pytest.approx(45.0, abs=0.01)
    assert set(profile["preservation"].values()) == {"preserved"}
    assert profile["validation"]["distortion"] == "passed"
    assert profile["validation"]["self_intersection"] == "passed"
    assert {mesh["self_crossings"]["pairs_after"]
            for mesh in profile["parameters"]["meshes"]} == {0}
    assert profile["validation"]["deformation"] == "not_run"
    assert profile["output_skeleton_profile_id"] != profile["source_skeleton_profile_id"]
    assert any("Animation was removed" in warning for warning in profile["warnings"])


def test_source_workspace_points_at_the_derived_asset(run: Run) -> None:
    manifest = read(run.source / "manifest.json")
    assert errors("manifest.schema.json", manifest) == []
    stage = manifest["stages"]["pose_normalization"]
    assert stage["derived_asset_id"] == run.derived.name
    assert (run.source / stage["derived_file"]).is_file()
    assert stage["derived_file"] in manifest["files"]
    assert (stage["source_pose"], stage["result_pose"]) == ("t_pose", "a_pose")
    assert "extraction" not in manifest["stages"]  # the parts come from the derived asset
    assert read(run.source / "character.json")["parts"] == []


def test_derived_workspace_holds_the_converted_asset_and_its_parts(run: Run) -> None:
    manifest = read(run.derived / "manifest.json")
    assert errors("manifest.schema.json", manifest) == []
    assert manifest["derived_from"] == {
        "asset_id": run.source.name,
        "sha256": hashlib.sha256(run.source_file.read_bytes()).hexdigest(),
        "pose_profile_id": run.profile["pose_profile_id"],
    }
    assert manifest["source"]["sha256"] == run.profile["derived_asset_sha256"]
    assert read(run.derived / "pose-profile.json") == run.profile
    parts = run.parts(run.derived)
    assert set(parts) == {"Body", "Sleeve"}
    for part in parts.values():
        assert errors("part.schema.json", part) == []
        assert part["source_asset_id"] == run.derived.name
        assert part["pose_profile_id"] == run.profile["pose_profile_id"]
        assert part["pose_status"] == "needs_review"
        assert part["transform"]["pose"] == part["rig"]["pose"] == "a_pose"
        assert part["rig"]["skeleton_profile_id"] == run.profile["output_skeleton_profile_id"]
        assert part["rig"]["weight_status"] == "valid"


def test_mesh_followed_the_arm_and_kept_its_data(run: Run) -> None:
    report = read(run.derived / "inspection.json")
    assert report["actions"] == []
    sleeve = next(obj for obj in report["objects"] if obj["name"] == "Sleeve")
    low, high = sleeve["bounds_world"]["min"], sleeve["bounds_world"]["max"]
    center = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
    reach = 0.14 * math.cos(math.radians(45.0))
    assert center == pytest.approx([0.18 + reach, 0.0, 1.45 - reach], abs=1e-3)
    assert sleeve["mesh"]["vertex_count"] == 8 and sleeve["mesh"]["polygon_count"] == 6
    assert sleeve["mesh"]["shape_keys"] == ["Basis", "Bulge", "Long"]
    assert sleeve["mesh"]["uv_layers"] and sleeve["mesh"]["weighted_vertex_count"] == 8
    stretch = {mesh["name"]: mesh["max_edge_stretch"]
               for mesh in run.profile["parameters"]["meshes"]}
    assert stretch["Sleeve"] == pytest.approx(1.0, abs=1e-4)  # it turned rigidly
    assert 1.0 <= stretch["Body"] <= 1.5
    # The distribution behind the worst edge is recorded for every mesh.
    for mesh in run.profile["parameters"]["meshes"]:
        changes = mesh["edge_changes"]
        assert changes["edge_count"] == mesh["edge_count"] == 12
        assert changes["limit"] == 1.5 and changes["over_limit_count"] == 0
        assert changes["max"] == pytest.approx(mesh["max_edge_stretch"], abs=1e-5)
        assert changes["percentiles"]["p50"] <= changes["percentiles"]["p999"] <= changes["max"]
    sleeve_mesh = next(m for m in run.profile["parameters"]["meshes"] if m["name"] == "Sleeve")
    assert sleeve_mesh["surface_area_ratio"] == pytest.approx(1.0, abs=1e-4)
    assert sleeve_mesh["volume_ratio"] == pytest.approx(1.0, abs=1e-4)


def test_converted_parts_are_rejected_until_accepted(run: Run, tmp_path: Path) -> None:
    plan_path = tmp_path / "plan.json"
    assert main(["plan", str(run.derived), "--target", str(run.derived),
                 "--output", str(plan_path)]) == 1
    for entry in read(plan_path)["parts"]:
        assert entry["compatibility_class"] == "exact"
        assert entry["reason_codes"] == ["pose_not_validated"]


def test_accepted_conversion_assembles_under_the_default_gate_policy(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    accepted = Run(tmp_path, blender, assets, "pose: {accept_converted: true}\n")
    assert accepted.profile["status"] == "passed" and not accepted.profile["review_required"]
    assert accepted.profile["parameters"]["accept_converted"] is True
    assert accepted.profile["pose_profile_id"] != ""
    plan_path = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(accepted.derived), "--target", str(accepted.derived),
                 "--output", str(plan_path)]) == 0
    assert read(plan_path)["policy"]["experimental_override"] is False
    assert main(["assemble", str(plan_path), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    done = read(plan_path)
    assert done["status"] == "assembled" and len(done["assembly"]["parts"]) == 2
    assert done["validation"]["pose_profiles"] == "passed"


def test_rerun_reuses_the_same_derived_asset(blender: str, assets: Path, tmp_path: Path) -> None:
    first = Run(tmp_path, blender, assets)
    second = Run(tmp_path, blender, assets)
    assert first.derived == second.derived
    assert second.profile["pose_profile_id"] == first.profile["pose_profile_id"]
    assert [path.name for path in (second.source / "derived").iterdir()] == [
        second.derived.name + ".blend"]
    assert len(second.parts(second.derived)) == 2
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_dir()) == sorted(
        [second.source.name, second.derived.name])


def test_conversion_can_be_turned_off(blender: str, assets: Path, tmp_path: Path) -> None:
    off = Run(tmp_path, blender, assets, "pose: {convert: false}\n")
    assert off.profile["normalization_method"] == "none"
    assert off.profile["derived_asset_id"] is None and off.profile["result_pose"] == "t_pose"
    assert set(off.parts(off.source)) == {"Body", "Sleeve"}
    assert not (off.source / "derived").exists()


def test_failed_conversion_falls_back_to_the_source_and_says_so(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = cli.run_blender_script

    def fail_conversion(blender_path, script, script_args, **options):
        if script.name == "blender_pose_convert.py":
            raise BlenderRunError("simulated conversion crash")
        return real(blender_path, script, script_args, **options)

    monkeypatch.setattr(cli, "run_blender_script", fail_conversion)
    failed = Run(tmp_path, blender, assets)
    assert failed.code == 0
    assert failed.profile["status"] == "needs_review"
    assert failed.profile["normalization_method"] == "none"
    assert any("Conversion to A-pose failed" in warning for warning in failed.profile["warnings"])
    assert errors("pose-profile.schema.json", failed.profile) == []
    parts = failed.parts(failed.source)
    assert {part["transform"]["pose"] for part in parts.values()} == {"t_pose"}
    assert not list((failed.source / "derived").glob("*"))


def test_a_conversion_over_the_limit_leaves_a_file_to_look_at(
    run: Run, blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    # Within the limit there is nothing to review.
    assert run.profile["parameters"]["review_file"] is None
    assert not (run.source / "review").exists()

    tight = Run(tmp_path, blender, assets, "pose: {max_edge_stretch: 1.0001}\n"
                "deformation: {max_length_change: 0.00001}\n",
                source_name="humanoid_t_sleeve_deforming")
    assert tight.profile["status"] == "needs_review"
    assert tight.profile["parameters"]["review_file"] == "review/pose_conversion.blend"
    review = tight.source / "review" / "pose_conversion.blend"
    assert review.read_bytes()[:7] == b"BLENDER"
    stage = read(tight.source / "manifest.json")["stages"]["pose_normalization"]
    assert stage["derived_file"].startswith("derived/")  # still the converted asset
    assert "review/pose_conversion.blend" in stage["files"]
    assert str(review) in capsys.readouterr().out
    # The body bent and is in the file; the sleeve turned rigidly and is not.
    over = {mesh["name"] for mesh in tight.profile["parameters"]["meshes"]
            if mesh["tears"]["torn"]}
    assert over == {"Body"}


def test_a_sleeve_turned_into_the_mesh_it_belongs_to_needs_review(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: body, category: body, applies_to: object}\n"
                      "    - {match: coat, category: clothing, applies_to: object}\n"
                      "pose: {accept_converted: true}\n", encoding="utf-8")
    source = assets / "humanoid_t_pouch.fbx"
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    workspace = tmp_path / asset_id(source)
    profile = read(workspace / "pose-profile.json")
    assert errors("pose-profile.schema.json", profile) == []
    meshes = {mesh["name"]: mesh["self_crossings"] for mesh in profile["parameters"]["meshes"]}
    assert (meshes["Body"]["pairs_before"], meshes["Body"]["pairs_after"]) == (0, 0)
    coat = meshes["Coat"]
    # The flap was in the pouch before and still is; only the sleeve is the conversion's.
    assert coat["pairs_before"] > 0 and coat["added_pairs"] > 0
    assert coat["pairs_after"] == coat["pairs_before"] + coat["added_pairs"]
    assert coat["touching_pairs"] == 0
    [place] = coat["added_at"]
    assert place["pairs"] == coat["added_pairs"] and len(set(place["bones"])) == 2
    assert "Bone02" in place["bones"]
    # Not torn, and accept_converted is on: this alone holds it.
    assert profile["validation"]["distortion"] == "passed"
    assert profile["validation"]["self_intersection"] == "needs_review"
    assert profile["status"] == "needs_review"
    [reason] = profile["validation"]["reasons"]
    assert reason.startswith("Coat crosses itself where it did not before")
    derived = tmp_path / profile["derived_asset_id"]
    records = [read(derived / entry["record"])
               for entry in read(derived / "character.json")["parts"]]
    assert {record["pose_status"] for record in records} == {"needs_review"}

    # The file to look at has the coat alone, with the sleeve and the pouch marked.
    assert profile["parameters"]["review_file"] == "review/pose_conversion.blend"
    review = workspace / "review" / "pose_conversion.blend"
    assert str(review) in capsys.readouterr().out
    expression = (
        "import bpy; [obj] = bpy.data.objects; mesh = obj.data; "
        "marked = [i for i, c in enumerate(mesh.color_attributes['intersection'].data) "
        "if c.color[1] < 0.5]; "
        "print('MARKED', obj.name, len(mesh.vertices), len(marked), "
        "mesh.color_attributes.active_color.name, 'edge_change' in mesh.color_attributes)")
    done = run_blender(blender, str(review), "--python-exit-code", "1",
                       "--python-expr", expression)
    assert done.returncode == 0, done.stdout + done.stderr
    [line] = [line for line in done.stdout.splitlines() if line.startswith("MARKED")]
    _, name, vertices, marked, active, has_edges = line.split()
    assert (name, int(vertices), active, has_edges) == ("Coat_converted", 24, "edge_change",
                                                        "True")
    assert 0 < int(marked) <= 16  # nothing of the flap


def test_uneven_arms_are_each_turned_by_their_own_amount(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    source = assets / "humanoid_uneven.fbx"  # left arm 45 degrees down, right arm level
    assert main(["pose", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    profile = read(tmp_path / asset_id(source) / "pose-profile.json")
    assert errors("pose-profile.schema.json", profile) == []
    assert (profile["source_pose"], profile["result_pose"]) == ("other", "a_pose")
    assert profile["parameters"]["source_arm_angles"]["right"] == pytest.approx(0.0, abs=0.01)
    assert profile["parameters"]["arm_angles"]["left"] == pytest.approx(45.0, abs=0.01)
    assert profile["parameters"]["arm_angles"]["right"] == pytest.approx(45.0, abs=0.01)
    assert profile["status"] == "needs_review"  # as for every conversion


@pytest.mark.parametrize("repair", [False, True])
def test_a_cape_that_follows_the_arm(
    blender: str, assets: Path, tmp_path: Path, repair: bool
) -> None:
    """A corner of the cape has forearm weight, as automatic rigging gives it."""
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: '*', category: clothing, applies_to: object}\n"
                      "pose: {accept_converted: true, repair_stray_weights: "
                      f"{str(repair).lower()}}}\n", encoding="utf-8")
    source = assets / "humanoid_t_cape.fbx"
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    profile = read(tmp_path / asset_id(source) / "pose-profile.json")
    assert errors("pose-profile.schema.json", profile) == []
    stray = profile["parameters"]["stray_weights"]
    patch, = stray["patches"]
    assert (patch["mesh"], patch["limb"]) == ("Cape", "left_arm")
    assert patch["min"][0] > 0.2 and patch["max"][2] < 0.7
    stretch = {mesh["name"]: mesh["max_edge_stretch"]
               for mesh in profile["parameters"]["meshes"]}
    if repair:
        assert stray["changed_vertices"] == patch["vertex_count"]
        assert stretch["Cape"] == pytest.approx(1.0, abs=1e-3)
        assert profile["status"] == "passed"
        assert profile["preservation"]["weights"] == "changed"
        assert any("weight on limbs far away" in warning for warning in profile["warnings"])
    else:
        assert stray["changed_vertices"] == 0 and stretch["Cape"] > 1.5
        assert profile["status"] == "needs_review"
        assert profile["preservation"]["weights"] == "preserved"
        assert any("pose.repair_stray_weights" in reason
                   for reason in profile["validation"]["reasons"])


def test_a_cape_gets_bones_of_its_own(blender: str, assets: Path, tmp_path: Path) -> None:
    """Without them the sheet tears between chest and hips when the back bends."""
    source = assets / "humanoid_t_cape_wide.fbx"
    results = {}
    for bones in (False, True):
        root = tmp_path / str(bones)
        root.mkdir()
        config = root / "pipeline.yaml"
        config.write_text("extraction:\n  category_rules:\n"
                          "    - {match: body, category: body, applies_to: object}\n"
                          "    - {match: cape, category: clothing, applies_to: object}\n"
                          f"pose: {{accept_converted: true, cape_bones: {str(bones).lower()}}}\n",
                          encoding="utf-8")
        rooted = ["--output-root", str(root), "--blender", blender, "--config", str(config)]
        assert main(["extract", str(source), *rooted]) == 0
        profile = read(root / asset_id(source) / "pose-profile.json")
        assert errors("pose-profile.schema.json", profile) == []
        assert profile["status"] == "passed", profile["validation"]["reasons"]
        workspace = root / profile["derived_asset_id"]
        plan = root / "plan" / "assembly-plan.json"
        assert main(["plan", str(workspace), "--target", str(workspace),
                     "--output", str(plan)]) == 0
        assert main(["assemble", str(plan), *rooted]) == 0
        main(["validate", str(plan), *rooted[2:]])
        results[bones] = profile, read(plan)["validation"]["measurements"]["pose"]

    plain, chained = results[False][0], results[True][0]
    assert plain["parameters"]["cape"] is None
    cape = chained["parameters"]["cape"]
    assert cape["mesh"] == "Cape" and len(cape["bones"]) == 20
    assert chained["preservation"]["weights"] == "changed"
    # Every bone swings about the character's sideways axis, also under a scaled armature.
    skeleton = next(profile for profile in (
        read(path) for path in (tmp_path / "True" / chained["derived_asset_id"]
                                / "skeletons").glob("*.json")))
    for bone in skeleton["bones"]:
        if bone["name"].startswith("cape_"):
            sideways = [row[0] for row in bone["rest_matrix"][:3]]
            length = math.hypot(*sideways)
            assert abs(sideways[0] / length) == pytest.approx(1.0, abs=1e-4), bone["name"]
    assert any("20 cape bones" in warning for warning in chained["warnings"])
    assert plain["derived_asset_id"] != chained["derived_asset_id"]
    assert plain["parameters"]["arm_bones"] == chained["parameters"]["arm_bones"]
    # The trial in Unreal finds the parts of the body it moves.
    export = tmp_path / "True" / "plan"
    main(["export", str(export / "assembly-plan.json"), "--blender", blender,
          "--name", "Caped", "--allow-unvalidated"])
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                       str(REPO_ROOT / "scripts" / "blender_cape_trial.py"), "--", "prepare",
                       "--export", str(export / "export"), "--work", str(tmp_path))
    assert done.returncode == 0, done.stdout + done.stderr
    job = read(tmp_path / "job.json")
    roles, (cloth,) = job["roles"], job["cloths"]
    assert cloth["name"] == "cape" and not cloth["closed"]
    assert cloth["chain_roots"] == [f"cape_{chain:02d}_01" for chain in range(1, 6)]
    heads = {bone["name"]: [row[3] for row in bone["rest_matrix"][:3]]
             for bone in skeleton["bones"]}
    assert heads[roles["left_calf"][0]] == pytest.approx([0.1, 0.0, 0.55], abs=1e-3)
    assert heads[roles["right_thigh"][0]] == pytest.approx([-0.1, 0.0, 1.0], abs=1e-3)
    assert len(roles["spine"]) == 2  # up to the bone the cape hangs on

    assert any(entry["mesh"].startswith("part-") for entry in results[False][1]["torn_poses"])
    assert results[True][1]["torn_poses"] == []


def test_a_skirt_is_cut_free_and_gets_bones_of_its_own(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """The fixture's skirt is skinned to both legs and one surface with the boots."""
    source = assets / "humanoid_t_skirt.fbx"
    results = {}
    for bones in (False, True):
        root = tmp_path / str(bones)
        root.mkdir()
        config = root / "pipeline.yaml"
        config.write_text("extraction:\n  category_rules:\n"
                          "    - {match: body, category: body, applies_to: object}\n"
                          "    - {match: skirt, category: clothing, applies_to: object}\n"
                          f"pose: {{accept_converted: true, skirt_bones: {str(bones).lower()}}}\n",
                          encoding="utf-8")
        rooted = ["--output-root", str(root), "--blender", blender, "--config", str(config)]
        assert main(["extract", str(source), *rooted]) == 0
        profile = read(root / asset_id(source) / "pose-profile.json")
        assert errors("pose-profile.schema.json", profile) == []
        assert profile["status"] == "passed", profile["warnings"]
        workspace = root / profile["derived_asset_id"]
        plan = root / "plan" / "assembly-plan.json"
        assert main(["plan", str(workspace), "--target", str(workspace),
                     "--output", str(plan)]) == 0
        assert main(["assemble", str(plan), *rooted]) == 0
        main(["validate", str(plan), *rooted[2:]])
        report = read(workspace / "inspection.json")
        mesh = next(obj for obj in report["objects"] if obj["name"] == "Skirt")
        results[bones] = profile, mesh, read(plan)["validation"]["measurements"]["pose"]

    skirt = results[True][0]["parameters"]["skirt"]
    assert skirt["mesh"] == "Skirt" and len(skirt["bones"]) == 24 and skirt["cut_edges"] > 0
    assert any("24 skirt bones" in warning for warning in results[True][0]["warnings"])
    plain, cut = results[False][1], results[True][1]
    assert cut["mesh"]["polygon_count"] == plain["mesh"]["polygon_count"]
    assert cut["mesh"]["vertex_count"] > plain["mesh"]["vertex_count"]
    assert cut["mesh"]["uv_layers"] == plain["mesh"]["uv_layers"]
    for corner in ("min", "max"):  # nothing moved
        assert cut["bounds_world"][corner] == pytest.approx(
            plain["bounds_world"][corner], abs=1e-4)
    assert results[False][2]["torn_poses"] and results[True][2]["torn_poses"] == []


def test_a_coat_in_a_pose_gets_bones_and_keeps_the_pose(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: '*', category: body, applies_to: object}\n"
                      "pose: {accept_converted: true, skirt_bones: true}\n", encoding="utf-8")
    rooted = ["--output-root", str(tmp_path), "--blender", blender, "--config", str(config)]
    source = assets / "humanoid_a_coat.fbx"
    assert main(["extract", str(source), *rooted]) == 0
    profile = read(tmp_path / asset_id(source) / "pose-profile.json")
    assert errors("pose-profile.schema.json", profile) == []
    assert (profile["source_pose"], profile["result_pose"]) == ("a_pose", "a_pose")
    assert profile["status"] == "passed", profile["warnings"]
    parameters = profile["parameters"]
    assert parameters["target_arm_angle"] is None and parameters["max_edge_stretch"] == \
        pytest.approx(1.0, abs=1e-3)
    assert parameters["arm_angles"] == pytest.approx(parameters["source_arm_angles"], abs=0.01)
    heads = {bone["name"]: bone["head"] for bone in parameters["skirt"]["bones"]}
    assert len(heads) == 24
    # The first chain at the left edge of the opening, the last at the right one.
    assert heads["skirt_01_01"][0] > 0.2 and heads["skirt_08_01"][0] < -0.2
    assert heads["skirt_01_01"][1] < -0.1 and heads["skirt_08_01"][1] < -0.1

    # Without such cloth there is nothing to make a copy for.
    plain = assets / "humanoid_a.fbx"
    assert main(["extract", str(plain), *rooted]) == 0
    kept = read(tmp_path / asset_id(plain) / "pose-profile.json")
    assert kept["derived_asset_id"] is None and kept["status"] == "passed"
    assert any("left as it is" in warning for warning in kept["warnings"])
    assert not list((tmp_path / asset_id(plain)).glob("derived/*"))
