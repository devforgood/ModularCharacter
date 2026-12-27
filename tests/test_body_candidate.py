"""Carrying an approved body candidate over to a part, without Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_candidate import (
    CandidateError, Surface, candidate_moves, matching_vertices, part_moves,
)

POINTS = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
TRIANGLES = [(0, 1, 2), (0, 2, 3)]
SOURCE = Surface(POINTS, [(0, 1, 2, 3)], TRIANGLES)
TOLERANCE = 1e-5


def moved(changes: dict[int, tuple]) -> Surface:
    return SOURCE._replace(points=[changes.get(i, p) for i, p in enumerate(POINTS)])


def test_a_part_with_split_and_reordered_vertices_gets_the_moves() -> None:
    # As GLB stores it: triangles, the diagonal's vertices twice, another order.
    part = Surface([POINTS[2], POINTS[0], POINTS[1], POINTS[3], POINTS[0], POINTS[2]],
                   [(1, 2, 0), (4, 5, 3)], [(1, 2, 0), (4, 5, 3)])
    matches = matching_vertices(part, SOURCE, TOLERANCE)
    moves = candidate_moves(SOURCE, moved({2: (1.0, 1.0, 0.5)}))
    assert part_moves(matches, moves, TOLERANCE) == [
        (0, 0, 0.5), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0.5)]


@pytest.mark.parametrize("part", [
    SOURCE._replace(points=[(x + 0.01, y, z) for x, y, z in POINTS]),           # elsewhere
    SOURCE._replace(polygons=[(0, 1, 2)], triangles=[(0, 1, 2)]),               # a face less
    SOURCE._replace(polygons=[(3, 2, 1, 0)], triangles=[(2, 1, 0), (3, 2, 0)]),  # turned over
])
def test_another_surface_is_not_a_match(part) -> None:
    assert matching_vertices(part, SOURCE, TOLERANCE) is None


@pytest.mark.parametrize("candidate, message", [
    (SOURCE._replace(points=[*POINTS, (2.0, 0.0, 0.0)]), "only moved vertices"),
    (SOURCE._replace(polygons=[(0, 1, 2), (0, 2, 3)]), "only moved vertices"),
    (moved({0: (float("nan"), 0.0, 0.0)}), "finite"),
])
def test_a_candidate_that_is_more_than_moved_vertices_is_refused(candidate, message) -> None:
    with pytest.raises(CandidateError, match=message):
        candidate_moves(SOURCE, candidate)


def test_vertices_of_one_place_have_to_move_together() -> None:
    split = [(0, 1, 2), (3, 4, 5)]
    source = Surface([*POINTS[:3], POINTS[0], POINTS[2], POINTS[3]], split, split)
    part = SOURCE._replace(polygons=TRIANGLES)
    matches = matching_vertices(part, source, TOLERANCE)
    lift = (0.0, 0.0, 0.5)
    still = (0.0, 0.0, 0.0)
    assert part_moves(matches, [lift, still, still, lift, still, still], TOLERANCE)[0] == lift
    with pytest.raises(CandidateError, match="apart"):
        part_moves(matches, [lift, still, still, still, still, still], TOLERANCE)
