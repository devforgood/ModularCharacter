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
    vertices, region, edges = _line()
    result = solve_bounded_region_displacement(
        vertices, region, edges, {2: (0.02, 0, 0)},
        protected_vertex_indices=[0, 4], tolerance=1e-15, max_iterations=1,
    )
    assert result["status"] == "needs_review"
    assert result["converged"] is False
