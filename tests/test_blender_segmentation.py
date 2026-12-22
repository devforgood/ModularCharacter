"""End-to-end tests of `modularcharacter segment` on a generated Blender asset.

These check the topology-only path and the path from masks over view renders
of issue #13. No model runs and no real character is involved: the masks are
painted from the known labels by tests/blender/make_view_masks.py.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.segmentation.labels import label_iou
from modularcharacter.core.segmentation.pipeline import analyze_mesh
from modularcharacter.core.segmentation.reconstruction import plan_cut
from segmentation_meshes import strap_faces, tube

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = ROOT / "tests" / "blender" / "make_segmentation_fixture.py"
MAKE_MASKS = ROOT / "tests" / "blender" / "make_view_masks.py"
SIZE = 256


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schema_errors(report: dict) -> list[str]:
    schema = read(ROOT / "schemas" / "segmentation-report.schema.json")
    return [error.message for error in Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER).iter_errors(report)]


@pytest.fixture(scope="module")
def character(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One mesh object: body, clothes on the same surface and material, an accessory."""
    directory = tmp_path_factory.mktemp("segmentation_fixture")
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(MAKE_FIXTURE),
         "--", str(directory / "character.blend")],
        capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return directory / "character.blend"


def run(source: Path, root: Path, *more: str) -> tuple[int, Path]:
    code = main(["segment", str(source), "--output-root", str(root), *more])
    return code, root / ("asset-" + digest(source)[:16]) / "segmentation"


def test_analysis_alone_describes_the_mesh_and_changes_nothing(
        character: Path, tmp_path: Path) -> None:
    before = digest(character)
    code, workspace = run(character, tmp_path)
    assert code == 0
    assert digest(character) == before
    assert sorted(path.name for path in workspace.iterdir()) == ["segmentation-report.json"]
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["status"] == "analyzed" and not report["review_required"]
    assert report["source"] == {"file_name": "character.blend", "sha256": before,
                                "unchanged": True}
    assert report["method"] == "topology_only" and report["model"] is None
    assert report["confidence"] is None
    assert report["stages"] == {
        "mesh_analysis": "completed", "label_input": "not_requested",
        "refinement": "not_requested", "boundary_measurement": "not_requested",
        "multi_view_rendering": "not_requested", "vision": "not_requested",
        "evidence_fusion": "not_requested", "boundary_reconstruction": "not_requested",
        "separation": "not_implemented"}
    assert report["environment"]["blender_version"]
    assert [entry["name"] for entry in report["objects"]] == ["Character"]
    found = report["objects"][0]
    mesh = tube()
    assert found["polygon_count"] == len(mesh["polygons"])
    assert found["vertex_count"] == len(mesh["positions"])
    assert found["materials"] == ["Skin_And_Cloth", "Metal"]
    assert found["armature"] == "Rig"
    assert found["attributes"] == {
        "uv_layers": ["UVMap", "Lightmap"], "color_attributes": ["Tint"],
        "vertex_groups": ["Lower", "Upper", "seg_clothing", "seg_accessory"],
        "shape_keys": ["Basis", "Wider"], "custom_split_normals": False,
        "other_attributes": ["wear"]}
    analysis = found["analysis"]
    # One object, two pieces; the tube's seam is open only until it is welded.
    assert not analysis["single_connected_surface"]
    assert analysis["welded"]["connected_component_count"] == 2
    assert analysis["raw"]["boundary_edge_count"] == analysis["welded"]["boundary_edge_count"] + 40
    assert analysis["seam_link_count"] == 20
    assert [entry["face_count"] for entry in analysis["components"]] == [912, 8]


def test_ragged_labels_from_a_file_are_refined(character: Path, tmp_path: Path) -> None:
    before = digest(character)
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-ragged.json"))
    assert code == 0
    assert digest(character) == before
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["status"] == "completed" and not report["review_required"]
    assert report["target_object"] == "Character"
    assert report["label_source"]["kind"] == "file"
    assert report["label_source"]["sha256"] == digest(character.parent / "labels-ragged.json")
    assert report["label_source"]["file_name"] == "labels-ragged.json"
    assert report["stages"]["refinement"] == "completed"
    assert report["boundary"]["irregularity_change"] <= -0.5
    assert report["refinement"]["status"] == "refined"
    assert report["refinement"]["thin_region_faces_restored"] == 14
    assert report["label_counts"]["after"]["unknown"]["face_count"] == 0
    assert report["label_counts"]["before"]["unknown"]["face_count"] == 6

    names = ["face-features.json", "labels-input.json", "labels-refined.json"]
    assert report["files"] == {name: digest(workspace / name) for name in names}
    truth = read(character.parent / "labels-truth.json")["labels"]
    given = read(workspace / "labels-input.json")
    refined = read(workspace / "labels-refined.json")
    assert given["labels"] == read(character.parent / "labels-ragged.json")["labels"]
    assert refined["object"] == "Character" and refined["face_count"] == len(truth)
    features = read(workspace / "face-features.json")
    assert features["face_count"] == len(truth) == len(features["area"])
    assert set(features["material_index"]) == {0, 1}
    assert len(features["uv_area"]) == len(truth) and max(features["uv_area"]) > 0
    assert set(features["dominant_vertex_group"]) <= {0, 1, 2, 3}
    assert len(set(features["component"])) == 2 and len(set(features["raw_component"])) == 2
    # The faces are the ones Blender has, in its order: the labels fit the truth.
    found = label_iou(refined["labels"], truth, features["area"])
    assert found["clothing"] >= 0.9 and found["body"] >= 0.9 and found["accessory"] == 1.0
    assert all(refined["labels"][face] == "clothing" for face in strap_faces(tube()))

    # The refined labels are a label file themselves and are stable when given back.
    code, _ = run(character, tmp_path, "--labels", str(workspace / "labels-refined.json"))
    again = read(workspace / "segmentation-report.json")
    assert code == 0 and again["refinement"]["changed_face_count"] == 0
    assert again["label_source"]["file_name"] == "labels-refined.json"
    assert read(workspace / "labels-refined.json")["labels"] == refined["labels"]


def test_labels_from_vertex_groups(character: Path, tmp_path: Path) -> None:
    code, workspace = run(character, tmp_path, "--vertex-group", "seg_clothing=clothing",
                          "--vertex-group", "seg_accessory=accessory",
                          "--vertex-group", "seg_missing=body", "--default-label", "body")
    assert code == 0
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["label_source"] == {
        "kind": "vertex_groups", "file_name": None, "sha256": None, "has_probabilities": False,
        "vertex_groups": {"seg_accessory": "accessory", "seg_clothing": "clothing"},
        "default_label": "body", "conflicting_face_count": 0}
    assert any("seg_missing" in warning for warning in report["warnings"])
    truth = read(character.parent / "labels-truth.json")["labels"]
    given = read(workspace / "labels-input.json")["labels"]
    # A group marks vertices, so a body face whose corners all touch clothing is
    # taken for clothing: the labels are close to the truth, not equal to it.
    assert 0 < sum(1 for a, b in zip(given, truth, strict=True) if a != b) <= 8
    assert label_iou(read(workspace / "labels-refined.json")["labels"], truth)["clothing"] > 0.97

    # Without a default, faces no group claims are unknown, and that is too much to accept.
    code, _ = run(character, tmp_path, "--vertex-group", "seg_clothing=clothing")
    report = read(workspace / "segmentation-report.json")
    assert code == 1 and report["status"] == "needs_review" and report["review_required"]
    assert "too_much_inferred_without_evidence" in report["review_reasons"]


def test_solver_none_measures_without_changing(character: Path, tmp_path: Path) -> None:
    ragged = character.parent / "labels-ragged.json"
    code, workspace = run(character, tmp_path, "--labels", str(ragged), "--solver", "none")
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    assert report["refinement"]["solver"] == "none"
    assert report["boundary"]["before"] == report["boundary"]["after"]
    assert read(workspace / "labels-refined.json")["labels"] == read(ragged)["labels"]


def test_labels_that_do_not_fit_fail_and_leave_no_labels(character: Path, tmp_path: Path) -> None:
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps({"labels": ["body"] * 5}), encoding="utf-8")
    code, workspace = run(character, tmp_path / "out", "--labels", str(wrong))
    assert code == 2
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["status"] == "failed" and report["review_required"]
    assert report["stages"]["label_input"] == "failed"
    assert report["stages"]["refinement"] == "not_run"
    assert report["files"] == {} and report["boundary"] is None
    assert not (workspace / "labels-refined.json").exists()

    other = tmp_path / "other.json"
    other.write_text(json.dumps({"object": "Nobody", "labels": []}), encoding="utf-8")
    assert run(character, tmp_path / "out", "--labels", str(other))[0] == 2
    assert run(character, tmp_path / "out", "--vertex-group", "nothing=clothing")[0] == 2


def test_an_earlier_result_does_not_outlive_a_new_run(character: Path, tmp_path: Path) -> None:
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-truth.json"))
    assert code == 0 and (workspace / "labels-refined.json").is_file()
    assert run(character, tmp_path)[0] == 0
    assert sorted(path.name for path in workspace.iterdir()) == ["segmentation-report.json"]


# --- views and masks -----------------------------------------------------------

def blender_script(blender: str, script: Path, *arguments: str) -> None:
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(script),
         "--", *arguments], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.fixture(scope="module")
def rendered(character: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The workspace after `--render-views`, kept apart so that later runs do not clear it."""
    root = tmp_path_factory.mktemp("segmentation_views")
    code, workspace = run(character, root, "--render-views", "--view-size", str(SIZE))
    assert code == 0
    return workspace


def paint(blender: str, rendered: Path, character: Path, output: Path, *more: str) -> Path:
    blender_script(blender, MAKE_MASKS, str(rendered / "views"),
                   str(character.parent / "labels-truth.json"), str(output), *more)
    return output


def segment_with(character: Path, root: Path, masks: Path, *more: str) -> tuple[int, dict, Path]:
    code, workspace = run(character, root, "--masks", str(masks), "--view-size", str(SIZE), *more)
    return code, read(workspace / "segmentation-report.json"), workspace


def test_views_are_drawn_and_every_pixel_is_mapped_to_a_face(
        character: Path, rendered: Path, tmp_path: Path) -> None:
    report = read(rendered / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["status"] == "rendered" and not report["review_required"]
    assert report["method"] == "topology_only" and report["target_object"] == "Character"
    assert report["stages"]["multi_view_rendering"] == "completed"
    assert report["stages"]["vision"] == "not_requested"
    assert report["source"]["unchanged"]
    views = report["views"]
    assert (views["size"], views["camera"], views["engine"]) == (SIZE, "orthographic", "CYCLES")
    names = [view["name"] for view in views["views"]]
    assert names == ["front", "back", "left", "right", "front_left", "front_right",
                     "back_left", "back_right"]
    for view in views["views"]:
        # The render a mask is drawn on and the face map show the same silhouette.
        assert view["silhouette_mismatch"] < 0.005, view["name"]
        assert view["visible_face_count"] > 400 and view["other_object_pixel_count"] == 0
        assert view["target_pixel_count"] > 0.15 * SIZE * SIZE
        for name in view["files"].values():
            assert report["files"][f"views/{name}"] == digest(rendered / "views" / name)
    assert len(report["files"]) == 3 * 8
    # Drawing again gives the same face maps, so masks drawn once stay valid.
    code, again = run(character, tmp_path, "--render-views", "--view-size", str(SIZE))
    assert code == 0
    for name in names:
        assert digest(again / "views" / f"{name}_faces.npy.gz") == \
            digest(rendered / "views" / f"{name}_faces.npy.gz")


def test_perfect_masks_give_back_the_true_face_labels(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    before = digest(character)
    masks = paint(blender, rendered, character, tmp_path / "masks")
    code, report, workspace = segment_with(character, tmp_path / "out", masks)
    assert code == 0 and digest(character) == before
    assert schema_errors(report) == []
    assert report["status"] == "completed" and report["method"] == "multi_view_masks"
    assert report["model"] is None and report["confidence"] is None
    assert report["label_source"]["kind"] == "views"
    for stage in ("multi_view_rendering", "vision", "evidence_fusion", "refinement"):
        assert report["stages"][stage] == "completed"
    vision = report["vision"]
    assert vision["adapter"] == "mask_files" and len(vision["masks"]) >= 8
    for mask in vision["masks"]:
        assert mask["sha256"] == digest(masks / mask["file"])
        assert mask["pixels_off_target"] == 0 and mask["confidence"] == 1.0
    evidence = report["evidence"]
    assert evidence["view_count"] == 8 and evidence["views_without_masks"] == []
    assert evidence["unobserved_face_count"] == 0 and evidence["conflicting_face_count"] == 0
    truth = read(character.parent / "labels-truth.json")["labels"]
    given = read(workspace / "labels-input.json")
    assert given["labels"] == truth
    assert len(given["probabilities"]) == len(truth)
    assert read(workspace / "labels-refined.json")["labels"] == truth

    # The fused labels are a label file: given back, they need no views.
    code, _ = run(character, tmp_path / "out", "--labels", str(workspace / "labels-input.json"))
    again = read(workspace / "segmentation-report.json")
    assert code == 0 and again["label_source"]["has_probabilities"]
    assert again["views"] is None and not (workspace / "views").exists()


def test_careless_masks_are_refined_and_sent_to_review(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks", "--noise", "4")
    code, report, workspace = segment_with(character, tmp_path / "out", masks)
    assert schema_errors(report) == []
    truth = read(character.parent / "labels-truth.json")["labels"]
    areas = read(workspace / "face-features.json")["area"]
    given = read(workspace / "labels-input.json")["labels"]
    refined = read(workspace / "labels-refined.json")["labels"]
    before, after = label_iou(given, truth, areas), label_iou(refined, truth, areas)
    assert given != truth
    assert after["clothing"] >= 0.9 and after["clothing"] > before["clothing"]
    assert report["boundary"]["after"]["irregularity"] < report["boundary"]["before"]["irregularity"]
    assert all(refined[face] == "clothing" for face in strap_faces(tube()))
    assert report["evidence"]["conflicting_face_count"] > 0
    # Views that contradict each other are not accepted on the solver's word.
    assert code == 1 and report["status"] == "needs_review"
    assert "views_disagree" in report["review_reasons"]


def test_a_view_that_contradicts_the_others_is_reported(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks", "--lie", "back")
    code, report, _ = segment_with(character, tmp_path / "out", masks)
    assert code == 1 and "views_disagree" in report["review_reasons"]
    assert report["evidence"]["conflicting_area_ratio"] > 0.3


def test_views_without_masks_do_not_vote(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks", "--only", "front")
    code, report, workspace = segment_with(character, tmp_path / "out", masks)
    evidence = report["evidence"]
    assert evidence["view_count"] == 1 and len(evidence["views_without_masks"]) == 7
    # Half the tube faces away from the one view with masks. It is not called
    # body for that; it is unknown, and that much unknown is not accepted.
    assert evidence["unobserved_area_ratio"] > 0.3
    given = read(workspace / "labels-input.json")
    assert given["labels"].count("unknown") == evidence["unobserved_face_count"]
    assert given["probabilities"].count(None) >= evidence["unobserved_face_count"]
    assert code == 1 and "too_much_inferred_without_evidence" in report["review_reasons"]

    silent = paint(blender, rendered, character, tmp_path / "all", )
    code, report, _ = segment_with(character, tmp_path / "out", silent,
                                   "--unmasked-label", "unknown")
    # With the rest left unsaid, only what the masks cover is labelled.
    assert report["label_counts"]["before"]["body"]["face_count"] == 0
    assert report["evidence"]["undecided_face_count"] > 300
    assert code == 1


def test_masks_that_do_not_fit_the_views_are_refused(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    small = paint(blender, rendered, character, tmp_path / "small", "--size", "64")
    code, workspace = run(character, tmp_path / "out", "--masks", str(small),
                          "--view-size", str(SIZE))
    assert code == 2 and not workspace.exists()
    top = paint(blender, rendered, character, tmp_path / "top", "--only", "front")
    (top / "front_clothing.png").rename(top / "top_clothing.png")
    assert run(character, tmp_path / "out", "--masks", str(top), "--view-size", str(SIZE))[0] == 2
    assert run(character, tmp_path / "out", "--masks", str(tmp_path / "none"))[0] == 2
    inside = paint(blender, rendered, character, rendered / "views" / "mine", "--only", "front")
    assert run(character, rendered.parents[1], "--masks", str(inside),
               "--view-size", str(SIZE))[0] == 2
    assert (rendered / "views" / "front_faces.npy.gz").is_file()   # refused before clearing


def test_another_object_in_front_hides_faces_from_that_view(
        blender: str, rendered: Path, tmp_path: Path) -> None:
    shielded = tmp_path / "shielded.blend"
    blender_script(blender, MAKE_FIXTURE, str(shielded), "--shield")
    # Two mesh objects now: the one to label must be named.
    assert run(shielded, tmp_path / "out", "--render-views", "--view-size", str(SIZE))[0] == 2
    code, workspace = run(shielded, tmp_path / "out", "--render-views", "--object", "Character",
                          "--view-size", str(SIZE))
    assert code == 0
    open_views = {view["name"]: view
                  for view in read(rendered / "segmentation-report.json")["views"]["views"]}
    views = {view["name"]: view
             for view in read(workspace / "segmentation-report.json")["views"]["views"]}
    assert views["front"]["other_object_pixel_count"] > 0
    assert views["front"]["silhouette_mismatch"] < 0.005
    assert views["front"]["visible_face_count"] < 0.7 * open_views["front"]["visible_face_count"]
    # From behind the shield hides nothing of the character.
    assert views["back"]["visible_face_count"] >= 0.95 * open_views["back"]["visible_face_count"]
    # A mask over the whole front picture reaches only the faces the front shows.
    masks = paint(blender, workspace, shielded, tmp_path / "masks", "--only", "front")
    code, report, _ = segment_with(shielded, tmp_path / "out", masks, "--object", "Character")
    assert schema_errors(report) == []
    assert report["evidence"]["observed_face_count"] <= views["front"]["visible_face_count"]
    assert report["evidence"]["unobserved_area_ratio"] > 0.5


# --- cutting along the boundary --------------------------------------------------

CHECKS = {"names", "counts", "positions", "weights", "shape_keys", "uvs", "materials", "labels"}


def test_a_mesh_with_shape_keys_is_not_cut_unless_asked(character: Path, tmp_path: Path) -> None:
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-ragged.json"),
                          "--boundary-refine", "cut")
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 1 and report["status"] == "needs_review"
    assert report["review_reasons"] == ["boundary_cut_not_applied"]
    found = report["reconstruction"]
    assert (found["status"], found["reasons"]) == ("skipped", ["shape_keys_present"])
    assert found["output"] is None and found["checks"] is None
    assert report["stages"]["boundary_reconstruction"] == "not_run"
    assert not (workspace / "segmented.blend").exists()
    assert (workspace / "labels-refined.json").is_file()     # the labels stand all the same


def test_the_cut_is_applied_to_a_copy_that_keeps_what_the_source_had(
        character: Path, tmp_path: Path) -> None:
    before = digest(character)
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-ragged.json"),
                          "--boundary-refine", "cut", "--cut-shape-keys")
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 0 and report["status"] == "completed" and digest(character) == before
    assert report["stages"]["boundary_reconstruction"] == "completed"
    found = report["reconstruction"]
    assert found["status"] == "applied" and found["reasons"] == []
    assert found["output"] == "segmented.blend"
    assert set(found["checks"]) == CHECKS            # no custom normals in this mesh
    assert all(check == {"result": "passed", "findings": []}
               for check in found["checks"].values())
    assert found["not_checked"]
    assert found["boundary"]["before"] == report["boundary"]["after"]
    assert found["boundary"]["irregularity_change"] <= -0.25
    assert found["polygon_count"] == 920 + found["faces_cut"]
    assert found["vertex_count"] == len(tube()["positions"]) + found["vertices_added"]
    for name in ("segmented.blend", "labels-segmented.json"):
        assert report["files"][name] == digest(workspace / name)
    cut_labels = read(workspace / "labels-segmented.json")
    assert cut_labels["face_count"] == found["polygon_count"] == len(cut_labels["source_faces"])
    truth = read(character.parent / "labels-truth.json")["labels"]
    assert all(cut_labels["labels"][face] == "clothing"
               for face, source in enumerate(cut_labels["source_faces"])
               if source in set(strap_faces(tube())))
    assert max(cut_labels["source_faces"]) == len(truth) - 1

    # The derived file is a mesh like any other: read again, with the labels written
    # for it, it has the boundary that was planned and everything the source carried.
    derived = tmp_path / "derived"
    derived.mkdir()
    copy = derived / "segmented.blend"
    copy.write_bytes((workspace / "segmented.blend").read_bytes())
    (derived / "labels.json").write_bytes((workspace / "labels-segmented.json").read_bytes())
    code, again = run(copy, tmp_path / "again", "--labels", str(derived / "labels.json"),
                      "--solver", "none")
    reread = read(again / "segmentation-report.json")
    assert code == 0
    assert reread["boundary"]["after"] == found["boundary"]["after"]
    mesh = reread["objects"][0]
    assert mesh["polygon_count"] == found["polygon_count"]
    source_mesh = report["objects"][0]
    for name in ("uv_layers", "color_attributes", "vertex_groups", "shape_keys"):
        assert mesh["attributes"][name] == source_mesh["attributes"][name]
    assert mesh["attributes"]["other_attributes"] == [
        "mc_plan_vertex", "mc_segment_label", "mc_source_face", "wear"]
    assert mesh["armature"] == "Rig" and mesh["materials"] == source_mesh["materials"]
    for kind in ("raw", "welded"):
        for count in ("boundary_edge_count", "non_manifold_edge_count",
                      "connected_component_count"):
            assert mesh["analysis"][kind][count] == source_mesh["analysis"][kind][count]


def test_clean_labels_need_no_cut(character: Path, tmp_path: Path) -> None:
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-truth.json"),
                          "--boundary-refine", "cut")
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    assert report["reconstruction"]["status"] == "unchanged"
    assert report["stages"]["boundary_reconstruction"] == "completed"
    assert not (workspace / "segmented.blend").exists()


def test_custom_normals_are_put_back_and_a_failed_check_rolls_the_cut_back(
        blender: str, tmp_path: Path) -> None:
    source = tmp_path / "normals.blend"
    blender_script(blender, MAKE_FIXTURE, str(source), "--no-shape-keys", "--custom-normals")
    code, workspace = run(source, tmp_path / "out", "--labels",
                          str(tmp_path / "labels-ragged.json"), "--boundary-refine", "cut")
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    assert report["objects"][0]["attributes"]["custom_split_normals"]
    found = report["reconstruction"]
    assert found["status"] == "applied"
    assert set(found["checks"]) == CHECKS | {"custom_normals"}
    assert found["checks"]["custom_normals"] == {"result": "passed", "findings": []}

    # The same cut with a tolerance no stored normal can meet: the check fails,
    # the derived file is deleted, and the result says so.
    mesh = tube()
    graph, _ = analyze_mesh(mesh, 1e-5)
    plan = plan_cut(mesh["positions"], mesh["polygons"],
                    read(workspace / "labels-refined.json")["labels"], 1e-5)
    job = tmp_path / "job.json"
    output = tmp_path / "strict.blend"
    job.write_text(json.dumps({
        "object": "Character", "output": str(output), "normal_tolerance_degrees": -1.0,
        "plan": {**{key: plan[key] for key in ("edge_splits", "face_splits", "polygons",
                                               "labels", "source_faces")},
                 "source_face_count": graph.face_count}}), encoding="utf-8")
    blender_script(blender, ROOT / "scripts" / "blender_segment.py", "--action", "cut",
                   "--input", str(source), "--output", str(tmp_path / "result.json"),
                   "--job", str(job))
    result = read(tmp_path / "result.json")
    assert result["status"] == "rolled_back" and result["failed_checks"] == ["custom_normals"]
    assert "face corners turned" in result["checks"]["custom_normals"]["findings"][0]
    assert not output.exists()
