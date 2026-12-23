"""Filling a place with clean surface from elsewhere: the search for a donor on made-up
surfaces, and which regions are touched at all. No Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.texture_contamination import judge_repair, left_alone

numpy = pytest.importorskip("numpy")

from modularcharacter.adapters.blender import surface_clone as clone  # noqa: E402
from modularcharacter.adapters.blender.face_project import PADDING, pad  # noqa: E402

RED, SKIN, GOLD = (30.0, 40.0, 25.0), (60.0, 14.0, 16.0), (65.0, 15.0, 55.0)
SIDE = 60
COLUMN, ROW = (axis.ravel() for axis in numpy.meshgrid(numpy.arange(SIDE), numpy.arange(SIDE)))
UP = numpy.array([0.0, 0.0, 1.0])
SET = clone.CloneParameters()


def region(**change) -> dict:
    return {"id": 0, "type": "skin_on_clothing", "unsafe_to_repair": [], "area_ratio": 0.001,
            **change}


def test_only_small_certain_regions_are_repaired_unless_a_person_chooses() -> None:
    assert left_alone(region(), None) == []
    assert left_alone(region(), False) == ["not_chosen"]
    assert left_alone(region(type="ambiguous"), None) == ["ambiguous"]
    assert left_alone(region(type="ambiguous"), True) == []
    # What would change another place, or most of a garment, nobody can choose.
    assert left_alone(region(unsafe_to_repair=["texels_shared"]), True) == ["texels_shared"]
    assert left_alone(region(area_ratio=0.05), True) == ["too_large"]


def test_what_a_filling_is_questioned_for() -> None:
    good = {"still_found": False, "misfit": 3.0, "seam": 1.0, "detail": 1.0}
    assert judge_repair(good) == []
    assert judge_repair({**good, "still_found": True}) == ["still_found"]
    assert judge_repair({**good, "misfit": 14.0}) == ["donor_unlike"]
    assert judge_repair({**good, "seam": 5.0}) == ["seam_visible"]
    assert judge_repair({**good, "detail": 0.1}) == ["detail_differs"]
    # What could not be measured is not good.
    assert judge_repair({**good, "seam": None, "detail": None}) == ["seam_visible",
                                                                    "detail_differs"]


def test_values_go_past_the_edge_of_an_island_and_not_into_another() -> None:
    reached = numpy.zeros((20, 40), dtype=bool)
    reached[:, 10:15] = True
    free = ~reached
    free[:, 17:] = False                     # another island begins there
    values = numpy.where(reached[..., None], (0.5, 0.25), 0.0)
    known = pad(values, reached, free)
    assert known.any(axis=0).nonzero()[0].tolist() == list(range(10 - PADDING, 17))
    assert numpy.allclose(values[known], (0.5, 0.25)) and not values[~known].any()


def pairs() -> numpy.ndarray:
    number = numpy.arange(SIDE * SIDE).reshape(SIDE, SIDE)
    return numpy.concatenate([
        numpy.stack([number[:, :-1].ravel(), number[:, 1:].ravel()], axis=1),
        numpy.stack([number[:-1].ravel(), number[1:].ravel()], axis=1)])


def test_the_soft_edge_of_a_stain_belongs_to_it_and_a_trim_beside_it_does_not() -> None:
    away = numpy.hypot(COLUMN - 30, ROW - 30)
    share = numpy.clip((9.0 - away) / 3.0, 0.0, 1.0)[:, None]         # mixed from 6 to 9
    colours = (1 - share) * numpy.array(RED) + share * numpy.array(SKIN)
    colours[COLUMN > 36] = GOLD
    grown = clone.with_edge(away <= 6, numpy.ones(len(away), dtype=bool), colours, pairs(), SET)
    assert grown[(away <= 8.0) & (COLUMN <= 36)].all()
    assert not grown[COLUMN > 36].any() and not grown[away > 12].any()


def test_a_turn_takes_one_direction_to_the_other_and_keeps_lengths() -> None:
    first, second = numpy.array([0.6, 0.0, 0.8]), numpy.array([0.0, -1.0, 0.0])
    for start, end in ((first, second), (first, first), (first, -first)):
        found = clone.turn(start, end)
        assert numpy.allclose(found @ start, end)
        assert numpy.allclose(found @ found.T, numpy.eye(3))
        assert numpy.linalg.det(found) == pytest.approx(1.0)


def search(colours: numpy.ndarray, radius: float = 5.0, thin: bool = False):
    """A donor for the disc in the middle of a flat sheet of 60 x 60."""
    points = numpy.stack([COLUMN + 0.5, ROW + 0.5, numpy.zeros(len(COLUMN))], axis=1)
    normals = numpy.tile(UP, (len(points), 1))
    if thin:
        normals[::2] *= -1.0                 # two layers of cloth, one facing each way
    away = numpy.hypot(COLUMN - 30, ROW - 30)
    inside, rim = away <= radius, (away > radius) & (away <= radius + 3)

    def nearest(asked):
        held = numpy.clip(asked[:, :2], 0.0, SIDE - 0.001)
        hits = numpy.column_stack([held, numpy.zeros(len(asked))])
        clean = numpy.hypot(held[:, 0] - 30.5, held[:, 1] - 30.5) > radius + 0.5
        return hits, numpy.linalg.norm(asked - hits, axis=1), numpy.tile(UP, (len(asked), 1)), clean

    def colour_at(hits):
        return colours[hits[:, 1].astype(int) * SIDE + hits[:, 0].astype(int)]
    usable = away > radius + 3
    return clone.find_donor((points[inside], normals[inside]),
                            (points[rim], normals[rim], colours[rim]),
                            (points[usable][::7], normals[usable][::7]), nearest, colour_at, SET)


def sheet() -> numpy.ndarray:
    return numpy.tile(RED, (SIDE * SIDE, 1)) + numpy.random.default_rng(0).normal(
        0.0, 0.5, (SIDE * SIDE, 3))


@pytest.mark.parametrize("thin", (False, True))
def test_a_donor_lies_wholly_on_clean_surface(thin: bool) -> None:
    donor = search(sheet(), thin=thin)
    assert donor is not None and donor.misfit < 2.0 and donor.shift < 1.0
    assert numpy.hypot(*(donor.place[:2] - 30.5)) > 8.0
    moved = donor.carry(donor.center[None] + (3.0, 0.0, 0.0))
    assert numpy.linalg.norm(moved - donor.place) == pytest.approx(3.0)


def test_a_shade_is_taken_away_and_another_material_is_refused() -> None:
    darker, other = sheet(), sheet()
    far = numpy.hypot(COLUMN - 30, ROW - 30) > 9
    darker[far] -= (8.0, 0.0, 0.0)
    assert search(darker).shift == pytest.approx(8.0, abs=0.5)
    other[far] = GOLD
    assert search(other) is None


def test_a_place_with_a_strap_across_it_is_no_donor() -> None:
    colours = sheet()
    away = numpy.hypot(COLUMN - 30, ROW - 30)
    # Straps so close that no place is free of them, and one that only touches the rim.
    colours[(away > 9) & (COLUMN % 8 < 3)] = GOLD
    colours[(COLUMN == 37) & (away <= 9)] = GOLD
    assert search(colours) is None


def test_what_is_added_inside_meets_the_rim() -> None:
    rim = numpy.array([[-10.0, 0, 0], [10.0, 0, 0]])
    found = clone.spread_from_rim(numpy.array([[-10.0, 0, 0], [0, 0, 0], [10.0, 0, 0]]), rim,
                                  numpy.array([[1.0], [3.0]]), 1.0).ravel()
    assert numpy.allclose(found, [1.0, 2.0, 3.0], atol=0.01)
