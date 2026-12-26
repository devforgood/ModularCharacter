"""Synthetic geometry safety tests for proposed body-region deformation."""
import pytest

from modularcharacter.core.body_region_geometry_validation import (
    validate_boundary_displacement,
    validate_deformed_triangles,
)


def _triangle():
    return [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]


def test_unchanged_triangle_is_valid_candidate() -> None:
    vertices = _triangle()
    result = validate_deformed_triangles(vertices, vertices, [(0, 1, 2)])
    assert result["status"] == "candidate"
    assert result["orientation_changed_face_indices"] == []
    assert result["degenerate_derived_face_indices"] == []


def test_reversed_triangle_orientation_requires_review() -> None:
    source = _triangle()
    derived = [source[0], source[2], source[1]]
    result = validate_deformed_triangles(source, derived, [(0, 1, 2)])
    assert result["status"] == "needs_review"
    assert result["orientation_changed_face_indices"] == [0]
    assert "triangle_orientation_changed" in result["review_reasons"]


def test_collapsed_triangle_requires_review() -> None:
    source = _triangle()
    derived = [source[0], source[1], source[1]]
    result = validate_deformed_triangles(source, derived, [(0, 1, 2)])
    assert result["status"] == "needs_review"
    assert result["degenerate_derived_face_indices"] == [0]


def test_source_degenerate_triangle_is_reported() -> None:
    source = [(0, 0, 0), (1, 0, 0), (2, 0, 0)]
    result = validate_deformed_triangles(source, source, [(0, 1, 2)])
    assert result["status"] == "needs_review"
    assert result["degenerate_source_face_indices"] == [0]


def test_triangle_validation_rejects_bad_topology_and_vertex_count() -> None:
    source = _triangle()
    with pytest.raises(ValueError, match="same non-zero"):
        validate_deformed_triangles(source, source[:2], [(0, 1, 2)])
    with pytest.raises(ValueError, match="out-of-range"):
        validate_deformed_triangles(source, source, [(0, 1, 3)])
    with pytest.raises(ValueError, match="repeated"):
        validate_deformed_triangles(source, source, [(0, 1, 1)])


def test_boundary_displacement_continuity_and_violation() -> None:
    source = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    smooth = [(0, 0, 0.01), (1, 0, 0.01), (0, 1, 0)]
    result = validate_boundary_displacement(
        source, smooth, [(0, 1)], max_endpoint_displacement_delta=1e-6,
    )
    assert result["status"] == "candidate"
    assert result["max_displacement_delta"] == pytest.approx(0.0)

    discontinuous = [(0, 0, 0.02), (1, 0, 0.0), (0, 1, 0)]
    result = validate_boundary_displacement(
        source, discontinuous, [(0, 1)], max_endpoint_displacement_delta=0.005,
    )
    assert result["status"] == "needs_review"
    assert result["violating_boundary_edge_indices"] == [0]


def test_boundary_validator_rejects_invalid_edges_and_non_finite_points() -> None:
    source = _triangle()
    with pytest.raises(ValueError, match="invalid vertex"):
        validate_boundary_displacement(source, source, [(0, 9)])
    with pytest.raises(ValueError, match="duplicate boundary edge"):
        validate_boundary_displacement(source, source, [(0, 1), (1, 0)])
    invalid = [source[0], source[1], (float("nan"), 0, 0)]
    with pytest.raises(ValueError, match="finite"):
        validate_boundary_displacement(source, invalid, [(0, 1)])
