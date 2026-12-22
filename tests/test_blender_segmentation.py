"""End-to-end tests of `modularcharacter segment` on a generated Blender asset.

These check the topology-only path of issue #13. No model runs and no real
character is involved.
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
from segmentation_meshes import strap_faces, tube

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = ROOT / "tests" / "blender" / "make_segmentation_fixture.py"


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
        "multi_view_rendering": "not_implemented", "vision": "not_implemented",
        "boundary_reconstruction": "not_implemented", "separation": "not_implemented"}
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
