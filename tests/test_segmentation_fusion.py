"""Tests for fusing the evidence of several views and for mask files. No Blender."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from modularcharacter.adapters.vision.mask_files import (
    MaskError, load_masks, parse_name, png_size,
)
from modularcharacter.core.segmentation.fusion import (
    FusionParameters, fuse_views, refinement_evidence, view_directions,
)
from modularcharacter.core.segmentation.labels import check_probabilities
from modularcharacter.core.segmentation.pipeline import evidence_review_reasons
from modularcharacter.segment_cli import main


def view(name: str, visible: dict[int, int], **masks: dict[int, int]) -> dict:
    """A view that shows `visible` and has one mask per keyword, label -> face pixels."""
    return {"name": name, "visible": list(visible.items()),
            "masks": [{"label": label, "confidence": 1.0, "faces": list(faces.items())}
                      for label, faces in masks.items()]}


def test_a_mask_labels_the_faces_it_covers_and_the_rest_is_body() -> None:
    fused = fuse_views(3, [view("front", {0: 100, 1: 100, 2: 100}, clothing={0: 100, 1: 30})])
    assert fused["labels"] == ["clothing", "body", "body"]
    assert fused["probabilities"] == [{"clothing": 1.0}, {"body": 0.7, "clothing": 0.3},
                                      {"body": 1.0}]
    assert fused["conflicting"] == []
    summary = fused["summary"]
    assert summary["observed_face_count"] == 3 and summary["unobserved_face_count"] == 0
    assert summary["views"] == [{"name": "front", "visible_face_count": 3, "mask_count": 1,
                                 "faces_by_label": {"body": 2, "clothing": 1, "accessory": 0}}]


def test_a_view_that_does_not_show_a_face_does_not_vote_on_it() -> None:
    # Face 0 is hidden from the back; the back view's "everything is body" is not about it.
    fused = fuse_views(2, [view("front", {0: 50, 1: 50}, clothing={0: 50}),
                           view("back", {1: 80}, clothing={})])
    assert fused["probabilities"][0] == {"clothing": 1.0}
    assert fused["labels"] == ["clothing", "body"]


def test_a_face_nothing_shows_gets_no_probability() -> None:
    fused = fuse_views(3, [view("front", {0: 100, 1: 3}, clothing={0: 100, 1: 3})],
                       areas=[1.0, 1.0, 2.0])
    assert fused["labels"] == ["clothing", "unknown", "unknown"]
    assert fused["probabilities"][1] is None and fused["probabilities"][2] is None
    assert fused["summary"]["unobserved_face_count"] == 2
    assert fused["summary"]["unobserved_area_ratio"] == 0.75
    assert refinement_evidence(fused)[1:] == [None, None]
    assert check_probabilities(refinement_evidence(fused), 3)[1:] == [None, None]


def test_views_that_disagree_leave_the_face_undecided_and_marked() -> None:
    fused = fuse_views(2, [view("front", {0: 60, 1: 60}, clothing={0: 60, 1: 60}),
                           view("back", {0: 60, 1: 3}, clothing={})])
    assert fused["labels"] == ["unknown", "clothing"]
    assert fused["probabilities"][0] == {"body": 0.5, "clothing": 0.5}
    assert fused["conflicting"] == [0]     # face 1: three pixels is no opinion to set against 60
    assert fused["summary"]["undecided_face_count"] == 1
    assert fused["summary"]["conflicting_area_ratio"] == 0.5
    assert refinement_evidence(fused)[0] is None
    assert evidence_review_reasons([], fused["summary"]) == ["views_disagree"]


def test_a_view_counts_by_how_much_of_the_face_it_shows() -> None:
    fused = fuse_views(1, [view("front", {0: 90}, clothing={}),
                           view("left", {0: 10}, clothing={0: 10})])
    assert fused["labels"] == ["body"]
    assert fused["probabilities"] == [{"body": 0.9, "clothing": 0.1}]
    assert fused["conflicting"] == [0]


def test_unmasked_pixels_can_be_left_saying_nothing() -> None:
    silent = FusionParameters(unmasked_label="unknown")
    fused = fuse_views(3, [view("front", {0: 100, 1: 100, 2: 100}, clothing={0: 60, 1: 30})],
                       parameters=silent)
    assert fused["probabilities"] == [{"clothing": 0.6}, {"clothing": 0.3}, {}]
    assert fused["labels"] == ["clothing", "unknown", "unknown"]
    assert fused["summary"]["undecided_face_count"] == 2
    evidence = refinement_evidence(fused)
    # What no label claimed is spread evenly: 0.6 is not turned into certainty.
    assert evidence[0] == pytest.approx({"body": 0.4 / 3, "clothing": 0.6 + 0.4 / 3,
                                         "accessory": 0.4 / 3})
    assert evidence[1:] == [None, None]


def test_a_mask_votes_with_its_confidence_and_masks_may_overlap() -> None:
    faint = {"name": "front", "visible": [(0, 100)],
             "masks": [{"label": "clothing", "confidence": 0.4, "faces": [(0, 100)]}]}
    fused = fuse_views(1, [faint], parameters=FusionParameters(unmasked_label="unknown"))
    assert fused["probabilities"] == [{"clothing": 0.4}] and fused["labels"] == ["unknown"]
    both = view("front", {0: 100}, clothing={0: 100}, accessory={0: 100})
    fused = fuse_views(1, [both])
    assert fused["probabilities"] == [{"accessory": 1.0, "clothing": 1.0}]
    assert fused["labels"] == ["unknown"]          # two masks claim it equally
    more = view("front", {0: 100}, clothing={0: 500})
    assert fuse_views(1, [more])["probabilities"] == [{"clothing": 1.0}]   # never above what shows


@pytest.mark.parametrize("bad", [
    {"name": "v", "visible": [(5, 10)], "masks": []},
    {"name": "v", "visible": [(0, 10)],
     "masks": [{"label": "clothing", "confidence": 1.0, "faces": [(1, 10)]}]},
    {"name": "v", "visible": [(0, 10)],
     "masks": [{"label": "unknown", "confidence": 1.0, "faces": []}]},
    {"name": "v", "visible": [(0, 10)],
     "masks": [{"label": "body", "confidence": 1.5, "faces": []}]},
])
def test_evidence_that_cannot_be_is_refused(bad: dict) -> None:
    with pytest.raises(ValueError):
        fuse_views(2, [bad])


def test_parameters_and_view_sets() -> None:
    assert [name for name, _ in view_directions(4)] == ["front", "back", "left", "right"]
    assert len(view_directions(8)) == 8 and len(view_directions(10)) == 10
    assert dict(view_directions(10))["top"] == (0.0, 0.0, 1.0)
    for name, direction in view_directions(10):
        assert sum(value * value for value in direction) == pytest.approx(1.0), name
    with pytest.raises(ValueError):
        view_directions(6)
    for wrong in ({"unmasked_label": "hat"}, {"min_visible_pixels": 0}, {"min_probability": 0.0},
                  {"min_margin": 2.0}):
        assert FusionParameters(**wrong).problems(), wrong
        with pytest.raises(ValueError):
            fuse_views(1, [], parameters=FusionParameters(**wrong))


def test_review_reasons_for_view_evidence() -> None:
    calm = {"conflicting_area_ratio": 0.01}
    assert evidence_review_reasons([{"silhouette_mismatch": 0.002}], calm) == []
    assert evidence_review_reasons([{"silhouette_mismatch": 0.002},
                                    {"silhouette_mismatch": 0.05}], calm) == ["face_map_mismatch"]


# --- mask files ----------------------------------------------------------------

def png(path: Path, width: int, height: int) -> Path:
    """The start of a PNG file: enough to read its size from."""
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR"
                     + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00")
    return path


VIEWS = ["front", "front_left", "back"]


def test_mask_file_names() -> None:
    assert parse_name("front_clothing.png", VIEWS) == ("front", "clothing")
    assert parse_name("front_left_clothing_2.png", VIEWS) == ("front_left", "clothing")
    assert parse_name("back_accessory_belt_buckle.png", VIEWS) == ("back", "accessory")
    for wrong in ("top_clothing.png", "front_hat.png", "front_unknown.png", "clothing.png",
                  "front_left.png"):
        with pytest.raises(MaskError):
            parse_name(wrong, VIEWS)


def test_masks_are_loaded_with_their_confidence(tmp_path: Path) -> None:
    png(tmp_path / "front_clothing.png", 64, 64)
    png(tmp_path / "front_left_body.png", 64, 64)
    (tmp_path / "masks.json").write_text(json.dumps({"front_clothing.png": 0.7}),
                                         encoding="utf-8")
    assert png_size(tmp_path / "front_clothing.png") == (64, 64)
    masks = load_masks(tmp_path, VIEWS, 64)
    assert [(mask["file"], mask["view"], mask["label"], mask["confidence"]) for mask in masks] == [
        ("front_clothing.png", "front", "clothing", 0.7),
        ("front_left_body.png", "front_left", "body", 1.0)]
    assert all(len(mask["sha256"]) == 64 and Path(mask["path"]).is_file() for mask in masks)


def test_masks_that_cannot_be_used_are_refused_not_skipped(tmp_path: Path) -> None:
    with pytest.raises(MaskError, match="not found"):
        load_masks(tmp_path / "none", VIEWS, 64)
    with pytest.raises(MaskError, match="No mask"):
        load_masks(tmp_path, VIEWS, 64)
    good = png(tmp_path / "front_clothing.png", 64, 64)
    with pytest.raises(MaskError, match="64x64"):
        load_masks(tmp_path, VIEWS, 128)
    stray = png(tmp_path / "top_clothing.png", 64, 64)
    with pytest.raises(MaskError, match="rendered view"):
        load_masks(tmp_path, VIEWS, 64)
    stray.unlink()
    fake = tmp_path / "back_clothing.png"
    fake.write_text("not a picture", encoding="utf-8")
    with pytest.raises(MaskError, match="not a PNG"):
        load_masks(tmp_path, VIEWS, 64)
    fake.unlink()
    for content, message in (('{"front_clothing.png": 2}', "confidence"),
                             ('{"front_clothing.png": true}', "confidence"),
                             ('{"other.png": 0.5}', "not there"), ("[]", "map file names"),
                             ("{", "Cannot read")):
        (tmp_path / "masks.json").write_text(content, encoding="utf-8")
        with pytest.raises(MaskError, match=message):
            load_masks(tmp_path, VIEWS, 64)
    (tmp_path / "masks.json").unlink()
    assert [mask["file"] for mask in load_masks(tmp_path, VIEWS, 64)] == [good.name]


def test_mask_arguments_are_checked_before_blender_is_needed(tmp_path: Path, capsys) -> None:
    source = tmp_path / "mesh.blend"
    source.write_bytes(b"not read")
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"labels": []}), encoding="utf-8")
    masks = tmp_path / "masks"
    masks.mkdir()
    root = ["--output-root", str(tmp_path / "out")]
    assert main([str(source), "--masks", str(masks), "--labels", str(labels), *root]) == 2
    assert main([str(source), "--masks", str(masks), "--vertex-group", "a=body", *root]) == 2
    assert main([str(source), "--render-views", "--view-size", "8", *root]) == 2
    assert main([str(source), "--render-views", "--render-samples", "0", *root]) == 2
    assert "error:" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
