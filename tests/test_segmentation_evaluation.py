"""Scoring a labelling against reference labels (segment-score)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.segmentation.evaluation import score_labels
from modularcharacter.segment_score_cli import main, score_folder

# Two shells. Shell 0 is a strip of four faces 0-1-2-3, shell 1 two faces 4-5.
# links: first face, second face, shared edge length, angle, shares vertices
FEATURES = {
    "object": "Hero", "face_count": 6,
    "area": [1.0, 1.0, 1.0, 1.0, 2.0, 2.0],
    "component": [0, 0, 0, 0, 1, 1],
    "links": [[0, 1, 1.0, 0.0, True], [1, 2, 1.0, 0.0, True], [2, 3, 1.0, 0.0, True],
              [4, 5, 1.0, 0.0, True]],
}
TRUTH = ["body", "body", "clothing", "clothing", "accessory", "accessory"]


def test_the_reference_itself_scores_full_marks() -> None:
    found = score_labels(FEATURES, TRUTH, TRUTH)
    assert found["accuracy"] == found["mean_iou"] == 1.0
    assert found["wrong_area_ratio"] == 0.0 and found["unknown_area_ratio"] == 0.0
    assert found["boundary"] == {"rings": 2, "reference_length": 1.0, "predicted_length": 1.0,
                                 "precision": 1.0, "recall": 1.0, "f_score": 1.0}
    assert found["shells"]["entirely_right"] == 2


def test_wrong_and_unknown_area_are_told_apart() -> None:
    predicted = ["body", "body", "body", "clothing", "unknown", "unknown"]
    found = score_labels(FEATURES, predicted, TRUTH)
    assert found["labelled_area_ratio"] == pytest.approx(4 / 8)
    assert found["unknown_area_ratio"] == pytest.approx(4 / 8)
    assert found["wrong_area_ratio"] == pytest.approx(1 / 8)
    assert found["wrong_share_of_labelled"] == pytest.approx(1 / 4)
    assert found["labels"]["body"] == {"reference_area_ratio": 0.25, "precision": 0.666667,
                                       "recall": 1.0, "iou": 0.666667}
    assert found["labels"]["accessory"]["recall"] == 0.0
    assert found["confusion_area_ratio"]["clothing"]["body"] == pytest.approx(1 / 8)
    # Shell 0 has a wrong face, shell 1 none labelled: neither is entirely right.
    assert found["shells"]["entirely_right"] == 0
    assert found["shells"]["with_a_wrong_label"] == 1


def test_a_boundary_a_face_off_is_found_and_one_far_off_is_not() -> None:
    near = score_labels(FEATURES, ["body", "body", "body", "clothing", "accessory",
                                   "accessory"], TRUTH)
    assert near["boundary"]["precision"] == near["boundary"]["recall"] == 1.0
    far = score_labels(FEATURES, ["body", "body", "body", "clothing", "accessory",
                                  "accessory"], TRUTH, rings=0)
    assert far["boundary"]["precision"] == 0.0 and far["boundary"]["f_score"] is None


def test_faces_the_reference_leaves_unknown_are_not_scored() -> None:
    truth = ["body", "body", "clothing", "clothing", "unknown", "unknown"]
    found = score_labels(FEATURES, ["body", "body", "clothing", "clothing", "body", "body"],
                         truth)
    assert found["scored_area_ratio"] == 0.5
    assert found["accuracy"] == 1.0


def test_labellings_of_another_mesh_are_refused() -> None:
    with pytest.raises(ValueError, match="6 faces"):
        score_labels(FEATURES, TRUTH[:5], TRUTH)


def write(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def segmentation_folder(folder: Path, refined: list[str]) -> Path:
    write(folder / "face-features.json", FEATURES)
    write(folder / "segmentation-report.json", {
        "asset_id": "asset-1", "source": {"file_name": "hero.blend"}, "method": "multi_view_masks",
        "status": "needs_review", "review_required": True, "review_reasons": ["low_confidence"],
        "confidence": 0.4, "confidence_details": {"band": "no_auto_approval"}, "model": "m"})
    write(folder / "labels-input.json", {"object": "Hero", "face_count": 6,
                                         "labels": ["unknown"] * 6})
    write(folder / "labels-refined.json", {"object": "Hero", "face_count": 6,
                                           "labels": refined})
    return folder


def test_a_segmentation_folder_is_scored_stage_by_stage(tmp_path: Path) -> None:
    folder = segmentation_folder(tmp_path, TRUTH)
    truth = write(tmp_path.parent / "truth.json", {
        "object": "Hero", "face_count": 6, "labels": TRUTH,
        "provenance": {"method": "author_objects"}})
    assert main([str(folder), "--truth", str(truth)]) == 0
    found = json.loads((folder / "segmentation-score.json").read_text(encoding="utf-8"))
    assert found["reference"]["provenance"] == {"method": "author_objects"}
    assert found["segmentation"]["band"] == "no_auto_approval"
    assert found["stages"]["evidence"]["labelled_area_ratio"] == 0.0
    assert found["stages"]["refined"]["accuracy"] == 1.0
    assert found["stages"]["cut"] is None
    schema = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                         / "segmentation-score.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(found)


def test_a_reference_for_another_object_or_size_is_refused(tmp_path: Path) -> None:
    (tmp_path / "seg").mkdir()
    folder = segmentation_folder(tmp_path / "seg", TRUTH)
    other = write(tmp_path / "other.json", {"object": "Villain", "labels": TRUTH})
    with pytest.raises(ValueError, match="'Villain'"):
        score_folder(folder, other)
    short = write(tmp_path / "short.json", {"labels": TRUTH[:4]})
    with pytest.raises(ValueError, match="Cannot use the reference"):
        score_folder(folder, short)
    assert main([str(tmp_path / "missing"), "--truth", str(short)]) == 2
