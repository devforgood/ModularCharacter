"""The arithmetic of `weight_transfer`, on numbers worked out by hand. Run in Blender by
test_blender_convert.py, because numpy comes with Blender only."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modularcharacter.adapters.blender.weight_transfer import (  # noqa: E402
    Match,
    barycentric,
    blend,
    on_rim,
    rigid_pieces,
    spread,
)


def close(found, wanted) -> bool:
    return numpy.allclose(found, wanted, rtol=0, atol=1e-9)


TRIANGLE = numpy.array([[0.0, 0, 0], [1, 0, 0], [0, 1, 0]])


def test_shares_in_a_triangle() -> None:
    points = numpy.array([[0.25, 0.25, 0], [0.5, 0.5, 0], [0, 0, 0], [0.9, 0, 0]])
    corners = numpy.stack([TRIANGLE] * 3 + [numpy.array([[0.0, 0, 0], [1, 0, 0], [2, 0, 0]])])
    assert close(barycentric(points, corners), numpy.array(
        [[0.5, 0.25, 0.25], [0, 0.5, 0.5], [1, 0, 0], [0, 1, 0]]))      # the last has no area


def match(*shares: list[float]) -> Match:
    count = len(shares)
    return Match(numpy.zeros(count, int), numpy.array(shares, float), numpy.zeros(count),
                 numpy.zeros(count, bool))


def test_weights_are_blended_cut_and_sum_to_one() -> None:
    table = numpy.array([[0.6, 0.4, 0.0], [0.0, 0.5, 0.5], [0.0, 0.0, 0.0]])
    mixed = blend(table, [(0, 1, 2)], match([0.5, 0.5, 0], [0, 0, 1]), 2, 0.0)
    assert mixed.bones[0].tolist() == [1, 0]        # 0.45, 0.3; 0.25 goes
    assert close(mixed.values[0], [0.6, 0.4])
    assert mixed.counts.tolist() == [3, 0] and close(mixed.over[0], 0.25)
    assert mixed.values[1].tolist() == [0.0, 0.0]   # a place without weights gives none
    small = blend(table, [(0, 1, 2)], match([0.98, 0.02, 0]), 3, 0.02)
    assert small.small_count == 1 and close(small.small[0], 0.01)
    assert close(small.values[0].sum(), 1.0) and small.values[0][2] == 0.0


def test_a_place_on_an_open_edge_is_on_the_rim() -> None:
    welded, rim = numpy.arange(3), [(0, 1)]
    places = match([0.5, 0.5, 0], [0.5, 0, 0.5], [1, 0, 0], [0, 0, 1], [0.3, 0.3, 0.4])
    assert on_rim(places, [(0, 1, 2)], welded, rim).tolist() == [True, False, True, False, False]
    assert not on_rim(places, [(0, 1, 2)], welded, []).any()


def test_a_piece_on_one_bone_that_bends_is_counted() -> None:
    before = numpy.array([[1.0, 0.0]] * 6 + [[0.5, 0.5]] * 3)
    edges = numpy.array([(0, 1), (1, 2), (3, 4), (4, 5), (6, 7), (7, 8)])
    after = SimpleNamespace(
        bones=numpy.array([[0, 1]] * 9),
        values=numpy.array([[0.7, 0.3]] * 3 + [[1.0, 0.0], [1.0, 0.0], [0.9, 0.1]]
                           + [[1.0, 0.0]] * 3))
    found, bent = rigid_pieces(before, after, edges, numpy.arange(9))
    assert found == {"count": 2, "bending": 1, "bending_vertices": 3}
    assert bent.tolist() == [False] * 3 + [True] * 3 + [False] * 3


def test_the_distribution_of_distances() -> None:
    found = spread(numpy.array([0.0, 0.01, 0.03, 0.06]), numpy.array([1, 0, 0, 0], bool),
                   (0.02, 0.05))
    assert found["median"] == 0.02 and found["largest"] == 0.06
    assert [mark["count"] for mark in found["beyond"]] == [2, 1]
    assert found["inside"] == {"count": 1, "share": 0.25}


if __name__ == "__main__":
    for name, check in list(globals().items()):
        if name.startswith("test_"):
            check()
            print("OK", name)
