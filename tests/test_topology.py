from __future__ import annotations

from modularcharacter.core.inspection.topology import (
    polygon_edges,
    same_indexed_mesh,
    topology_stats,
    weld_by_position,
    welded_topology_stats,
)

CUBE_CORNERS = [
    (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
    (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
]
CUBE_FACES = [
    (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
    (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7),
]


def split_cube() -> tuple[list[tuple[int, ...]], list[tuple[int, int, int]]]:
    """The cube as glTF stores it: every face owns its four vertices."""
    faces, positions = [], []
    for face in CUBE_FACES:
        start = len(positions)
        positions.extend(CUBE_CORNERS[index] for index in face)
        faces.append(tuple(range(start, start + 4)))
    return faces, positions


def test_polygon_edges_are_undirected_and_closed() -> None:
    assert sorted(polygon_edges((2, 0, 1))) == [(0, 1), (0, 2), (1, 2)]


def test_polygon_edges_skip_collapsed_edges() -> None:
    assert sorted(polygon_edges((0, 0, 1, 2))) == [(0, 1), (0, 2), (1, 2)]


def test_no_polygons() -> None:
    assert topology_stats([]) == {
        "connected_component_count": 0,
        "boundary_edge_count": 0,
        "non_manifold_edge_count": 0,
    }


def test_closed_cube_is_one_island_without_boundary() -> None:
    assert topology_stats(CUBE_FACES) == {
        "connected_component_count": 1,
        "boundary_edge_count": 0,
        "non_manifold_edge_count": 0,
    }


def test_single_quad_has_four_boundary_edges() -> None:
    stats = topology_stats([(0, 1, 2, 3)])
    assert stats["connected_component_count"] == 1
    assert stats["boundary_edge_count"] == 4


def test_polygons_sharing_only_a_vertex_are_separate_islands() -> None:
    stats = topology_stats([(0, 1, 2), (2, 3, 4)])
    assert stats["connected_component_count"] == 2
    assert stats["boundary_edge_count"] == 6


def test_edge_shared_by_three_polygons_is_non_manifold() -> None:
    stats = topology_stats([(0, 1, 2), (0, 1, 3), (0, 1, 4)])
    assert stats["connected_component_count"] == 1
    assert stats["non_manifold_edge_count"] == 1
    assert stats["boundary_edge_count"] == 6


def test_islands_merge_through_a_chain_in_any_order() -> None:
    strip = [(0, 1, 5, 4), (2, 3, 7, 6), (1, 2, 6, 5)]
    assert topology_stats(strip)["connected_component_count"] == 1


def test_split_cube_looks_like_six_islands_until_welded() -> None:
    faces, positions = split_cube()
    raw = topology_stats(faces)
    assert raw["connected_component_count"] == 6
    assert raw["boundary_edge_count"] == 24

    welded = welded_topology_stats(faces, positions, 1e-5)
    assert welded == {
        "tolerance": 1e-5,
        "vertex_count": 8,
        "connected_component_count": 1,
        "boundary_edge_count": 0,
        "non_manifold_edge_count": 0,
    }


def test_weld_merges_equal_positions_only() -> None:
    positions = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.5)]
    assert weld_by_position(positions, 1e-5) == [0, 1, 0, 2]


def test_weld_tolerance_controls_merging() -> None:
    positions = [(0.0, 0.0, 0.0), (0.001, 0.0, 0.0)]
    assert weld_by_position(positions, 1e-5) == [0, 1]
    assert weld_by_position(positions, 0.01) == [0, 0]


def test_zero_tolerance_merges_exact_matches() -> None:
    positions = [(0.5, 0.5, 0.5), (0.5, 0.5, 0.5), (0.5, 0.5, 0.5000001)]
    assert weld_by_position(positions, 0.0) == [0, 0, 1]


def test_rounding_across_a_grid_line_does_not_make_another_mesh() -> None:
    """Two vertices weld or not by which side of a grid line a file's rounding puts them."""
    triangles = [(0, 1, 2), (3, 1, 0)]
    before = [(0.0000149, 0, 0), (1, 0, 0), (0, 1, 0), (0.0000060, 0, 0)]
    after = [(0.0000151, 0, 0), (1, 0, 0), (0, 1, 0), (0.0000060, 0, 0)]
    assert len(set(weld_by_position(before, 1e-5))) != len(set(weld_by_position(after, 1e-5)))
    assert same_indexed_mesh(before, triangles, after, triangles, 1e-5)
    assert same_indexed_mesh(before, triangles, after, [(1, 0, 3), (1, 2, 0)], 1e-5)


def test_a_changed_mesh_is_not_the_same() -> None:
    triangles = [(0, 1, 2)]
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    assert not same_indexed_mesh(points, triangles, points, [(0, 2, 1)], 1e-5)  # flipped
    assert not same_indexed_mesh(points, triangles, points, [], 1e-5)
    assert not same_indexed_mesh(points, triangles, [*points, (0, 0, 1)], triangles, 1e-5)
    assert not same_indexed_mesh(points, triangles, [(0, 0, 2e-5), *points[1:]], triangles, 1e-5)
