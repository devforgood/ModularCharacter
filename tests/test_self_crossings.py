"""What a change of shape added to a mesh's crossings with itself."""
from __future__ import annotations

from modularcharacter.core.validation.self_crossings import (
    compare_self_crossings,
    moved_as_one,
)

# Three triangles of three corners each; the last one is moved.
TRIANGLES = [(0, 1, 2), (3, 4, 5), (6, 7, 8)]
BEFORE = [(float(index), float(index % 2), float(index % 3)) for index in range(9)]
AFTER = [*BEFORE[:6], *((x, y + 0.5, z) for x, y, z in BEFORE[6:])]


def compare(before, after, *, points_after=AFTER, tolerance=1e-4):
    return compare_self_crossings(
        before, after, triangles=TRIANGLES, points_before=BEFORE, points_after=points_after,
        areas=[1.0, 2.0, 1.0], bones=["Arm", "Hip", None], tolerance=tolerance)


def test_moved_as_one_is_about_distances_and_not_places() -> None:
    turned = [(-y + 3.0, x, z) for x, y, z in BEFORE]
    assert moved_as_one(BEFORE, turned, range(9), 1e-9)
    assert moved_as_one(BEFORE, AFTER, range(6), 0.0)
    assert not moved_as_one(BEFORE, AFTER, range(9), 1e-4)


def test_only_what_was_added_is_told_and_located() -> None:
    found, faces = compare({(0, 1)}, {(0, 1), (0, 2), (1, 2)})
    assert found == {
        "pairs_before": 1, "pairs_after": 3, "added_pairs": 2, "touching_pairs": 0,
        "added_faces": 3, "added_area_share": 1.0,
        "added_at": [{"bones": [None, "Arm"], "pairs": 1}, {"bones": [None, "Hip"], "pairs": 1}]}
    assert faces == [0, 1, 2]


def test_a_crossing_that_went_away_is_no_addition() -> None:
    found, faces = compare({(0, 1), (0, 2)}, {(0, 1)})
    assert (found["pairs_before"], found["pairs_after"], found["added_pairs"]) == (2, 1, 0)
    assert faces == [] and found["added_at"] == []


def test_triangles_that_touch_and_did_not_move_to_each_other_are_not_added() -> None:
    """Rounding says of such a pair now this and now that."""
    found, faces = compare(set(), {(0, 1), (0, 2)})
    assert (found["added_pairs"], found["touching_pairs"]) == (1, 1)
    assert faces == [0, 2] and found["added_area_share"] == 0.5


def test_a_mesh_without_surface_has_no_share() -> None:
    found, faces = compare_self_crossings(
        set(), set(), triangles=[], points_before=[], points_after=[], areas=[], bones=[],
        tolerance=0.0)
    assert found["added_area_share"] == 0.0 and faces == []
