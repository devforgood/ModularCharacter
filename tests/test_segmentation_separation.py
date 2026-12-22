"""Tests for planning the separation of a labelled mesh. None of them needs Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.segmentation.labels import LabelError
from modularcharacter.core.segmentation.separation import (
    finish_part_record, part_segmentation, plan_separation,
)
from segmentation_meshes import COLUMNS, tube
from test_extraction import build, raw_part, schema_errors, welded

TOLERANCE = 1e-5
SQUARE = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
PASSED = {"result": "passed", "findings": []}


def by_label(parts: list[dict]) -> dict[str, dict]:
    return {part["label"]: part for part in parts}


def test_every_face_goes_to_the_part_of_its_label() -> None:
    mesh = tube()
    parts = plan_separation(mesh["positions"], mesh["polygons"], mesh["truth"], TOLERANCE)
    assert [part["label"] for part in parts] == ["body", "clothing", "accessory"]
    assert sorted(face for part in parts for face in part["faces"]) == list(
        range(len(mesh["polygons"])))
    for part in parts:
        assert all(mesh["truth"][face] == part["label"] for face in part["faces"])
        assert part["face_count"] == len(part["faces"])
        assert part["vertex_count"] == len({v for face in part["faces"]
                                            for v in mesh["polygons"][face]})


def test_edges_the_separation_opens_are_told_from_the_ones_already_open() -> None:
    mesh = tube()
    parts = by_label(plan_separation(mesh["positions"], mesh["polygons"], mesh["truth"],
                                     TOLERANCE))
    # Body and clothing meet along the same edges, so each is opened as often.
    assert parts["body"]["cut_boundary_edge_count"] > 0
    assert parts["body"]["cut_boundary_edge_count"] == parts["clothing"][
        "cut_boundary_edge_count"]
    # The tube is open at both ends, which are clothing; the body had no open edge.
    assert parts["clothing"]["source_boundary_edge_count"] == 2 * COLUMNS
    assert parts["body"]["source_boundary_edge_count"] == 0
    # The accessory touches nothing and is closed.
    assert (parts["accessory"]["cut_boundary_edge_count"],
            parts["accessory"]["source_boundary_edge_count"]) == (0, 0)


def test_vertices_doubled_at_a_seam_count_as_one_place() -> None:
    # Two triangles of a square that share no vertex, as a file format leaves them.
    positions = [SQUARE[0], SQUARE[1], SQUARE[2], SQUARE[0], SQUARE[2], SQUARE[3]]
    parts = by_label(plan_separation(positions, [(0, 1, 2), (3, 4, 5)], ["body", "clothing"],
                                     TOLERANCE))
    for label in ("body", "clothing"):
        assert parts[label]["cut_boundary_edge_count"] == 1
        assert parts[label]["source_boundary_edge_count"] == 2


def test_an_edge_with_two_faces_of_the_part_left_is_not_open() -> None:
    # Three triangles on one edge: two stay together, the third leaves.
    positions = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)]
    parts = by_label(plan_separation(positions, [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
                                     ["body", "body", "clothing"], TOLERANCE))
    assert parts["body"]["cut_boundary_edge_count"] == 0
    assert parts["body"]["source_boundary_edge_count"] == 4
    assert parts["clothing"]["cut_boundary_edge_count"] == 1
    assert parts["clothing"]["source_boundary_edge_count"] == 2


def test_a_mesh_of_one_label_is_one_part_with_nothing_opened() -> None:
    parts = plan_separation(SQUARE, [(0, 1, 2, 3)], ["clothing"], TOLERANCE)
    assert len(parts) == 1 and parts[0]["cut_boundary_edge_count"] == 0
    assert parts[0]["source_boundary_edge_count"] == 4


def test_labels_that_do_not_fit_the_mesh_are_refused() -> None:
    with pytest.raises(LabelError):
        plan_separation(SQUARE, [(0, 1, 2, 3)], ["body", "clothing"], TOLERANCE)
    with pytest.raises(LabelError):
        plan_separation(SQUARE, [(0, 1, 2, 3)], ["trousers"], TOLERANCE)


def segmentation(**overrides) -> dict:
    options = {
        "label": "clothing", "method": "topology_only", "model": None,
        "source_object": "Character", "label_source": "file", "boundary_refinement": "cut",
        "base": "segmented.blend", "source_boundary_edge_count": 4, "review_reasons": [],
        "checks": {"uvs": PASSED, "weights": PASSED}, "not_checked": ["edge data"]}
    options.update(overrides)
    return part_segmentation(**options)


def test_the_part_record_says_how_the_part_was_told_apart() -> None:
    found = segmentation()
    assert found["label"] == "clothing" and found["mask_domain"] == "face"
    assert found["confidence"] is None           # none is computed, none is made up
    assert not found["review_required"] and found["review_reasons"] == []
    assert found["preservation"] == {"result": "passed", "checks": ["uvs", "weights"],
                                     "not_checked": ["edge data"]}


def test_what_the_report_sent_to_review_the_part_is_sent_to_as_well() -> None:
    found = segmentation(review_reasons=["views_disagree"])
    assert found["review_required"] and found["review_reasons"] == ["views_disagree"]


def test_the_part_of_unknown_faces_always_needs_review() -> None:
    found = segmentation(label="unknown")
    assert found["review_required"] and found["review_reasons"] == ["unknown_label"]


def test_a_failed_check_shows_in_the_record() -> None:
    found = segmentation(checks={"uvs": {"result": "failed", "findings": ["off"]},
                                 "weights": PASSED})
    assert found["preservation"]["result"] == "failed"


def test_a_segmented_part_record_is_a_valid_part_record() -> None:
    raw = raw_part(welded=welded(boundary=10), cut_boundary_edge_count=6)
    raw["extraction"] = {"method": "segmentation", "object_name": "Character",
                         "material_name": None, "label": "clothing"}
    record = finish_part_record(build(raw), segmentation())
    assert schema_errors(record) == []
    assert record["schema_version"] == "1.3"
    assert record["category"] == "clothing"
    assert record["category_source"] == {"method": "segmentation", "rule": None}
    assert record["segmentation"]["label"] == "clothing"
    assert record["geometry"]["cut_boundary_edge_count"] == 6
    assert record["warnings"][:2] == [
        "Separating by label opened 6 boundary edges; the part is not closed there.",
        "Part has 4 open boundary edges from the source mesh."]
    # Fail closed, as for any part: not eligible for assembly until the gate says so.
    assert record["compatibility"]["class"] == "unknown"
    assert not record["compatibility"]["accepted_for_same_skeleton_mvp"]
