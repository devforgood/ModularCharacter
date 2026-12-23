"""Choosing more directions to look from, without Blender."""
from __future__ import annotations

import math

import pytest

from modularcharacter.core.segmentation.viewpoints import (
    choose_views, fibonacci_directions, observed_share,
)


def test_candidates_are_unit_vectors_spread_over_the_sphere() -> None:
    found = fibonacci_directions(48)
    assert len(found) == 48 == len(set(found)) and found == fibonacci_directions(48)
    assert all(math.hypot(*direction) == pytest.approx(1.0, abs=1e-5) for direction in found)
    # As many look down as up, and no two stand close together.
    assert sum(1 for direction in found if direction[2] > 0) == 24
    nearest = min(math.dist(a, b) for index, a in enumerate(found) for b in found[index + 1:])
    assert nearest > 0.3
    with pytest.raises(ValueError):
        fibonacci_directions(0)


def test_the_view_that_shows_most_of_what_is_unseen_is_added_first() -> None:
    areas = [1.0, 1.0, 2.0, 4.0, 1.0, 1.0]          # ten in all
    candidates = {"a": [0, 1, 2], "b": [2, 3], "c": [3, 4], "d": [0]}
    found = choose_views([0], candidates, areas, max_views=3, min_gain=0.05)
    # b shows 6 unseen, then a 1 (face 1; 0 and 2 are seen by now) and c 1: a by name.
    assert [entry["name"] for entry in found["added"]] == ["b", "a", "c"]
    assert [entry["gain"] for entry in found["added"]] == [0.6, 0.1, 0.1]
    assert found["seen_before"] == 0.1 and found["seen_after"] == 0.9
    assert found["stopped"] == "limit"
    # Face 5 is seen from nowhere and stays unseen however many views are allowed.
    assert choose_views([0], candidates, areas, 9, 0.05)["seen_after"] == 0.9


def test_choosing_stops_when_a_view_adds_too_little() -> None:
    areas = [1.0] * 100
    candidates = {"wide": range(0, 50), "narrow": range(50, 52), "nothing": range(0, 10)}
    found = choose_views([], candidates, areas, max_views=5, min_gain=0.05)
    assert [entry["name"] for entry in found["added"]] == ["wide"]
    assert found["stopped"] == "gain_below_minimum" and found["seen_after"] == 0.5
    assert choose_views([], candidates, areas, 0)["added"] == []
    assert choose_views([], {}, areas, 3)["stopped"] == "nothing_to_choose_from"
    all_taken = choose_views([], {"wide": range(0, 50)}, areas, 3, 0.0)
    assert all_taken["stopped"] == "nothing_to_choose_from" and len(all_taken["added"]) == 1
    with pytest.raises(ValueError):
        choose_views([], candidates, areas, -1)


def test_the_surface_seen_is_counted_by_area_and_by_pixels() -> None:
    areas = [1.0, 3.0, 4.0, 2.0]
    views = [{"name": "front", "visible": [[0, 9], [1, 3]]},
             {"name": "extra_01", "visible": [[1, 4], [2, 5]]}]
    assert observed_share(views, areas, 4) == 0.8
    assert observed_share(views, areas, 4, {"front"}) == 0.1     # face 1 in 3 pixels only
    assert observed_share(views, [0.0] * 4, 4) is None
