"""Tests for planning a cut along label boundaries. None of them needs Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.segmentation.features import face_geometry
from modularcharacter.core.segmentation.labels import label_iou
from modularcharacter.core.segmentation.pipeline import analyze_mesh, segment_mesh
from modularcharacter.core.segmentation.reconstruction import (
    ReconstructionParameters, plan_cut,
)
from segmentation_meshes import ragged, strap_faces, tube

TOLERANCE = 1e-5


def cut_positions(mesh: dict, plan: dict) -> list[tuple]:
    positions = [tuple(point) for point in mesh["positions"]]
    for a, b, t in plan["edge_splits"]:
        positions.append(tuple(p + t * (q - p) for p, q in
                               zip(mesh["positions"][a], mesh["positions"][b], strict=True)))
    return positions


def check_tiling(mesh: dict, plan: dict) -> None:
    """The cut faces cover exactly what the source faces covered, face by face."""
    _, _, before = face_geometry(mesh["positions"], mesh["polygons"])
    _, _, after = face_geometry(cut_positions(mesh, plan), plan["polygons"])
    covered = [0.0] * len(before)
    for area, source in zip(after, plan["source_faces"], strict=True):
        covered[source] += area
    assert covered == pytest.approx(before, abs=1e-9)
    assert all(len(set(polygon)) == len(polygon) >= 3 for polygon in plan["polygons"])
    assert len(plan["polygons"]) == len(mesh["polygons"]) + plan["faces_cut"]
    assert all(0.0 < t < 1.0 for _, _, t in plan["edge_splits"])
    assert plan["vertices_added"] == len(plan["edge_splits"])


def refined_tube(seed: int = 11, seam: bool = True) -> tuple[dict, list[str]]:
    mesh = tube(seam=seam)
    graph, _ = analyze_mesh(mesh, TOLERANCE)
    return mesh, segment_mesh(graph, ragged(mesh, seed=seed))["labels"]


def test_a_boundary_that_already_runs_along_the_mesh_is_not_cut() -> None:
    mesh = tube()
    plan = plan_cut(mesh["positions"], mesh["polygons"], mesh["truth"], TOLERANCE)
    assert plan["status"] == "unchanged"
    assert plan["edge_splits"] == [] and plan["face_splits"] == []
    assert plan["polygons"] == [list(polygon) for polygon in mesh["polygons"]]
    assert plan["labels"] == mesh["truth"]
    assert plan["boundary"]["before"] == plan["boundary"]["after"]
    assert plan["pairs"][0]["moved_vertex_count"] == 0


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_the_cut_takes_out_what_edges_alone_cannot(seed: int) -> None:
    mesh, labels = refined_tube(seed)
    given = ragged(mesh, seed=seed)
    graph, _ = analyze_mesh(mesh, TOLERANCE)
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE)
    assert plan["status"] == "planned" and plan["reasons"] == []
    check_tiling(mesh, plan)
    boundary = plan["boundary"]
    assert boundary["irregularity_change"] <= -0.25
    # Against the labels as they were given: far past the 50 % the issue asks for.
    start = segment_mesh(graph, given)["boundary"]["before"]["irregularity"]
    assert boundary["after"]["irregularity"] <= 0.3 * start
    assert boundary["after"]["loop_count"] == boundary["before"]["loop_count"]
    assert boundary["after"]["branch_point_count"] == 0
    assert plan["faces_cut"] > 10 and plan["vertices_added"] > 10
    # No vertex of the source is moved; the boundary moves less than an edge's length.
    assert 0.0 < plan["max_displacement"] <= plan["pairs"][0]["mean_edge_length"]
    for name in ("body", "clothing", "accessory"):
        change = (plan["label_counts"]["after"][name]["area_ratio"]
                  - plan["label_counts"]["before"][name]["area_ratio"])
        assert abs(change) < 0.005, name
    # Each piece of a cut face lies on one side: area-weighted labels stay close to the truth.
    truth = [mesh["truth"][source] for source in plan["source_faces"]]
    _, _, areas = face_geometry(cut_positions(mesh, plan), plan["polygons"])
    before = label_iou(labels, mesh["truth"], graph.areas)["clothing"]
    assert label_iou(plan["labels"], truth, areas)["clothing"] >= before - 0.005


def test_thin_and_separate_things_are_left_alone() -> None:
    mesh, labels = refined_tube()
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE)
    strap = set(strap_faces(mesh))
    accessory = {face for face, spot in enumerate(mesh["where"]) if spot is None}
    cut_faces = {split[0] for split in plan["face_splits"]}
    assert not cut_faces & (strap | accessory)
    for polygon, label, source in zip(plan["polygons"], plan["labels"], plan["source_faces"],
                                      strict=True):
        if source in strap:
            assert label == "clothing" and polygon == list(mesh["polygons"][source])
        if source in accessory:
            assert label == "accessory"
    assert plan["pairs"][0]["frozen_vertex_count"] >= 16   # the strap's two edges


def test_the_cut_keeps_the_mesh_closed_where_it_was_and_respects_seams() -> None:
    mesh, labels = refined_tube(seam=True)
    whole, same_labels = refined_tube(seam=False)
    assert labels == same_labels
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE)
    plain = plan_cut(whole["positions"], whole["polygons"], labels, TOLERANCE)
    assert plan["faces_cut"] == plain["faces_cut"]
    assert plan["boundary"]["after"] == plain["boundary"]["after"]
    # An edge on the seam is two edges in the same place; both are split, at the same spot.
    assert len(plan["edge_splits"]) >= len(plain["edge_splits"])
    for made, source in ((plan, mesh), (plain, whole)):
        _, before = analyze_mesh(source, TOLERANCE)
        _, after = analyze_mesh({"positions": cut_positions(source, made),
                                 "polygons": made["polygons"]}, TOLERANCE)
        for kind in ("raw", "welded"):
            for count in ("boundary_edge_count", "non_manifold_edge_count",
                          "connected_component_count"):
                assert after[kind][count] == before[kind][count], (kind, count)
        assert after["seam_link_count"] >= before["seam_link_count"]


def test_a_plan_that_would_break_regions_is_rejected() -> None:
    # Labels straight from a careless labelling: islands and pinches everywhere.
    mesh = tube()
    labels = ["body" if label == "unknown" else label for label in ragged(mesh)]
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE)
    assert plan["status"] == "rejected"
    assert "regions_split_or_merged" in plan["reasons"]


def test_a_change_of_area_beyond_the_limit_is_rejected() -> None:
    mesh, labels = refined_tube()
    strict = ReconstructionParameters(max_area_change_ratio=0.0)
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE, strict)
    assert plan["status"] == "rejected"
    assert plan["reasons"] == ["label_area_changed_too_much"]


def test_too_small_a_gain_is_not_worth_a_cut() -> None:
    mesh, labels = refined_tube()
    plan = plan_cut(mesh["positions"], mesh["polygons"], labels, TOLERANCE,
                    ReconstructionParameters(min_improvement=0.99))
    assert plan["status"] == "unchanged"


def test_quads_are_divided_too() -> None:
    columns, rows = 10, 6
    positions = [(float(x), float(y), 0.0) for y in range(rows + 1) for x in range(columns + 1)]
    polygons, labels = [], []
    for y in range(rows):
        for x in range(columns):
            a = y * (columns + 1) + x
            polygons.append((a, a + 1, a + columns + 2, a + columns + 1))
            labels.append("clothing" if y >= 3 + (x // 2) % 2 else "body")   # battlements
    mesh = {"positions": positions, "polygons": polygons}
    plan = plan_cut(positions, polygons, labels, TOLERANCE)
    assert plan["status"] == "planned"
    check_tiling(mesh, plan)
    assert plan["boundary"]["after"]["irregularity"] < plan["boundary"]["before"]["irregularity"]
    assert any(len(polygon) > 4 for polygon in plan["polygons"]) or plan["faces_cut"] > 0


def test_where_three_labels_meet_nothing_moves() -> None:
    columns, rows = 8, 8
    positions = [(float(x), float(y), 0.0) for y in range(rows + 1) for x in range(columns + 1)]
    polygons, labels = [], []
    for y in range(rows):
        for x in range(columns):
            a = y * (columns + 1) + x
            for face in ((a, a + 1, a + columns + 2), (a, a + columns + 2, a + columns + 1)):
                polygons.append(face)
                labels.append("accessory" if x >= 6 else "clothing" if y >= 4 else "body")
    plan = plan_cut(positions, polygons, labels, TOLERANCE)
    assert plan["status"] == "unchanged" and plan["edge_splits"] == []
    assert [pair["labels"] for pair in plan["pairs"]] == [
        ["body", "clothing"], ["body", "accessory"], ["clothing", "accessory"]]
    assert all(pair["frozen_vertex_count"] >= 1 for pair in plan["pairs"])


def test_parameters_are_checked() -> None:
    assert ReconstructionParameters().problems() == []
    for wrong in ({"iterations": 0}, {"shrink": 1.5}, {"inflate": 0.2}, {"snap": 2.0},
                  {"max_displacement": 0.0}, {"max_tooth_edges": 1},
                  {"max_area_change_ratio": -0.1}):
        assert ReconstructionParameters(**wrong).problems(), wrong
    with pytest.raises(ValueError):
        plan_cut([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)], ["body"], TOLERANCE,
                 ReconstructionParameters(iterations=0))
