"""Tests for topology-only segmentation. None of them needs Blender."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from modularcharacter.core.segmentation import refinement
from modularcharacter.core.segmentation.boundary import (
    boundary_chains, boundary_metrics, irregularity_change,
)
from modularcharacter.core.segmentation.features import face_geometry
from modularcharacter.core.segmentation.graph import build_face_graph
from modularcharacter.core.segmentation.labels import (
    LabelError, check_probabilities, label_counts, label_iou, labels_from_probabilities,
    load_label_file, parse_label_data,
)
from modularcharacter.core.segmentation.pipeline import (
    ReviewThresholds, analyze_mesh, component_purity, non_manifold_summary, segment_mesh,
)
from modularcharacter.core.segmentation.refinement import (
    RefinementParameters, fill_unknown, minimum_cut, pair_weights, refine_labels,
)
from modularcharacter.segment_cli import choose_object, main, vertex_group_labels
from segmentation_meshes import NOISE, UNKNOWN_PATCH, ragged, strap_faces, tube

TOLERANCE = 1e-5


def grid(columns: int, rows: int, *, triangles: bool = True) -> dict:
    """A flat sheet of unit squares, each cut along the same diagonal."""
    positions = [(float(x), float(y), 0.0) for y in range(rows + 1) for x in range(columns + 1)]
    polygons, where = [], []
    for y in range(rows):
        for x in range(columns):
            a = y * (columns + 1) + x
            b, d = a + 1, a + columns + 1
            c = d + 1
            for face in ([(a, b, c), (a, c, d)] if triangles else [(a, b, c, d)]):
                polygons.append(face)
                where.append((x, y))
    return {"positions": positions, "polygons": polygons, "where": where}


def graph_of(mesh: dict):
    return analyze_mesh(mesh, TOLERANCE)[0]


# --- features and graph -------------------------------------------------------

def test_face_geometry_of_a_square_and_of_a_face_without_area() -> None:
    positions = [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0), (5, 5, 5)]
    centers, normals, areas = face_geometry(positions, [(0, 1, 2, 3), (4, 4, 4)])
    assert centers[0] == (1.0, 1.0, 0.0)
    assert normals[0] == (0.0, 0.0, 1.0)
    assert areas == [4.0, 0.0]
    assert normals[1] == (0.0, 0.0, 0.0)


def test_links_record_length_and_angle() -> None:
    # Two unit squares folded along their shared edge by 90 degrees.
    positions = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 0, 1), (1, 1, 1)]
    graph = build_face_graph(positions, [(0, 1, 2, 3), (1, 4, 5, 2)])
    assert len(graph.links) == 1
    link = graph.links[0]
    assert link.length == pytest.approx(1.0)
    assert link.dihedral == pytest.approx(90.0)
    assert link.raw
    assert graph.boundary_edge_count == 6
    assert graph.curvature == [pytest.approx(90.0), pytest.approx(90.0)]


def test_one_object_is_not_assumed_to_be_one_surface() -> None:
    _, analysis = analyze_mesh(tube(), TOLERANCE)
    assert not analysis["single_connected_surface"]
    assert analysis["welded"]["connected_component_count"] == 2
    assert [entry["face_count"] for entry in analysis["components"]] == [912, 8]


def test_a_seam_parts_raw_topology_but_not_welded_topology() -> None:
    seamed, whole = tube(seam=True), tube(seam=False)
    graph, analysis = analyze_mesh(seamed, TOLERANCE)
    _, plain = analyze_mesh(whole, TOLERANCE)
    # The strip's two ends are open in raw topology and closed once welded.
    assert analysis["raw"]["boundary_edge_count"] == plain["raw"]["boundary_edge_count"] + 40
    assert analysis["welded"]["boundary_edge_count"] == plain["welded"]["boundary_edge_count"]
    assert analysis["seam_link_count"] == 20 and plain["seam_link_count"] == 0
    assert sum(1 for link in graph.links if not link.raw) == 20
    # Welding is a diagnosis: the mesh keeps every vertex it had.
    assert len(seamed["positions"]) == len(whole["positions"]) + 21
    assert len(graph.welded) == len(seamed["positions"])


def test_an_edge_used_by_three_faces_is_counted_and_links_them_all() -> None:
    positions = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)]
    graph = build_face_graph(positions, [(0, 1, 2), (1, 0, 3), (0, 1, 4)])
    assert graph.non_manifold_edge_count == 1
    assert len(graph.links) == 3
    assert graph.non_manifold_edges == [(0, 1, 2)]


def test_non_manifold_edges_are_placed_by_the_labels_around_them() -> None:
    # Two fins, each an edge shared by three faces, in pieces apart from each other.
    positions = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1),
                 (5, 0, 0), (6, 0, 0), (5, 1, 0), (5, -1, 0), (5, 0, 1)]
    graph = build_face_graph(positions, [(0, 1, 2), (1, 0, 3), (0, 1, 4),
                                         (5, 6, 7), (6, 5, 8), (5, 6, 9)])
    assert non_manifold_summary(graph, ["clothing"] * 3 + ["body"] * 3) == {
        "edge_count": 2, "between_labels": 0, "shell_count": 2,
        "within_label": {"body": 1, "clothing": 1, "accessory": 0, "unknown": 0}}
    mixed = non_manifold_summary(graph, ["clothing", "body", "clothing"] + ["unknown"] * 3)
    assert mixed["between_labels"] == 1 and mixed["within_label"]["unknown"] == 1
    found = segment_mesh(graph, ["clothing"] * 3 + ["body"] * 3)
    assert found["non_manifold_edges"]["edge_count"] == 2
    assert "non_manifold_edges" in found["review_reasons"]     # described, not excused


# --- labels -------------------------------------------------------------------

def test_label_data_in_both_forms() -> None:
    listed = parse_label_data({"labels": ["body", "clothing", "unknown"], "object": "Mesh"}, 3)
    assert listed == {"object": "Mesh", "labels": ["body", "clothing", "unknown"],
                      "probabilities": None}
    by_face = parse_label_data({"faces": {"clothing": [1]}, "default": "body"}, 3)
    assert by_face["labels"] == ["body", "clothing", "body"]
    assert parse_label_data({"faces": {"clothing": [2]}}, 3)["labels"] == [
        "unknown", "unknown", "clothing"]


@pytest.mark.parametrize("data", [
    [],
    {},
    {"labels": ["body"]},
    {"labels": ["body", "shoe", "body"]},
    {"labels": ["body"] * 3, "face_count": 4},
    {"faces": {"clothing": [3]}},
    {"faces": {"clothing": [1], "body": [1]}},
    {"faces": {"hat": [1]}},
    {"labels": ["body"] * 3, "probabilities": [{"body": 1}]},
    {"labels": ["body"] * 3, "probabilities": [{"unknown": 1}, None, None]},
    {"labels": ["body"] * 3, "probabilities": [{"body": -1}, None, None]},
    {"labels": ["body"] * 3, "object": 5},
])
def test_label_data_that_does_not_fit_is_refused(data) -> None:
    with pytest.raises(LabelError):
        parse_label_data(data, 3)


def test_probabilities_are_scaled_and_absent_evidence_stays_absent() -> None:
    checked = check_probabilities([{"body": 1, "clothing": 3}, None, {"body": 0}, {}], 4)
    assert checked == [{"body": 0.25, "clothing": 0.75}, None, None, None]
    assert labels_from_probabilities(checked) == ["clothing", "unknown", "unknown", "unknown"]
    assert labels_from_probabilities([{"body": 0.5, "clothing": 0.5}]) == ["unknown"]
    only = parse_label_data({"probabilities": [{"clothing": 2}, None, {"body": 1}]}, 3)
    assert only["labels"] == ["clothing", "unknown", "body"]


def test_label_file_errors_name_the_file(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    with pytest.raises(LabelError, match="labels.json"):
        load_label_file(path, 3)
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(LabelError, match="labels.json"):
        load_label_file(path, 3)


def test_iou_and_counts() -> None:
    truth = ["body", "body", "clothing", "clothing"]
    predicted = ["body", "clothing", "clothing", "clothing"]
    found = label_iou(predicted, truth)
    assert found["body"] == pytest.approx(1 / 2)
    assert found["clothing"] == pytest.approx(2 / 3)
    assert found["accessory"] is None
    weighted = label_iou(predicted, truth, [1.0, 3.0, 1.0, 1.0])
    assert weighted["body"] == pytest.approx(1 / 4)
    counts = label_counts(predicted, [1.0, 3.0, 1.0, 1.0])
    assert counts["clothing"] == {"face_count": 3, "area_ratio": pytest.approx(5 / 6, abs=1e-6)}
    assert counts["unknown"] == {"face_count": 0, "area_ratio": 0.0}


# --- boundary -----------------------------------------------------------------

def test_a_straight_boundary_is_not_irregular_and_a_staircase_is() -> None:
    mesh = grid(8, 4, triangles=False)
    graph = graph_of(mesh)
    straight = ["clothing" if y >= 2 else "body" for _, y in mesh["where"]]
    found = boundary_metrics(graph, straight)
    assert found["irregularity"] == 0.0
    assert (found["edge_count"], found["open_chain_count"], found["loop_count"]) == (8, 1, 0)
    assert found["end_point_count"] == 2 and found["branch_point_count"] == 0
    assert found["length"] == pytest.approx(8.0)
    stairs = ["clothing" if y >= 2 + x % 2 else "body" for x, y in mesh["where"]]
    stepped = boundary_metrics(graph, stairs)
    assert stepped["irregularity"] == pytest.approx(90.0)
    assert stepped["edge_count"] == 15
    assert irregularity_change(stepped, found) == -1.0
    assert irregularity_change(found, stepped) is None   # nothing to compare a change with


def test_zigzag_along_equilateral_triangles_scores_120() -> None:
    height = math.sqrt(3) / 2
    positions = [(float(x), 0.0, 0.0) for x in range(7)] \
        + [(x + 0.5, height, 0.0) for x in range(6)]
    up = [(x, x + 1, 7 + x) for x in range(6)]
    down = [(x + 1, 8 + x, 7 + x) for x in range(5)]
    graph = build_face_graph(positions, up + down)
    found = boundary_metrics(graph, ["body"] * 6 + ["clothing"] * 5)
    assert found["irregularity"] == pytest.approx(120.0)
    assert found["edge_count"] == 10


def test_a_closed_boundary_is_a_loop_and_a_circle_turns_little() -> None:
    mesh = tube(jitter=0.0)
    graph = graph_of(mesh)
    shirt = ["clothing" if spot and spot[0] >= 12 else "body" for spot in mesh["where"]]
    found = boundary_metrics(graph, shirt)
    assert (found["loop_count"], found["open_chain_count"], found["edge_count"]) == (1, 0, 24)
    assert found["irregularity"] == pytest.approx(360 / 24)


def test_chains_end_where_the_boundary_branches() -> None:
    chains, loops = boundary_chains([(0, 1), (1, 2), (1, 3), (4, 5), (5, 6), (6, 4)])
    assert sorted(map(sorted, chains)) == [[0, 1], [1, 2], [1, 3]]
    assert [sorted(loop) for loop in loops] == [[4, 5, 6]]
    graph = graph_of(grid(2, 2, triangles=False))
    found = boundary_metrics(graph, ["body", "clothing", "accessory", "body"])
    assert found["branch_point_count"] == 1
    assert found["edges_by_label_pair"] == {"accessory|body": 2, "body|clothing": 2}


# --- refinement ---------------------------------------------------------------

def test_minimum_cut_of_a_small_network() -> None:
    # Node 0 leans to the source, node 1 to the sink; parting them costs 1.
    assert minimum_cut(2, [5.0, 1.0], [1.0, 5.0], [(0, 1, 1.0, 1.0)]) == [False, True]
    # With an expensive link both go the way that costs least: the sink side.
    assert minimum_cut(2, [5.0, 1.0], [1.0, 6.0], [(0, 1, 9.0, 9.0)]) == [True, True]
    assert minimum_cut(3, [0.0] * 3, [0.0] * 3, []) == [True, True, True]


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_a_ragged_labelling_is_made_half_as_irregular(seed: int) -> None:
    mesh = tube()
    graph = graph_of(mesh)
    given = ragged(mesh, seed=seed)
    result = segment_mesh(graph, given)
    record, boundary = result["refinement"], result["boundary"]
    assert record["status"] == "refined" and record["error"] is None
    assert record["energy_after"] < record["energy_before"]
    # The targets of issue #13: half the irregularity, IoU of at least 0.9.
    assert boundary["irregularity_change"] <= -0.5
    after = label_iou(result["labels"], mesh["truth"], graph.areas)
    before = label_iou(given, mesh["truth"], graph.areas)
    assert after["clothing"] >= 0.9 and after["body"] >= 0.9
    assert after["clothing"] > before["clothing"] and after["body"] > before["body"]
    assert boundary["after"]["edge_count"] < boundary["before"]["edge_count"]
    assert result["review_reasons"] == []
    # What changed is counted against the labels that were given.
    changed = sum(1 for old, new in zip(given, result["labels"], strict=True)
                  if old != "unknown" and old != new)
    assert record["changed_face_count"] == changed
    assert record["changed_face_ratio"] == pytest.approx(changed / graph.face_count, abs=1e-6)


def test_stray_faces_go_and_thin_or_separate_things_stay() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    result = segment_mesh(graph, ragged(mesh))
    labels = result["labels"]
    for face, spot in enumerate(mesh["where"]):
        if spot in NOISE or spot in UNKNOWN_PATCH:
            assert labels[face] == mesh["truth"][face], spot
    # The strap is one quad wide and the accessory a piece of its own.
    assert all(labels[face] == "clothing" for face in strap_faces(mesh))
    assert [labels[face] for face, spot in enumerate(mesh["where"]) if spot is None] \
        == ["accessory"] * 8
    assert result["refinement"]["inferred_face_count"] == 6
    assert result["refinement"]["islands_removed"] >= len(NOISE)
    assert result["label_counts"]["after"]["unknown"]["face_count"] == 0


def test_without_the_guard_the_solver_erases_the_strap() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    given = ragged(mesh)
    kept = refine_labels(graph, given)
    lost = refine_labels(graph, given, parameters=RefinementParameters(protect_thin_regions=False))
    strap = strap_faces(mesh)
    assert all(kept["labels"][face] == "clothing" for face in strap)
    assert kept["refinement"]["thin_region_faces_restored"] == len(strap)
    assert not any(lost["labels"][face] == "clothing" for face in strap)
    # Keeping the strap costs energy; it is kept all the same.
    assert kept["refinement"]["energy_after"] > lost["refinement"]["energy_after"]


def test_a_long_narrow_end_is_not_shaved_off_and_a_tooth_is() -> None:
    mesh = grid(12, 9)
    graph = graph_of(mesh)
    # A sheet whose lower third is clothing, with a tab one square wide hanging
    # six squares up from it, and one tooth on the edge.
    labels = []
    for face, (x, y) in enumerate(mesh["where"]):
        tab = x == 3 and y < 9
        tooth = (x, y) == (8, 3) and face % 2 == 0
        labels.append("clothing" if y < 3 or tab or tooth else "body")
    tab_faces = [face for face, (x, y) in enumerate(mesh["where"]) if x == 3 and y >= 3]
    tooth_face = next(face for face, (x, y) in enumerate(mesh["where"])
                      if (x, y) == (8, 3) and face % 2 == 0)
    result = refine_labels(graph, labels)
    assert all(result["labels"][face] == "clothing" for face in tab_faces)
    assert result["labels"][tooth_face] == "body"
    assert result["refinement"]["thin_region_faces_restored"] > 0


def test_a_clean_labelling_is_left_alone() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    result = segment_mesh(graph, mesh["truth"])
    assert result["labels"] == mesh["truth"]
    assert result["refinement"]["status"] == "unchanged"
    assert result["refinement"]["changed_face_count"] == 0
    assert result["boundary"]["irregularity_change"] == 0.0
    assert result["review_reasons"] == []
    assert result["components"]["after"] == {
        "component_count": 2, "pure_component_count": 1, "mixed_component_count": 1,
        "mixed_area_ratio": pytest.approx(0.995, abs=0.001), "separable_without_cutting": False}


def test_pieces_with_one_label_each_can_be_separated_without_cutting() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    labels = ["accessory" if spot is None else "body" for spot in mesh["where"]]
    assert component_purity(graph, labels)["separable_without_cutting"]
    result = segment_mesh(graph, labels)
    assert result["labels"] == labels and result["review_reasons"] == []
    assert result["boundary"]["after"]["edge_count"] == 0
    assert result["boundary"]["after"]["irregularity"] is None


def test_solver_none_only_measures() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    given = ragged(mesh)
    result = segment_mesh(graph, given, parameters=RefinementParameters(solver="none"))
    assert result["labels"] == given
    assert result["refinement"]["status"] == "unchanged"
    assert result["boundary"]["before"] == result["boundary"]["after"]
    assert result["review_reasons"] == []   # six unknown faces are under the limit


def test_a_failing_solver_leaves_the_labels_and_asks_for_review(monkeypatch) -> None:
    mesh = tube()
    graph = graph_of(mesh)
    given = ragged(mesh)

    def broken(*args, **kwargs):
        raise MemoryError("out of memory")

    monkeypatch.setattr(refinement, "graph_cut", broken)
    result = segment_mesh(graph, given)
    assert result["labels"] == given
    assert result["refinement"]["status"] == "kept_original"
    assert "MemoryError" in result["refinement"]["error"]
    assert result["refinement"]["changed_face_count"] == 0
    assert "optimization_failed" in result["review_reasons"]


def test_a_solver_that_raises_the_energy_is_not_believed(monkeypatch) -> None:
    mesh = grid(6, 6)
    graph = graph_of(mesh)
    given = ["clothing" if y >= 3 else "body" for _, y in mesh["where"]]

    def worse(graph, assignment, *args, **kwargs):
        for face in range(0, graph.face_count, 2):   # stripes: far more boundary
            assignment[face] = 1 - assignment[face]
        return graph.face_count // 2

    monkeypatch.setattr(refinement, "graph_cut", worse)
    monkeypatch.setattr(refinement, "thin_regions_lost", lambda *args: [])
    result = refine_labels(graph, given, parameters=RefinementParameters(max_shift=9))
    assert result["labels"] == given
    assert result["refinement"]["status"] == "kept_original"
    assert "raised the energy" in result["refinement"]["error"]


def test_nothing_labelled_and_unlabelled_pieces_need_review() -> None:
    mesh = tube()
    graph = graph_of(mesh)
    nothing = segment_mesh(graph, ["unknown"] * graph.face_count)
    assert nothing["refinement"]["status"] == "no_labels"
    assert set(nothing["review_reasons"]) == {"no_labelled_faces", "unknown_area_too_large"}
    # The accessory touches nothing labelled, so nothing can be inferred for it.
    labels = ["unknown" if spot is None else truth
              for spot, truth in zip(mesh["where"], mesh["truth"], strict=True)]
    filled, inferred = fill_unknown(graph, labels)
    assert inferred == [] and filled == labels
    result = segment_mesh(graph, labels, thresholds=ReviewThresholds(max_unknown_area_ratio=0.001))
    assert result["label_counts"]["after"]["unknown"]["face_count"] == 8
    assert result["review_reasons"] == ["unknown_area_too_large"]
    assert segment_mesh(graph, labels)["review_reasons"] == []   # 0.5 % is under the default


def test_much_inferred_or_much_changed_needs_review() -> None:
    mesh = grid(10, 10)
    graph = graph_of(mesh)
    half_known = ["unknown" if x >= 5 else ("clothing" if y >= 5 else "body")
                  for x, y in mesh["where"]]
    result = segment_mesh(graph, half_known)
    assert result["refinement"]["inferred_face_count"] == 100
    assert "too_much_inferred_without_evidence" in result["review_reasons"]
    assert result["label_counts"]["after"]["unknown"]["face_count"] == 0
    changed = segment_mesh(graph, ["clothing" if y >= 5 else "body" for _, y in mesh["where"]],
                           thresholds=ReviewThresholds(max_changed_area_ratio=0.0))
    assert changed["review_reasons"] == []   # a straight edge gives nothing to change


def test_material_and_crease_make_a_boundary_cheaper_there() -> None:
    mesh = grid(4, 2, triangles=False)
    graph = graph_of(mesh)
    materials = [0 if x < 2 else 1 for x, _ in mesh["where"]]
    plain = pair_weights(graph, None, None, RefinementParameters())
    aware = pair_weights(graph, materials, None, RefinementParameters())
    for link, before, after in zip(graph.links, plain, aware, strict=True):
        crosses = materials[link.first] != materials[link.second]
        assert after == pytest.approx(before * (0.5 if crosses else 1.0))
    positions = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 0, 1), (1, 1, 1),
                 (-1, 0, 0), (-1, 1, 0)]
    folded = build_face_graph(positions, [(0, 1, 2, 3), (1, 4, 5, 2), (6, 0, 3, 7)])
    weights = dict(zip([round(link.dihedral) for link in folded.links],
                       pair_weights(folded, None, None, RefinementParameters()), strict=True))
    assert weights[90] < weights[0]


def test_probabilities_steer_the_boundary_and_sure_faces_are_not_changed() -> None:
    mesh = grid(8, 8)
    graph = graph_of(mesh)
    truth = ["clothing" if y >= 4 else "body" for _, y in mesh["where"]]
    probabilities = []
    for face, (x, y) in enumerate(mesh["where"]):
        if (x, y) == (6, 1):
            probabilities.append(None)                      # nothing seen of this face
        elif (x, y) == (2, 6) and face % 2 == 0:
            probabilities.append({"body": 0.99, "clothing": 0.01})   # a sure hole in the shirt
        elif (x, y) == (5, 6) and face % 2 == 0:
            probabilities.append({"body": 0.6, "clothing": 0.4})     # a doubtful one
        else:
            chance = 0.9 if y >= 4 else 0.1
            probabilities.append({"body": 1 - chance, "clothing": chance})
    given = labels_from_probabilities(probabilities)
    result = segment_mesh(graph, given, probabilities)
    sure = next(face for face, (x, y) in enumerate(mesh["where"])
                if (x, y) == (2, 6) and face % 2 == 0)
    doubtful = next(face for face, (x, y) in enumerate(mesh["where"])
                    if (x, y) == (5, 6) and face % 2 == 0)
    assert result["labels"][sure] == "body"
    assert result["labels"][doubtful] == "clothing"
    assert result["refinement"]["protected_face_count"] == 1
    assert result["refinement"]["inferred_face_count"] == 2
    wrong = [face for face in range(graph.face_count)
             if result["labels"][face] != truth[face] and face != sure]
    assert wrong == []


def test_three_labels_on_one_surface() -> None:
    mesh = grid(9, 9)
    graph = graph_of(mesh)
    truth = [("body", "clothing", "accessory")[y // 3] for _, y in mesh["where"]]
    given = list(truth)
    for face, (x, y) in enumerate(mesh["where"]):
        if (x, y) in ((1, 2), (4, 3), (6, 5), (2, 6)) and face % 2 == 0:
            given[face] = truth[face + 2 * 9 * (1 if y in (2, 5) else -1)]
    assert given != truth
    result = segment_mesh(graph, given)
    assert result["labels"] == truth
    assert result["refinement"]["energy_after"] < result["refinement"]["energy_before"]
    assert set(result["boundary"]["after"]["edges_by_label_pair"]) == {
        "accessory|clothing", "body|clothing"}


def test_too_few_faces_to_smooth_is_not_an_error() -> None:
    mesh = grid(2, 1, triangles=False)
    graph = graph_of(mesh)
    result = segment_mesh(graph, ["body", "clothing"])
    assert result["labels"] == ["body", "clothing"]
    assert result["boundary"]["after"]["edge_count"] == 1
    assert result["boundary"]["after"]["irregularity"] is None
    single = segment_mesh(graph_of(grid(1, 1, triangles=False)), ["clothing"])
    assert single["labels"] == ["clothing"] and single["review_reasons"] == []


def test_parameters_are_checked() -> None:
    assert RefinementParameters().problems() == []
    for wrong in ({"solver": "magic"}, {"smoothness": -1.0}, {"label_confidence": 1.0},
                  {"boundary_confidence": 0.2}, {"dihedral_scale": 0.0},
                  {"material_boundary_factor": 0.0}, {"max_shift": -1},
                  {"max_island_area_ratio": 2.0}, {"max_protrusion_ratio": 0.0}):
        assert RefinementParameters(**wrong).problems(), wrong
    with pytest.raises(ValueError):
        refine_labels(graph_of(grid(2, 2)), ["body"] * 8, parameters=RefinementParameters(
            solver="magic"))


# --- command line, as far as it goes without Blender ---------------------------

def test_vertex_group_arguments() -> None:
    assert vertex_group_labels(["Cloth=clothing", "a=b=body"]) == {"Cloth": "clothing",
                                                                 "a=b": "body"}
    for wrong in (["Cloth"], ["=clothing"], ["Cloth=shoe"], ["Cloth=body", "Cloth=clothing"]):
        with pytest.raises(ValueError):
            vertex_group_labels(wrong)


def test_the_object_must_be_told_apart() -> None:
    objects = [{"name": "A", "group_labels": None}, {"name": "B", "group_labels": {"labels": []}}]
    assert choose_object(objects, "A", None, {})["name"] == "A"
    assert choose_object(objects, None, "B", {})["name"] == "B"
    assert choose_object(objects, "A", "B", {})["name"] == "A"       # the command line wins
    assert choose_object(objects, None, None, {"g": "body"})["name"] == "B"
    assert choose_object(objects[:1], None, None, {})["name"] == "A"
    with pytest.raises(ValueError, match="--object"):
        choose_object(objects, None, None, {})
    with pytest.raises(ValueError, match="No mesh object named C"):
        choose_object(objects, "C", None, {})
    with pytest.raises(ValueError, match="vertex group"):
        choose_object(objects[:1], None, None, {"g": "body"})


def test_bad_input_is_refused_before_blender_is_needed(tmp_path: Path, capsys) -> None:
    source = tmp_path / "mesh.blend"
    source.write_bytes(b"not read")
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"labels": []}), encoding="utf-8")
    root = ["--output-root", str(tmp_path / "out"), "--blender", str(tmp_path / "missing.exe")]
    assert main([str(tmp_path / "nothing.fbx"), *root]) == 2
    assert main([str(labels), *root]) == 2                                  # not a mesh format
    assert main([str(source), "--vertex-group", "Cloth", *root]) == 2
    assert main([str(source), "--vertex-group", "Cloth=clothing", "--labels", str(labels),
                 *root]) == 2
    assert main([str(source), "--labels", str(tmp_path / "none.json"), *root]) == 2
    assert main([str(source), "--smoothness", "-1", *root]) == 2
    assert main([str(source), *root]) == 2                                  # no Blender there
    assert not (tmp_path / "out").exists()
    assert "error:" in capsys.readouterr().err


def test_faces_held_unknown_are_neither_filled_nor_filled_across() -> None:
    graph = graph_of(grid(6, 1, triangles=False))   # six quads in a row
    labels = ["body", "unknown", "unknown", "unknown", "unknown", "clothing"]
    held = [False, False, True, True, False, False]
    refined = refinement.refine_labels(graph, labels, held=held)["labels"]
    assert refined[2:4] == ["unknown", "unknown"]
    assert refined[1] == "body" and refined[4] == "clothing"
    with pytest.raises(ValueError, match="Only unknown faces"):
        refinement.refine_labels(graph, labels, held=[True] + [False] * 5)
