"""Filling a place with clean surface from elsewhere: the search for a donor on made-up
surfaces, and which regions are touched at all. No Blender."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from modularcharacter.contamination_repair_run import INSPECTION_NAME, read_inspection
from modularcharacter.core.texture_contamination import (
    NO_DONOR, judge_painting, judge_repair, left_alone, to_paint,
)

numpy = pytest.importorskip("numpy")

from modularcharacter.adapters.blender import surface_clone as clone  # noqa: E402
from modularcharacter.adapters.blender import surface_paint as paint  # noqa: E402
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


def test_an_image_model_is_asked_only_for_what_nothing_else_can_fill() -> None:
    def asked(reason: str | None, chosen: bool | None = None, **change) -> bool:
        return to_paint(region(**change), {"reasons": [reason] if reason else []}, chosen)
    assert asked("refused: " + NO_DONOR) and asked("too_large", area_ratio=0.03)
    assert not asked(None) and not asked("refused: No texel shows it.")
    assert asked(None, True) and not asked("refused: " + NO_DONOR, False)
    # Chosen or not, never what shows in two places, nor most of a garment.
    assert not asked(None, True, unsafe_to_repair=["texels_shared"])
    assert not asked("too_large", True, area_ratio=0.2)
    assert left_alone(region(area_ratio=0.03), None, painted=True) == []


def test_what_makes_a_painting_unusable() -> None:
    good = {"misfit": 5.0, "shift": 3.0, "out_of_place": 0.0}
    assert judge_painting(good) == []
    assert judge_painting({"misfit": 30.0, "shift": 40.0, "out_of_place": 0.5}) == [
        "another_shade", "surroundings_changed", "out_of_place"]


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


def wall(depth: float, low: float = -20.0, high: float = 20.0) -> list:
    """Two triangles facing up, at a height."""
    corners = [(low, -20.0, depth), (high, -20.0, depth), (high, 20.0, depth), (low, 20.0, depth)]
    return [[corners[0], corners[1], corners[2]], [corners[0], corners[2], corners[3]]]


def closeup(triangles: list, own: list[bool]) -> paint.Closeup:
    across, along = (axis.ravel() for axis in numpy.meshgrid(numpy.arange(-5.0, 6.0),
                                                             numpy.arange(-5.0, 6.0)))
    points = numpy.stack([across, along, numpy.zeros(len(across))], axis=1)
    camera, radius = paint.look_at(points, numpy.tile(UP, (len(points), 1)), 96,
                                   paint.PaintParameters())
    return paint.draw_near(camera, radius, numpy.array(triangles), numpy.array(own),
                           paint.PaintParameters())


def test_a_place_is_found_again_in_its_close_up() -> None:
    seen = closeup(wall(0.0), [True, True])
    assert numpy.allclose(seen.camera.toward, UP) and (seen.triangle >= 0).mean() > 0.99
    # A picture that holds, as its colours, where each pixel lies.
    picture = numpy.zeros((96, 96, 3))
    picture[seen.triangle >= 0] = seen.points()
    asked = numpy.array([[3.0, -4.0, 0.0], [-7.0, 2.5, 0.0]])
    x, y, good = seen.find(asked, numpy.tile(UP, (2, 1)))
    assert good.all() and numpy.allclose(picture[y.astype(int), x.astype(int)], asked, atol=0.3)
    # The back of the cloth right behind it gets the same colour; what is further off, or
    # leans away, is not in the picture.
    down, aslant = -UP, numpy.array([1.0, 0.0, 0.1])
    _, _, good = seen.find(numpy.array([[0, 0, -1.0], [0, 0, -9.0], [0, 0, 0], [99.0, 0, 0]]),
                           numpy.array([down, UP, aslant, UP]))
    assert good.tolist() == [True, False, False, False]


def test_a_strap_in_front_does_not_hide_the_place() -> None:
    strap = wall(1.5, -2.0, 2.0)
    assert (closeup(wall(0.0) + strap, [True, True, False, False]).triangle < 2).all()
    # What is not of the place still shows beside it.
    beside = closeup(wall(0.0, -20.0, 0.0) + wall(1.5, 0.0, 20.0), [True, True, False, False])
    assert set(numpy.unique(beside.triangle)) >= {0, 1, 2, 3}


def test_the_stain_is_covered_before_the_model_sees_it() -> None:
    seen = closeup(wall(0.0, -20.0, 6.0), [True, True])
    shown = seen.points()
    dirty = numpy.hypot(shown[:, 0], shown[:, 1]) < 4.0
    colours = numpy.where(dirty[:, None], (0.9, 0.6, 0.5), (0.4, 0.0, 0.0))
    colours[0] = numpy.nan                   # a triangle without a texture
    picture = paint.prefilled(seen, colours, dirty, lambda at: numpy.full((len(at), 3), 0.3),
                              numpy.array([0.4, 0.0, 0.0]))
    assert set(map(tuple, numpy.unique(picture.reshape(-1, 3), axis=0))) == {
        (0.3, 0.3, 0.3), (0.4, 0.0, 0.0)}


def test_an_inspection_of_another_version_is_refused(tmp_path: Path) -> None:
    # Its regions were found in another way, and would not be found again.
    (tmp_path / INSPECTION_NAME).write_text(json.dumps({"schema_version": "1.1"}),
                                            encoding="utf-8")
    with pytest.raises(ValueError, match="run `inspect` again"):
        read_inspection(tmp_path, tmp_path / "a.blend", tmp_path / "labels.json")
