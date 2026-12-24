"""End-to-end tests of `modularcharacter segment` on a generated Blender asset.

These check the topology-only path, the path from masks over view renders, the
cut along the boundary and the separation into parts of issue #13. No model runs and no real character is involved: the masks are
painted from the known labels by tests/blender/make_view_masks.py.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender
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
CHECK_PART = ROOT / "tests" / "blender" / "check_part.py"
SIZE = 256
# The ragged labels score about 0.88, a result to approve only after a second
# look. Tests of what comes after that look say so by lowering the threshold.
VERIFIED = ("--confidence-threshold", "0.75")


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
    assert sorted(path.name for path in workspace.iterdir()) == [
        "logs", "segmentation-report.json"]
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
        "separation": "not_requested"}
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
                          str(character.parent / "labels-ragged.json"), *VERIFIED)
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

    names = ["face-features.json", "labels-input.json", "labels-refined.json", "logs/read.log"]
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
    assert schema_errors(report) == []
    # Nothing was smoothed, and a boundary that ragged is not passed on its own.
    assert code == 1 and report["review_reasons"] == ["low_confidence"]
    assert report["confidence_details"]["weakest_factor"] == "boundary_shape"
    assert report["confidence_details"]["band"] == "no_auto_approval"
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
    assert list(report["files"]) == ["logs/read.log"] and report["boundary"] is None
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
    assert sorted(path.name for path in workspace.iterdir()) == [
        "logs", "segmentation-report.json"]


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


def test_triangles_drawn_together_come_out_as_one_by_one(blender: str, tmp_path: Path) -> None:
    result = tmp_path / "result.json"
    made = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                       str(REPO_ROOT / "tests" / "blender" / "check_rasterize.py"), "--",
                       str(result))
    assert result.is_file(), made.stdout + made.stderr
    found = json.loads(result.read_text(encoding="utf-8"))
    assert len(found) == 6
    assert all(one["ids"] and one["depth"] and one["drawn"] > 100 for one in found), found


def test_the_face_map_is_drawn_where_the_render_draws_the_mesh(
        blender: str, tmp_path: Path) -> None:
    """A shape key that is on moves the vertices; the face map follows them."""
    wider = tmp_path / "wider.blend"
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(MAKE_FIXTURE),
         "--", str(wider), "--wider"], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    code, workspace = run(wider, tmp_path / "out", "--render-views", "--view-size", str(SIZE))
    assert code == 0
    for view in read(workspace / "segmentation-report.json")["views"]["views"]:
        assert view["silhouette_mismatch"] < 0.005, view["name"]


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
    assert len(report["files"]) == 3 * 8 + 2     # and the logs of reading and drawing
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
    assert report["model"] is None and report["confidence"] == 1.0
    assert report["confidence_details"]["factors"]["view_agreement"] == 1.0
    assert report["confidence_details"]["factors"]["view_coverage"] == 1.0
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
                          "--boundary-refine", "cut", *VERIFIED)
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
                          "--boundary-refine", "cut", "--cut-shape-keys", *VERIFIED)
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
                          str(tmp_path / "labels-ragged.json"), "--boundary-refine", "cut",
                          *VERIFIED)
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


# --- separation into parts -------------------------------------------------------

PART_CHECKS = {"names", "transform", "armature", "faces", "positions", "weights", "shape_keys",
               "face_corners", "uvs", "colors", "materials", "labels"}


def part_errors(record: dict) -> list[str]:
    schema = read(ROOT / "schemas" / "part.schema.json")
    return [error.message for error in Draft202012Validator(schema).iter_errors(record)]


def test_the_mesh_is_separated_into_parts_that_keep_what_the_source_had(
        blender: str, character: Path, tmp_path: Path) -> None:
    before = digest(character)
    labels = character.parent / "labels-ragged.json"
    code, workspace = run(character, tmp_path, "--labels", str(labels), "--separate",
                          *VERIFIED)
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 0 and report["status"] == "completed" and digest(character) == before
    assert report["stages"]["separation"] == "completed"
    found = report["separation"]
    assert (found["status"], found["reasons"], found["base"]) == ("separated", [], "source")
    assert found["base_face_count"] == found["part_polygon_count"] == 920
    assert found["not_checked"]
    refined = read(workspace / "labels-refined.json")["labels"]
    assert [part["label"] for part in found["parts"]] == ["body", "clothing", "accessory"]
    source_mesh = report["objects"][0]
    opened = {}
    for part in found["parts"]:
        label = part["label"]
        assert part["polygon_count"] == refined.count(label)
        assert part["object_name"] == f"Character.{label}"
        assert set(part["checks"]) == PART_CHECKS       # no custom normals in this mesh
        assert all(check == {"result": "passed", "findings": []}
                   for check in part["checks"].values())
        for name in (part["file"], part["record"]):
            assert report["files"][name] == digest(workspace / name)
        opened[label] = part["cut_boundary_edge_count"]

        record = read(workspace / part["record"])
        assert part_errors(record) == []
        assert record["schema_version"] == "1.3" and record["category"] == label
        assert record["part_id"] == part["part_id"]
        assert record["file"] == {"path": f"segmentation/{part['file']}", "format": "blend",
                                  "sha256": digest(workspace / part["file"])}
        assert record["source_file_sha256"] == before
        assert record["extraction"] == {"method": "segmentation", "object_name": "Character",
                                        "material_name": None, "label": label}
        assert record["geometry"]["polygon_count"] == part["polygon_count"]
        assert record["geometry"]["cut_boundary_edge_count"] == part["cut_boundary_edge_count"]
        assert (record["geometry"]["boundary_edge_count"]
                == part["cut_boundary_edge_count"] + part["source_boundary_edge_count"])
        kept = record["segmentation"]
        assert (kept["label"], kept["method"], kept["label_source"]) == (
            label, "topology_only", "file")
        assert (kept["base"], kept["boundary_refinement"]) == ("source", "none")
        assert not kept["review_required"]
        assert kept["confidence"] == report["confidence"] >= 0.75
        assert report["confidence_details"]["factors"]["attribute_preservation"] == 1.0
        assert kept["preservation"]["result"] == "passed"
        assert record["rig"]["status"] == "skinned" and record["rig"]["armature_id"] == "Rig"
        assert record["rig"]["weight_status"] == "valid"
        assert record["rig"]["skeleton_fingerprint"].startswith("sha256:")
        # Told apart is not cleared for assembly: that is the gate's to say.
        assert record["compatibility"]["class"] == "unknown"
        assert record["attributes"]["shape_keys"] == ["Basis", "Wider"]
        assert record["attributes"]["uv_layers"] == ["UVMap", "Lightmap"]
        assert record["attributes"]["material_refs"] == ["Skin_And_Cloth", "Metal"]

        # The part file is an asset like any other: the tool reads it again ...
        code, again = run(workspace / part["file"], tmp_path / f"again-{label}")
        assert code == 0
        mesh = read(again / "segmentation-report.json")["objects"][0]
        assert mesh["name"] == part["object_name"]
        assert mesh["polygon_count"] == part["polygon_count"]
        assert mesh["vertex_count"] == part["vertex_count"]
        for name in ("uv_layers", "color_attributes", "vertex_groups", "shape_keys"):
            assert mesh["attributes"][name] == source_mesh["attributes"][name]
        assert mesh["armature"] == "Rig" and mesh["materials"] == source_mesh["materials"]
        assert mesh["analysis"]["welded"]["boundary_edge_count"] == (
            part["cut_boundary_edge_count"] + part["source_boundary_edge_count"])
        # ... and a comparison that knows nothing of the tool's bookkeeping agrees.
        result = tmp_path / f"check-{label}.json"
        blender_script(blender, CHECK_PART, str(character), str(workspace / part["file"]),
                       "Character", label, str(workspace / "labels-refined.json"), str(result))
        assert read(result) == {"face_count": part["polygon_count"],
                                "object": part["object_name"], "differences": []}
    # Nothing was closed: body and clothing are open along the same edges.
    assert opened["body"] == opened["clothing"] > 0 and opened["accessory"] == 0

    # A later run that does not separate leaves no parts behind.
    code, workspace = run(character, tmp_path, "--labels", str(labels), *VERIFIED)
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and report["separation"] is None
    assert report["stages"]["separation"] == "not_requested"
    assert not (workspace / "parts").exists()
    assert not any(name.startswith("parts/") for name in report["files"])


def test_parts_are_cut_from_the_copy_whose_boundary_was_cut(
        character: Path, tmp_path: Path) -> None:
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-ragged.json"),
                          "--boundary-refine", "cut", "--cut-shape-keys", "--separate",
                          *VERIFIED)
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    cut, found = report["reconstruction"], report["separation"]
    assert cut["status"] == "applied" and found["status"] == "separated"
    assert found["base"] == "segmented.blend"
    assert found["base_face_count"] == found["part_polygon_count"] == cut["polygon_count"]
    assert sum(part["vertex_count"] for part in found["parts"]) > cut["vertex_count"]
    cut_labels = read(workspace / "labels-segmented.json")["labels"]
    for part in found["parts"]:
        assert part["polygon_count"] == cut_labels.count(part["label"])
        assert all(check["result"] == "passed" for check in part["checks"].values())
        record = read(workspace / part["record"])
        assert part_errors(record) == []
        assert record["segmentation"]["base"] == "segmented.blend"
        assert record["segmentation"]["boundary_refinement"] == "cut"


def test_faces_without_a_label_become_a_part_a_person_must_look_at(
        character: Path, tmp_path: Path) -> None:
    labels = read(character.parent / "labels-truth.json")
    labels["labels"][400:420] = ["unknown"] * 20
    given = tmp_path / "labels.json"
    given.write_text(json.dumps(labels), encoding="utf-8")
    code, workspace = run(character, tmp_path / "out", "--labels", str(given),
                          "--solver", "none", "--separate")
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    found = report["separation"]
    assert found["status"] == "separated" and found["part_polygon_count"] == 920
    unknown = next(part for part in found["parts"] if part["label"] == "unknown")
    assert unknown["polygon_count"] == 20
    record = read(workspace / unknown["record"])
    assert part_errors(record) == [] and record["category"] == "unknown"
    assert record["segmentation"]["review_required"]
    assert "unknown_label" in record["segmentation"]["review_reasons"]
    # Whatever sent the run to review is on every part of it.
    assert code == 1 and report["status"] == "needs_review"
    # Too few to trip the area limit, enough to lower the score.
    assert report["review_reasons"] == ["unknown_part", "low_confidence"]
    assert report["confidence_details"]["weakest_factor"] == "known_area"
    for part in found["parts"]:
        kept = read(workspace / part["record"])["segmentation"]
        assert kept["review_required"]
        assert set(report["review_reasons"]) <= set(kept["review_reasons"])


def test_parts_that_lost_something_are_not_kept(blender: str, tmp_path: Path) -> None:
    source = tmp_path / "normals.blend"
    blender_script(blender, MAKE_FIXTURE, str(source), "--no-shape-keys", "--custom-normals")
    code, workspace = run(source, tmp_path / "out", "--labels",
                          str(tmp_path / "labels-truth.json"), "--separate")
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    for part in report["separation"]["parts"]:
        assert set(part["checks"]) == PART_CHECKS | {"custom_normals"}
        assert part["checks"]["custom_normals"] == {"result": "passed", "findings": []}

    # The same separation with a tolerance no stored normal can meet: the check
    # fails and no part file is left, not even of the parts beside it.
    job, parts = tmp_path / "job.json", tmp_path / "strict"
    labels = read(tmp_path / "labels-truth.json")["labels"]
    job.write_text(json.dumps({
        "object": "Character", "labels": labels, "output_dir": str(parts),
        "part_ids": {label: f"part-{label}" for label in ("body", "clothing", "accessory")},
        "weld_tolerance": 1e-5, "normal_tolerance_degrees": -1.0}), encoding="utf-8")
    blender_script(blender, ROOT / "scripts" / "blender_segment.py", "--action", "separate",
                   "--input", str(source), "--output", str(tmp_path / "result.json"),
                   "--job", str(job))
    result = read(tmp_path / "result.json")
    assert result["status"] == "rolled_back"
    assert result["failed_checks"] == ["body:custom_normals", "clothing:custom_normals",
                                       "accessory:custom_normals"]
    assert list(parts.iterdir()) == []


def test_a_job_workspace_around_it_records_the_segmentation(
        blender: str, character: Path, tmp_path: Path) -> None:
    assert main(["inspect", str(character), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    job = tmp_path / ("asset-" + digest(character)[:16])
    before = read(job / "manifest.json")
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-truth.json"), "--separate")
    assert code == 0 and workspace.parent == job
    manifest = read(job / "manifest.json")
    schema = read(ROOT / "schemas" / "manifest.schema.json")
    assert list(Draft202012Validator(schema).iter_errors(manifest)) == []
    assert manifest["schema_version"] == "1.3"
    report = read(workspace / "segmentation-report.json")
    stage = manifest["stages"]["segmentation"]
    assert (stage["status"], stage["result"], stage["review_required"]) == (
        "completed", "completed", False)
    assert stage["report"] == "segmentation/segmentation-report.json"
    assert stage["part_count"] == 3 and stage["target_object"] == "Character"
    assert set(stage["files"]) == {"segmentation/segmentation-report.json"} | {
        f"segmentation/{name}" for name in report["files"]}
    for name in stage["files"]:
        assert manifest["files"][name] == digest(job / name)
    # What the job had recorded stays as it was.
    for name, stages in before["stages"].items():
        assert manifest["stages"][name] == stages
    for name, found in before["files"].items():
        assert manifest["files"][name] == found


# --- confidence -------------------------------------------------------------------

def test_labels_that_needed_much_smoothing_are_not_passed_without_a_look(
        character: Path, tmp_path: Path) -> None:
    labels = character.parent / "labels-ragged.json"
    code, workspace = run(character, tmp_path, "--labels", str(labels), "--separate")
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 1 and report["status"] == "needs_review"
    assert report["review_reasons"] == ["low_confidence"]
    scored = report["confidence_details"]
    assert report["confidence"] == scored["score"] and 0.75 <= scored["score"] < 0.90
    assert scored["band"] == "approval_after_verification" and not scored["meets_threshold"]
    assert scored["weakest_factor"] == "refinement_stability"
    # No views were used, so the factors about views say nothing.
    assert scored["factors"]["view_agreement"] is None
    assert scored["factors"]["view_coverage"] is None
    assert scored["factors"]["attribute_preservation"] == 1.0
    # The parts were written and checked, and each says a person must look.
    assert report["separation"]["status"] == "separated"
    for part in report["separation"]["parts"]:
        kept = read(workspace / part["record"])["segmentation"]
        assert kept["review_required"] and kept["review_reasons"] == ["low_confidence"]
        assert kept["confidence"] == scored["score"]

    # The same labels as they are true score in full, and a threshold out of range is refused.
    code, workspace = run(character, tmp_path, "--labels",
                          str(character.parent / "labels-truth.json"))
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and report["confidence"] == 1.0
    assert report["confidence_details"]["band"] == "auto_approval_candidate"
    assert run(character, tmp_path, "--labels", str(labels),
               "--confidence-threshold", "1.5")[0] == 2


def test_masks_someone_drew_are_left_where_they_are(
        blender: str, character: Path, rendered: Path, tmp_path: Path, capsys) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks")
    before = {path.name: digest(path) for path in masks.iterdir()}
    code, report, workspace = segment_with(character, tmp_path / "out", masks)
    assert report["status"] == "completed"
    assert {path.name: digest(path) for path in masks.iterdir()} == before
    assert not (workspace / "masks").exists()
    # The workspace's own masks folder is where a model's masks go and is cleared on
    # every run, so masks kept there are refused, not deleted.
    inside = paint(blender, rendered, character, workspace / "masks")
    code, _ = run(character, tmp_path / "out", "--masks", str(inside), "--view-size", str(SIZE))
    assert code == 2 and "cleared on every run" in capsys.readouterr().err
    assert len(list(inside.glob("*.png"))) == len(before)



# --- SAM 2 ------------------------------------------------------------------------

def sam2_stand_in(blender: str, character: Path):
    """In place of the model: masks painted from the true labels, reported as the
    script that runs SAM 2 reports them. The model itself runs in
    tests/test_sam2_local.py, on a machine that has it."""
    def run_sam2(python, script, job, job_path, result_path, timeout_seconds=3600, **more):
        blender_script(blender, MAKE_MASKS, job["view_dir"],
                       str(character.parent / "labels-truth.json"), job["output_dir"])
        made = sorted(Path(job["output_dir"]).glob("*.png"))
        return {"adapter": "sam2", "config": job["config"], "device": "cpu",
                "device_name": None, "seconds": 0.5, "views_without_prompts": [],
                "checkpoint": {"file_name": Path(job["checkpoint"]).name, "sha256": "1" * 64,
                               "size_bytes": 3},
                "versions": {"python": "3.x", "torch": "0.0", "sam2": None, "numpy": "0.0"},
                "masks": [{"file": path.name, "points": [[1, 2, 1]], "box": None,
                           "seed_pixel_count": 40} for path in made],
                **({} if not job.get("grounding") else {"grounding": {
                    "adapter": "grounding_dino", "transformers": "0.0",
                    "model": Path(job["grounding"]["model_dir"]).name,
                    "files": [{"file_name": "config.json", "sha256": "2" * 64, "size_bytes": 2}],
                    "text": "sleeve. skin.", "threshold": job["grounding"]["threshold"],
                    "max_figure_fraction": job["grounding"]["max_figure_fraction"],
                    "detections": [
                        {"view": "front", "phrase": "sleeve", "label": "clothing",
                         "score": 0.51, "box": [1.0, 2.0, 30.5, 40.0], "dropped": None},
                        {"view": "front", "phrase": "sleeve skin", "label": None,
                         "score": 0.4, "box": [0.0, 0.0, 64.0, 64.0],
                         "dropped": "not_a_phrase_asked_for"}]}})}
    return run_sam2


def sam2_arguments(character: Path, tmp_path: Path) -> list[str]:
    checkpoint = tmp_path / "sam2.1_hiera_tiny.pt"
    checkpoint.write_bytes(b"not")
    python = tmp_path / "python"
    python.write_bytes(b"")
    return ["--sam2-seeds", str(character.parent / "labels-seeds.json"),
            "--sam2-python", str(python), "--sam2-checkpoint", str(checkpoint),
            "--view-size", str(SIZE)]


def test_masks_a_model_draws_are_counted_on_the_views_already_drawn(
        blender: str, character: Path, tmp_path: Path, monkeypatch) -> None:
    from modularcharacter import segment_cli
    asked = {}

    def run_sam2(python, script, job, *rest, **more):
        asked.update(job)
        return sam2_stand_in(blender, character)(python, script, job, *rest, **more)

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    code, workspace = run(character, tmp_path / "out", *sam2_arguments(character, tmp_path))
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 0 and report["status"] == "completed"
    assert report["method"] == "multi_view_masks" and report["model"] == "sam2.1_hiera_tiny"
    for stage in ("multi_view_rendering", "vision", "evidence_fusion", "refinement"):
        assert report["stages"][stage] == "completed"
    # The model was given the faces someone labelled, by label, and the views as drawn.
    seeds = read(character.parent / "labels-seeds.json")["labels"]
    assert asked["seeds"] == {label: [face for face, found in enumerate(seeds) if found == label]
                              for label in ("body", "clothing", "accessory")}
    assert asked["prompts"] is None and asked["size"] == SIZE and len(asked["views"]) == 8
    assert asked["config"] == "configs/sam2.1/sam2.1_hiera_t.yaml"
    vision = report["vision"]
    assert vision["adapter"] == "sam2" and vision["directory"] == "masks"
    model = vision["model"]
    assert model["name"] == "sam2.1_hiera_tiny" and model["checkpoint"]["sha256"] == "1" * 64
    assert model["prompt_source"] == {
        "kind": "seeds", "file_name": "labels-seeds.json",
        "sha256": digest(character.parent / "labels-seeds.json")}
    assert len(model["prompts"]) == len(vision["masks"]) >= 8
    for mask in vision["masks"]:
        assert report["files"][f"masks/{mask['file']}"] == mask["sha256"]
        assert mask["pixel_count"] > 0
    # Counted from the stored face maps, the masks give the labels they were painted from.
    truth = read(character.parent / "labels-truth.json")["labels"]
    assert read(workspace / "labels-input.json")["labels"] == truth
    assert report["evidence"]["unobserved_face_count"] == 0


def test_a_model_that_fails_leaves_no_labels(
        blender: str, character: Path, tmp_path: Path, monkeypatch) -> None:
    from modularcharacter import segment_cli

    def run_sam2(*arguments, **more):
        raise segment_cli.sam2.Sam2Error("SAM 2 failed (exit 1): CUDA out of memory")

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    code, workspace = run(character, tmp_path / "out", *sam2_arguments(character, tmp_path))
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 1 and report["status"] == "failed" and report["review_required"]
    assert report["stages"]["vision"] == "failed"
    assert report["stages"]["evidence_fusion"] == "not_run"
    assert report["vision"] is None and report["label_counts"] is None
    assert not (workspace / "masks").exists()
    assert not (workspace / "labels-refined.json").exists()

    # A model that answers and draws nothing is the same: no masks is not "no clothing".
    monkeypatch.setattr(segment_cli.sam2, "run_sam2", lambda *a, **k: {
        "config": "c", "device": "cpu", "device_name": None, "seconds": 0.0, "masks": [],
        "checkpoint": {}, "versions": {}, "views_without_prompts": []})
    code, workspace = run(character, tmp_path / "out", *sam2_arguments(character, tmp_path))
    report = read(workspace / "segmentation-report.json")
    assert code == 1 and report["status"] == "failed"
    assert report["stages"]["vision"] == "failed"


def test_words_are_handed_to_the_detector_and_what_it_found_is_reported(
        blender: str, character: Path, tmp_path: Path, monkeypatch) -> None:
    from modularcharacter import segment_cli
    asked = {}

    def run_sam2(python, script, job, *rest, **more):
        asked.update(job)
        return sam2_stand_in(blender, character)(python, script, job, *rest, **more)

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    words, detector = tmp_path / "words.json", tmp_path / "detector"
    words.write_text(json.dumps({"clothing": ["sleeve"], "body": ["skin"]}), encoding="utf-8")
    detector.mkdir()
    (detector / "config.json").write_text("{}", encoding="utf-8")
    arguments = sam2_arguments(character, tmp_path)
    code, workspace = run(character, tmp_path / "out", "--sam2-text", str(words),
                          "--grounding-model", str(detector), "--grounding-threshold", "0.4",
                          *arguments[2:])
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 0 and report["status"] == "completed"
    assert asked["seeds"] is None and asked["prompts"] is None
    assert asked["grounding"] == {
        "model_dir": str(detector.resolve()), "phrases": {"sleeve": "clothing", "skin": "body"},
        "threshold": 0.4, "max_figure_fraction": 0.8, "rules": None}
    model = report["vision"]["model"]
    assert model["prompt_source"] == {"kind": "text", "file_name": "words.json",
                                      "sha256": digest(words)}
    found = model["grounding"]
    assert found["adapter"] == "grounding_dino" and found["model"] == "detector"
    assert [entry["dropped"] for entry in found["detections"]] == [
        None, "not_a_phrase_asked_for"]
    assert all(set(prompt) == {"file", "points", "box", "seed_pixel_count", "phrase",
                               "detection_score", "source"} for prompt in model["prompts"])
    assert "additional_prompt_sources" not in model


def test_words_seeds_and_points_given_together_all_reach_the_model(
        blender: str, character: Path, tmp_path: Path, monkeypatch) -> None:
    from modularcharacter import segment_cli
    asked = {}

    def run_sam2(python, script, job, *rest, **more):
        asked.update(job)
        return sam2_stand_in(blender, character)(python, script, job, *rest, **more)

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    words, points, detector = tmp_path / "words.json", tmp_path / "points.json", tmp_path / "d"
    words.write_text(json.dumps({"clothing": ["sleeve"]}), encoding="utf-8")
    points.write_text(json.dumps({"front": [{"label": "body", "points": [[5, 6, 1]]}]}),
                      encoding="utf-8")
    detector.mkdir()
    (detector / "config.json").write_text("{}", encoding="utf-8")
    code, workspace = run(character, tmp_path / "out", "--sam2-prompts", str(points),
                          "--sam2-text", str(words), "--grounding-model", str(detector),
                          *sam2_arguments(character, tmp_path))
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == [] and report["status"] == "completed"
    assert asked["grounding"]["phrases"] == {"sleeve": "clothing"}
    assert set(asked["seeds"]) == {"body", "clothing", "accessory"}
    assert asked["prompts"] == {"front": [{"label": "body", "points": [[5, 6, 1]], "box": None}]}
    model = report["vision"]["model"]
    seeds = character.parent / "labels-seeds.json"
    assert model["prompt_source"] == {"kind": "text", "file_name": "words.json",
                                      "sha256": digest(words)}
    assert model["additional_prompt_sources"] == [
        {"kind": "seeds", "file_name": "labels-seeds.json", "sha256": digest(seeds)},
        {"kind": "prompts", "file_name": "points.json", "sha256": digest(points)}]
    # A model's masks and labels given another way still do not go together.
    assert run(character, tmp_path / "out", "--labels", str(seeds),
               *sam2_arguments(character, tmp_path))[0] == 2


# --- shells ------------------------------------------------------------------------

def test_shell_evidence_is_an_option_and_says_what_it_labelled(
        blender: str, character: Path, rendered: Path, tmp_path: Path) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks")
    code, plain, _ = segment_with(character, tmp_path / "plain", masks)
    assert schema_errors(plain) == [] and "shells" not in plain["evidence"]

    code, report, workspace = segment_with(character, tmp_path / "out", masks, "--shell-evidence")
    assert schema_errors(report) == []
    shells = report["evidence"]["shells"]
    assert shells["shell_count"] == 2      # the tube and the piece apart from it
    assert sum(shells["shells_by_outcome"].values()) == shells["shell_count"]
    assert shells["supported_face_count"] == (
        shells["supported_unobserved_face_count"] + shells["supported_undecided_face_count"])
    # The body carries its clothes in one surface: that shell holds two labels and is
    # left alone, so with true masks nothing the views decided is changed.
    largest = shells["shells"][0]
    assert largest["outcome"] in ("labels_disagree", "nothing_to_support")
    truth = read(character.parent / "labels-truth.json")["labels"]
    given = read(workspace / "labels-input.json")["labels"]
    assert all(found in (true, "unknown") for found, true in zip(given, truth, strict=True))
    # What the views themselves counted is reported as it was.
    for key in ("observed_face_count", "unobserved_face_count", "undecided_face_count"):
        assert report["evidence"][key] == plain["evidence"][key]


def test_shells_are_listed_pictured_and_labelled_one_by_one(
        character: Path, tmp_path: Path, capsys) -> None:
    code, workspace = run(character, tmp_path / "out", "--list-shells", "--view-size", str(SIZE))
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert code == 0 and report["status"] == "rendered"
    assert report["shell_listing"] == {
        "file": "shells.json", "label_template": "shell-labels.json",
        "picture_directory": "shells", "shell_count": 2, "pictured_shell_count": 2}
    listed = read(workspace / "shells.json")
    assert listed["object"] == "Character" and listed["source_sha256"] == digest(character)
    mesh = tube()
    assert sum(shell["face_count"] for shell in listed["shells"]) == len(mesh["polygons"])
    for shell in listed["shells"]:
        picture = workspace / "shells" / shell["picture"]
        assert picture.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and shell["pixel_count"] > 0
        assert report["files"][f"shells/{shell['picture']}"] == digest(picture)
    template = read(workspace / "shell-labels.json")
    assert template["shells"] == {"0": "unknown", "1": "unknown"}

    # The small piece apart from the tube is one thing; the tube holds two and is left.
    small = min(listed["shells"], key=lambda shell: shell["face_count"])
    template["shells"][str(small["shell"])] = "accessory"
    labels = tmp_path / "my-shells.json"
    labels.write_text(json.dumps(template), encoding="utf-8")
    code, workspace = run(character, tmp_path / "out", "--shell-labels", str(labels),
                          "--solver", "none")
    report = read(workspace / "segmentation-report.json")
    assert schema_errors(report) == []
    assert report["label_source"]["kind"] == "shells"
    assert report["label_source"]["labelled_shell_count"] == 1
    assert report["label_source"]["sha256"] == digest(labels)
    given = read(workspace / "labels-input.json")["labels"]
    assert given.count("accessory") == small["face_count"]
    assert given.count("unknown") == len(given) - small["face_count"]
    assert "unknown_area_too_large" in report["review_reasons"]

    template["shells"]["7"] = "body"
    labels.write_text(json.dumps(template), encoding="utf-8")
    assert run(character, tmp_path / "out", "--shell-labels", str(labels))[0] == 2
    assert "no shell '7'" in capsys.readouterr().err
    assert run(character, tmp_path / "out", "--shell-labels", str(labels),
               "--labels", str(labels))[0] == 2


def test_a_shell_vote_decides_whole_shells_and_leaves_a_file_to_complete(
        blender: str, character: Path, rendered: Path, tmp_path: Path, capsys) -> None:
    masks = paint(blender, rendered, character, tmp_path / "masks")
    code, report, workspace = segment_with(character, tmp_path / "out", masks, "--shell-vote")
    assert schema_errors(report) == []
    vote = report["evidence"]["shell_vote"]
    # The tube carries body and clothing in one surface, so no vote decides it; the
    # piece apart from it is one thing.
    assert vote["shells_by_outcome"] == {"decided": 1, "not_enough_evidence": 0,
                                         "labels_disagree": 1}
    assert vote["shells"][0]["outcome"] == "labels_disagree" and vote["dropped_face_count"] > 0
    given = read(workspace / "labels-input.json")["labels"]
    assert set(given) == {"unknown", "accessory"}
    assert code == 1 and "unknown_area_too_large" in report["review_reasons"]
    voted = read(workspace / vote["label_file"])
    assert sorted(voted["shells"].values()) == ["accessory", "unknown"]
    assert report["files"]["shell-labels-voted.json"] == digest(workspace / vote["label_file"])
    assert any("1 of 2 shells were left unknown" in warning for warning in report["warnings"])

    # The file it leaves is a shell label file: given back, it gives the same labels.
    kept = tmp_path / "voted.json"
    kept.write_bytes((workspace / vote["label_file"]).read_bytes())
    code, workspace = run(character, tmp_path / "out", "--shell-labels", str(kept),
                          "--solver", "none")
    assert read(workspace / "labels-input.json")["labels"] == given

    assert run(character, tmp_path / "out", "--masks", str(masks), "--view-size", str(SIZE),
               "--shell-vote", "--shell-evidence")[0] == 2
    assert "--shell-vote" in capsys.readouterr().err



MAKE_BLOCK = """
import sys
import bmesh, bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new("Character")
grid = bmesh.new()
bmesh.ops.create_cube(grid, size=1.0)
bmesh.ops.subdivide_edges(grid, edges=grid.edges[:], cuts=3, use_grid_fill=True)
grid.to_mesh(mesh)
obj = bpy.data.objects.new("Character", mesh)
obj.scale = (1.0, 1.0, 2.0)
bpy.context.scene.collection.objects.link(obj)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[sys.argv.index("--") + 1])
"""


def test_more_directions_are_drawn_for_the_surface_the_fixed_ones_do_not_show(
        blender: str, rendered: Path, tmp_path: Path) -> None:
    # An upright block: the views that stand around it see its top and bottom edge-on.
    script, character = tmp_path / "block.py", tmp_path / "block.blend"
    script.write_text(MAKE_BLOCK, encoding="utf-8")
    blender_script(blender, script, str(character))
    code, workspace = run(character, tmp_path / "out", "--render-views", "--view-size", str(SIZE),
                          "--extra-views", "3")
    report = read(workspace / "segmentation-report.json")
    assert code == 0 and schema_errors(report) == []
    views = report["views"]
    extra = views["extra_views"]
    names = [view["name"] for view in views["views"]]
    added = [entry["name"] for entry in extra["added"]]
    assert added == ["extra_01", "extra_02"] and extra["stopped"] == "gain_below_minimum"
    assert names == ["front", "back", "left", "right", "front_left", "front_right",
                     "back_left", "back_right", *added]
    # One looks down on the block and one up at it; each adds a tenth of its surface.
    heights = sorted(entry["direction"][2] for entry in extra["added"])
    assert heights[0] < -0.5 and heights[1] > 0.5
    assert [entry["gain_when_chosen"] for entry in extra["added"]] == [0.1, 0.1]
    assert extra["observed_area_before"] == 0.8 and extra["observed_area_after"] == 1.0
    # Every view at one scale, and the added ones are drawn and mapped like the others.
    assert views["ortho_scale"] >= extra["ortho_scale_without"]
    for view in views["views"]:
        assert view["silhouette_mismatch"] < 0.005, view["name"]
        for name in view["files"].values():
            assert report["files"][f"views/{name}"] == digest(workspace / "views" / name)
    assert len(report["files"]) == 3 * len(names) + 2
    # The same asset gives the same directions.
    code, again = run(character, tmp_path / "again", "--render-views", "--view-size", str(SIZE),
                      "--extra-views", "3")
    assert read(again / "segmentation-report.json")["views"]["extra_views"] == extra
    # Without the option nothing is chosen and nothing is said of it.
    assert "extra_views" not in read(rendered / "segmentation-report.json")["views"]
    # Masks are drawn per view; the views are not known before they are chosen.
    assert run(character, tmp_path / "bad", "--masks", str(tmp_path), "--extra-views", "2")[0] == 2
    assert run(character, tmp_path / "bad", "--render-views", "--extra-views", "99")[0] == 2
