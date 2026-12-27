"""Tests for deterministic bounded body-region displacement fields."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_region_deformation import (
    solve_bounded_region_displacement,
)


def _line():
    return (
        [(float(index), 0.0, 0.0) for index in range(5)],
        [0, 1, 2, 3, 4],
        [(0, 1), (1, 2), (2, 3), (3, 4)],
    )


def test_harmonic_field_is_bounded_and_keeps_protected_boundary_fixed() -> None:
    vertices, region, edges = _line()
    result = solve_bounded_region_displacement(
        vertices, region, edges, {2: (0.02, 0.0, 0.0)},
        protected_vertex_indices=[0, 4], max_displacement=0.03,
    )
    assert result["status"] == "candidate"
    assert result["vertices"][2] == pytest.approx([2.02, 0.0, 0.0])
    assert result["vertices"][0] == pytest.approx(vertices[0])
    assert result["vertices"][4] == pytest.approx(vertices[4])
    assert result["protected_boundary_max_displacement"] == 0.0
    assert result["max_displacement"] <= 0.03


def test_solver_is_deterministic_and_does_not_mutate_inputs() -> None:
    vertices, region, edges = _line()
    original = [point[:] for point in vertices]
    first = solve_bounded_region_displacement(vertices, region, edges, {1: (0, 0.01, 0)})
    second = solve_bounded_region_displacement(vertices, region, edges, {1: (0, 0.01, 0)})
    assert first == second
    assert vertices == original


def test_disconnected_component_without_anchor_fails_closed() -> None:
    with pytest.raises(ValueError, match="component requires an anchor"):
        solve_bounded_region_displacement(
            [(0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0)],
            [0, 1, 2, 3], [(0, 1), (2, 3)], {0: (0.01, 0, 0)},
        )


def test_missing_anchor_and_over_limit_anchor_are_rejected() -> None:
    vertices, region, edges = _line()
    with pytest.raises(ValueError, match="at least one"):
        solve_bounded_region_displacement(vertices, region, edges, {})
    with pytest.raises(ValueError, match="exceeds max_displacement"):
        solve_bounded_region_displacement(
            vertices, region, edges, {2: (0.1, 0, 0)}, max_displacement=0.05,
        )


def test_protected_anchor_and_out_of_region_edge_are_rejected() -> None:
    vertices, region, edges = _line()
    with pytest.raises(ValueError, match="protected"):
        solve_bounded_region_displacement(
            vertices, region, edges, {0: (0.01, 0, 0)}, protected_vertex_indices=[0],
        )
    with pytest.raises(ValueError, match="inside"):
        solve_bounded_region_displacement(
            vertices, region, edges + [(0, 8)], {2: (0.01, 0, 0)},
        )


def test_duplicate_indices_edges_and_non_finite_values_are_rejected() -> None:
    vertices, region, edges = _line()
    with pytest.raises(ValueError, match="duplicate vertex"):
        solve_bounded_region_displacement(vertices, [0, 1, 1], edges, {1: (0, 0, 0)})
    with pytest.raises(ValueError, match="duplicate adjacency edge"):
        solve_bounded_region_displacement(
            vertices, region, edges + [(1, 0)], {2: (0.01, 0, 0)},
        )
    with pytest.raises(ValueError, match="finite"):
        solve_bounded_region_displacement(
            vertices, region, edges, {2: (float("nan"), 0, 0)},
        )


def test_iteration_limit_returns_needs_review_not_approval() -> None:
    vertices, region, edges = _grid(6)
    result = solve_bounded_region_displacement(
        vertices, region, edges, {35: (0.02, 0, 0)},
        protected_vertex_indices=[0], max_iterations=1,
    )
    assert result["status"] == "needs_review"
    assert result["converged"] is False and result["iterations"] == 1
    assert result["max_displacement"] <= 0.05


def _grid(side: int):
    """A square sheet of side x side vertices, joined along its rows and columns."""
    vertices = [(float(x), float(y), 0.0) for y in range(side) for x in range(side)]
    edges = [(y * side + x, y * side + x + 1) for y in range(side) for x in range(side - 1)]
    edges += [(y * side + x, (y + 1) * side + x) for y in range(side - 1) for x in range(side)]
    return vertices, list(range(side * side)), edges


@pytest.mark.parametrize("side", [15, 30, 60])
def test_a_sheet_of_any_size_converges_to_the_known_field(side) -> None:
    """Held at one edge and moved at the other, a sheet follows in a straight line: the
    solution is known, and 900 vertices were already too many for plain averaging."""
    vertices, region, edges = _grid(side)
    last = side - 1
    result = solve_bounded_region_displacement(
        vertices, region, edges,
        {y * side + last: (0.0, 0.01, 0.03) for y in range(side)},
        protected_vertex_indices=[y * side for y in range(side)],
    )
    assert result["status"] == "candidate" and result["converged"] is True
    for y in range(side):
        for x in range(side):
            share = x / last
            assert result["vertices"][y * side + x] == pytest.approx(
                [x, y + 0.01 * share, 0.03 * share], abs=1e-7)


def test_one_moved_vertex_in_a_large_region_converges_within_its_bounds() -> None:
    vertices, region, edges = _grid(60)
    middle = 30 * 60 + 30
    result = solve_bounded_region_displacement(
        vertices, region, edges, {middle: (0.0, 0.0, 0.05)},
        protected_vertex_indices=[index for index in region
                                  if min(index % 60, index // 60) == 0
                                  or max(index % 60, index // 60) == 59],
    )
    assert result["status"] == "candidate"
    heights = [point[2] for point in result["vertices"]]
    assert min(heights) >= -1e-9 and max(heights) == heights[middle] == 0.05


def test_candidate_binding_matches_blender_adapter_payload_contract() -> None:
    from modularcharacter.core.body_region_deformation import bind_displacement_candidate

    vertices, region, edges = _line()
    field = solve_bounded_region_displacement(
        vertices, region, edges, {2: (0.01, 0, 0)},
        protected_vertex_indices=[0, 4],
    )
    bound = bind_displacement_candidate(
        field,
        asset_sha256="a" * 64,
        topology_sha256="b" * 64,
        expected_vertex_count=len(vertices),
    )
    assert bound["status"] == "candidate"
    assert bound["mesh_binding"] == {
        "asset_sha256": "a" * 64,
        "topology_sha256": "b" * 64,
        "vertex_count": 5,
    }
    assert bound["derived_vertices"] == field["vertices"]
    assert bound["protected_vertex_indices"] == [0, 4]
    assert "vertices" not in bound


@pytest.mark.parametrize("kwargs, message", [
    ({"asset_sha256": "bad"}, "asset_sha256"),
    ({"topology_sha256": "bad"}, "topology_sha256"),
    ({"expected_vertex_count": 6}, "vertex count"),
])
def test_candidate_binding_rejects_invalid_provenance_or_count(kwargs, message) -> None:
    from modularcharacter.core.body_region_deformation import bind_displacement_candidate

    vertices, region, edges = _line()
    field = solve_bounded_region_displacement(vertices, region, edges, {2: (0.01, 0, 0)})
    args = {
        "asset_sha256": "a" * 64,
        "topology_sha256": "b" * 64,
        "expected_vertex_count": len(vertices),
    }
    args.update(kwargs)
    with pytest.raises(ValueError, match=message):
        bind_displacement_candidate(field, **args)


def test_candidate_binding_rejects_unapproved_or_failed_status() -> None:
    from modularcharacter.core.body_region_deformation import bind_displacement_candidate

    with pytest.raises(ValueError, match="only candidate"):
        bind_displacement_candidate(
            {"status": "failed", "vertices": []},
            asset_sha256="a" * 64,
            topology_sha256="b" * 64,
            expected_vertex_count=1,
        )


@pytest.mark.parametrize("kwargs, message", [
    ({"max_displacement": True}, "max_displacement"),
    ({"max_displacement": float("nan")}, "max_displacement"),
    ({"max_displacement": "bad"}, "max_displacement"),
    ({"tolerance": False}, "tolerance"),
    ({"tolerance": float("inf")}, "tolerance"),
    ({"tolerance": "bad"}, "tolerance"),
])
def test_solver_rejects_invalid_numeric_controls(kwargs, message):
    vertices, region, edges = _line()
    with pytest.raises(ValueError, match=message):
        solve_bounded_region_displacement(
            vertices, region, edges, {2: (0.01, 0, 0)}, **kwargs
        )


@pytest.mark.parametrize("vertices, region, edges, anchors", [
    ("not vertices", [0], [], {0: (0.01, 0, 0)}),
    ([(0, 0, 0)], "0", [], {0: (0.01, 0, 0)}),
    ([(0, 0, 0)], [0], "bad edges", {0: (0.01, 0, 0)}),
    ([(0, 0, 0)], [0], [], None),
])
def test_solver_rejects_malformed_container_inputs(vertices, region, edges, anchors):
    with pytest.raises(ValueError):
        solve_bounded_region_displacement(vertices, region, edges, anchors)


@pytest.mark.parametrize("point", [
    (True, 0, 0),
    ("x", 0, 0),
    (0, 0),
])
def test_solver_rejects_invalid_coordinate_components(point):
    with pytest.raises(ValueError):
        solve_bounded_region_displacement(
            [point], [0], [], {0: (0.01, 0, 0)}
        )


def test_candidate_binding_validates_protected_indices():
    from modularcharacter.core.body_region_deformation import bind_displacement_candidate

    field = {"status": "candidate", "vertices": [(0, 0, 0)] * 5,
             "protected_vertex_indices": [True]}
    with pytest.raises(ValueError, match="protected_vertex_indices"):
        bind_displacement_candidate(
            field, asset_sha256="a" * 64, topology_sha256="b" * 64,
            expected_vertex_count=5,
        )
