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


def test_closed_tetrahedron_has_manifold_edge_incidence_and_consistent_winding() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    faces = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)]
    result = validate_triangle_topology(4, faces)
    assert result["status"] == "candidate"
    assert result["boundary_edge_count"] == 0
    assert result["non_manifold_edges"] == []
    assert result["inconsistent_winding_edges"] == []


def test_open_surface_reports_boundary_edges_without_rejecting_by_default() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    result = validate_triangle_topology(3, [(0, 1, 2)])
    assert result["status"] == "candidate"
    assert result["boundary_edge_count"] == 3


def test_boundary_edges_can_be_made_review_blocking() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    result = validate_triangle_topology(
        3, [(0, 1, 2)], allow_boundary_edges=False,
    )
    assert result["status"] == "needs_review"
    assert "boundary_edges_not_allowed" in result["review_reasons"]


def test_three_faces_sharing_an_edge_are_non_manifold() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    result = validate_triangle_topology(
        5, [(0, 1, 2), (1, 0, 3), (0, 1, 4)],
    )
    assert result["status"] == "needs_review"
    assert result["non_manifold_edges"] == [{
        "edge": [0, 1], "face_indices": [0, 1, 2], "face_use_count": 3,
    }]
    assert "edge_used_by_more_than_two_faces" in result["review_reasons"]


def test_adjacent_faces_with_same_shared_edge_direction_need_review() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    result = validate_triangle_topology(4, [(0, 1, 2), (0, 1, 3)])
    assert result["status"] == "needs_review"
    assert result["inconsistent_winding_edges"] == [{
        "edge": [0, 1], "face_indices": [0, 1],
    }]


def test_topology_validation_rejects_duplicate_faces_and_reports_isolated_vertices() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    with pytest.raises(ValueError, match="duplicate triangle"):
        validate_triangle_topology(3, [(0, 1, 2), (2, 1, 0)])
    result = validate_triangle_topology(4, [(0, 1, 2)])
    assert result["status"] == "needs_review"
    assert result["isolated_vertex_indices"] == [3]


def test_topology_validation_rejects_invalid_face_indices() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_triangle_topology

    with pytest.raises(ValueError, match="out-of-range"):
        validate_triangle_topology(3, [(0, 1, 3)])
    with pytest.raises(ValueError, match="repeated"):
        validate_triangle_topology(3, [(0, 1, 1)])


def test_vertex_links_accept_closed_tetrahedron_and_open_single_triangle() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_vertex_links

    closed = validate_vertex_links(
        4, [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
    )
    assert closed["status"] == "candidate"
    assert {item["link_type"] for item in closed["vertex_link_summaries"]} == {"cycle"}

    open_surface = validate_vertex_links(3, [(0, 1, 2)])
    assert open_surface["status"] == "candidate"
    assert {item["link_type"] for item in open_surface["vertex_link_summaries"]} == {"path"}


def test_vertex_links_detect_bow_tie_vertex_with_disconnected_fans() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_vertex_links

    result = validate_vertex_links(
        5, [(0, 1, 2), (0, 3, 4)],
    )
    assert result["status"] == "needs_review"
    assert result["invalid_vertex_links"][0]["vertex_index"] == 0
    assert "disconnected_vertex_link" in result["invalid_vertex_links"][0]["reasons"]
    assert "invalid_vertex_links" in result["review_reasons"]


def test_vertex_links_detect_branching_neighbourhood() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_vertex_links

    result = validate_vertex_links(
        5, [(0, 1, 2), (0, 2, 3), (0, 3, 1), (0, 1, 4)],
    )
    assert result["status"] == "needs_review"
    assert result["invalid_vertex_links"]


def test_vertex_link_validation_rejects_bad_indices_and_isolated_vertices() -> None:
    from modularcharacter.core.body_region_geometry_validation import validate_vertex_links

    with pytest.raises(ValueError, match="out-of-range"):
        validate_vertex_links(3, [(0, 1, 3)])
    result = validate_vertex_links(4, [(0, 1, 2)])
    assert result["status"] == "needs_review"
    assert result["isolated_vertex_indices"] == [3]
