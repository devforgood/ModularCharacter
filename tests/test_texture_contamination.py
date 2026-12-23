"""Finding one material's colour on the other: the search on made-up surfaces, and what
its findings come to. No Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.texture_contamination import judge_region, review_reasons

numpy = pytest.importorskip("numpy")

from modularcharacter.adapters.blender import surface_patches as patches  # noqa: E402

BODY, CLOTHING = 0, 1
SKIN, CLOTH, BLACK = (60.0, 14.0, 16.0), (35.0, 2.0, -20.0), (15.0, 0.0, 0.0)
CLEAR = {"step": 30.0, "at_home": 0.05, "touching": 0.0, "fills": 0.05, "fine": 0.5,
         "other_fine": 0.5}


def test_what_agrees_is_suspected_and_what_does_not_is_ambiguous() -> None:
    found = judge_region(CLEAR, "clothing")
    assert (found["type"], found["resembles"], found["doubts"]) == ("skin_on_clothing", "body", [])
    assert found["score"] > 0.8
    assert judge_region(CLEAR, "body")["type"] == "clothing_on_skin"
    assert judge_region({**CLEAR, "touching": 0.4}, "clothing")["type"] == "boundary_bleed"
    for change, doubt in (({"step": 6.0}, "little_contrast"), ({"fills": 0.9}, "a_piece_of_its_own"),
                          ({"fine": 9.0}, "not_its_detail")):
        doubted = judge_region({**CLEAR, "touching": 0.4, **change}, "clothing")
        assert doubted["type"] == "ambiguous" and doubted["doubts"] == [doubt]
        assert doubted["score"] < found["score"]


def test_a_clean_result_needs_everything_to_have_been_judged() -> None:
    good = {"unknown_area": 0.0, "unmeasured_area": 0.0,
            "present": {"body": True, "clothing": True}}
    alike = {"body": 0.1, "clothing": 0.1}
    assert review_reasons([], alike, **good) == []
    assert review_reasons([{"type": "boundary_bleed"}, {"type": "ambiguous"}], alike, **good) == [
        "contamination_suspected", "ambiguous_regions"]
    assert review_reasons([], {"body": 0.9}, **good) == ["colours_alike"]
    assert review_reasons([], alike, unknown_area=0.2, unmeasured_area=0.5,
                          present={"body": True}) == [
        "nothing_to_compare", "labels_unknown", "surface_not_measured"]


def test_points_are_spread_by_area_and_every_triangle_has_one() -> None:
    triangle, share = patches.scatter(numpy.array([4.0, 1.0, 1e-9]), 1.0)
    assert numpy.bincount(triangle).tolist() == [4 * patches.DENSITY, patches.DENSITY, 1]
    assert (share >= 0.0).all() and numpy.allclose(share.sum(axis=1), 1.0)
    assert numpy.allclose(share[triangle == 0].mean(axis=0), 1 / 3, atol=0.05)
    pixels = numpy.arange(4.0).reshape(2, 2, 1)
    assert patches.look_up(pixels, numpy.array([[0.1, 0.1], [0.9, 0.9], [1.1, -0.1]])).ravel(
        ).tolist() == [0.0, 3.0, 2.0]


def test_lab_of_known_colours() -> None:
    found = patches.lab(numpy.array([[1.0, 1.0, 1.0], [0.0, 0.0, 0.0], [1.0, 0.0, 0.0]]))
    assert numpy.allclose(found, [[100, 0, 0], [0, 0, 0], [53.24, 80.09, 67.2]], atol=0.1)


def surface(paint) -> tuple[dict, numpy.ndarray]:
    """A wall one cube thick, 120 x 120: clothing with its lowest third skin. `paint` changes
    the colours, given columns, rows and labels."""
    x, y = (axis.ravel() for axis in numpy.meshgrid(numpy.arange(120), numpy.arange(120)))
    labels = numpy.where(y < 40, BODY, CLOTHING)
    colours = numpy.where((labels == BODY)[:, None], SKIN, CLOTH).astype(float)
    colours += numpy.random.default_rng(0).normal(0.0, 0.5, colours.shape)
    paint(x, y, labels, colours)
    points = numpy.stack([x + 0.5, numpy.full(len(x), 0.5), y + 0.5], axis=1)
    made = patches.gather(patches.keys(points, labels, numpy.zeros(3), 1.0), colours,
                          numpy.ones(len(x)), numpy.zeros(len(x), dtype=int))
    return made, patches.neighbours(made["cube"])


def find(paint, own: int = CLOTHING) -> tuple[list[dict], float]:
    made, pairs = surface(paint)
    assert len(pairs) == 2 * 120 * 119 + 2 * 119 * 119     # each with the eight around it
    return patches.search(made, pairs, own, BODY + CLOTHING - own, patches.SearchParameters())


def disc(column: int, row: int, radius: int, colour, label: int = CLOTHING):
    def paint(x, y, labels, colours) -> None:
        inside = ((x - column) ** 2 + (y - row) ** 2 <= radius ** 2) & (labels == label)
        colours[inside] = colour
    return paint


def test_nothing_is_found_where_each_has_its_own_colour() -> None:
    for own in (BODY, CLOTHING):
        regions, alike = find(lambda *_: None, own)
        assert regions == [] and alike == 0.0


@pytest.mark.parametrize("radius", [4, 12])
def test_skin_on_clothing_is_found_whole_however_large(radius: int) -> None:
    (region,), _ = find(disc(60, 85, radius, SKIN))
    assert region["area"] == pytest.approx(numpy.pi * radius ** 2, rel=0.12)
    assert region["touching"] == 0.0 and region["step"] > 30.0
    assert judge_region(region, "clothing")["type"] == "skin_on_clothing"


def test_skin_past_the_border_touches_the_skin() -> None:
    (region,), _ = find(disc(60, 40, 8, SKIN))
    assert judge_region(region, "clothing")["type"] == "boundary_bleed"


def test_a_stain_is_not_another_colour_nor_a_garment_of_skin_colour() -> None:
    assert find(disc(60, 85, 6, (50.0, -40.0, 30.0)))[0] == []      # green: no part's colour

    def beige(x, y, labels, colours) -> None:
        colours[labels == CLOTHING] = SKIN
    regions, alike = find(beige)
    assert regions == [] and alike > 0.9        # cannot be told apart, and says so


def test_black_cloth_is_found_on_an_arm_though_the_hair_is_black() -> None:
    def paint(x, y, labels, colours) -> None:
        colours[labels == CLOTHING] = BLACK
        colours[(labels == BODY) & (x < 30)] = BLACK                 # hair
        disc(100, 15, 5, BLACK, BODY)(x, y, labels, colours)
    regions, _ = find(paint, BODY)
    assert len(regions) == 1 and regions[0]["area"] == pytest.approx(81, abs=5)
    assert judge_region(regions[0], "body")["type"] == "clothing_on_skin"
