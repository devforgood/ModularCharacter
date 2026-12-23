"""Finding one material's colour on the other: the search on made-up surfaces, and what
its findings come to. No Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.texture_contamination import (
    judge_region, review_reasons, weigh_views,
)

numpy = pytest.importorskip("numpy")

from modularcharacter.adapters.blender import region_views  # noqa: E402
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


def view(pixels: int, apart: float = 1.0, step: float | None = 30.0) -> dict:
    return {"view": "front", "pixels": pixels, "apart": apart, "step": step}


def test_views_that_show_something_else_make_a_region_doubtful() -> None:
    sure = judge_region(CLEAR, "clothing")
    agreed = weigh_views([view(300), view(100, step=None)], 0.9)
    assert agreed["agree"] == 1.0
    assert judge_region(CLEAR, "clothing", views=agreed) == sure
    # Another colour than the texture has there; no difference from what lies around it.
    for other in (view(200, apart=40.0), view(200, step=2.0)):
        weighed = weigh_views([view(200), other], 0.9)
        assert weighed["agree"] == 0.5
        assert [entry["verdict"] for entry in weighed["by_view"]] == ["agrees", "disagrees"]
        found = judge_region(CLEAR, "clothing", views=weighed)
        assert found["type"] == "ambiguous" and found["doubts"] == ["views_disagree"]
        assert found["score"] == pytest.approx(sure["score"] / 2, abs=1e-3)


def test_a_view_that_does_not_show_a_region_has_no_say() -> None:
    few = weigh_views([view(400), view(3, apart=90.0)], 0.9)
    assert few["agree"] == 1.0 and few["by_view"][1]["verdict"] == "too_little"
    for hidden in (weigh_views([], 0.0), weigh_views([view(3)], 0.9), weigh_views([view(400)], 0.1)):
        found = judge_region(CLEAR, "clothing", views=hidden)
        assert found["type"] == "ambiguous" and found["doubts"] == ["hardly_seen"]


def test_a_pixel_leads_back_to_the_patch_it_shows() -> None:
    # A wall of 40 x 40 cubes seen straight on along +Y, two pixels to a cube.
    size, scale = 100, 50.0
    along = (numpy.arange(size) + 0.5) / size * scale - 5.0
    on = (along > 0.0) & (along < 40.0)
    ids = numpy.where(on[:, None] & on[None], 0, -1)
    depth = numpy.where(ids >= 0, 19.5, -numpy.inf)
    points = region_views.places(depth, (1, 0, 0), (0, 0, 1), (0, -1, 0), (20, 20, 20), scale)
    assert points[ids >= 0].min(axis=0) == pytest.approx([0.25, 0.5, 0.25])
    cubes = numpy.array([[x + 0.5, 0.5, z + 0.5] for x in range(10, 20) for z in range(5, 9)])
    wanted = numpy.sort(patches.keys(cubes, numpy.ones(40, dtype=int), numpy.zeros(3), 1.0))
    look = (ids, points, numpy.array([CLOTHING]), wanted, numpy.zeros(3), 1.0)
    shown = region_views.patches_shown(*look)
    assert numpy.bincount(shown[shown >= 0]).tolist() == [4] * 40
    inside = shown >= 0
    rows, columns = numpy.nonzero(inside)
    assert (rows.min(), rows.max(), columns.min(), columns.max()) == (20, 27, 30, 49)
    # The same place with the other label is another patch.
    assert (region_views.patches_shown(ids, points, numpy.array([BODY]), *look[3:]) < 0).all()

    picture = numpy.full((size, size, 3), 0.2)
    picture[inside] = 0.8
    light = patches.lab(numpy.array([0.8] * 3))
    found = region_views.region_in_view(inside, (ids >= 0) & ~inside, points, picture, light, 1.0)
    assert found["pixels"] == 160 and found["apart"] < 1e-6 and found["step"] > 40.0
    nothing = region_views.region_in_view(inside, ids > 0, points, picture, light, 1.0)
    assert nothing["step"] is None
    behind = points.copy()
    behind[~inside, 1] += 10.0                # what lies far behind is not around it
    assert region_views.region_in_view(
        inside, (ids >= 0) & ~inside, behind, picture, light, 1.0)["step"] is None
    sheet = region_views.crop_with_outline(inside, picture)
    half = (sheet.shape[1] - 8) // 2
    assert half >= region_views.PANE and sheet.shape[0] == half
    line = (sheet == region_views.OUTLINE).all(axis=2)
    assert line[:, half + 8:].any() and not line[:, :half].any()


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


def test_a_cube_without_a_patch_belongs_to_the_nearest_one_beside_it() -> None:
    low, labels = numpy.zeros(3), numpy.array([BODY, BODY, CLOTHING])
    known = numpy.sort(patches.keys(numpy.array([[5.5, 5.5, 5.5], [7.5, 5.5, 5.5],
                                                 [6.5, 6.5, 5.5]]), labels, low, 1.0))
    asked = numpy.array([[5.2, 5.5, 5.5], [6.1, 5.5, 5.5], [6.9, 5.5, 5.5], [20.0, 5.5, 5.5]])
    own = patches.keys(asked, numpy.full(4, BODY), low, 1.0)
    found = patches.settled(asked, own, known, low, 1.0)
    left, right = patches.keys(numpy.array([[5.5, 5.5, 5.5], [7.5, 5.5, 5.5]]), labels[:2],
                               low, 1.0)
    # Never to the clothing, though that is as near, and what has nothing beside it stays.
    assert found.tolist() == [left, left, right, own[3]]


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


def test_stains_near_one_another_do_not_vouch_for_each_other() -> None:
    # Eight at once: counted together, their colour is in too many blocks to be a stain.
    middles = [(20, 60), (60, 60), (100, 60), (20, 100), (60, 100), (100, 100), (40, 80),
               (80, 80)]

    def paint(x, y, labels, colours) -> None:
        for column, row in middles:
            disc(column, row, 6, SKIN)(x, y, labels, colours)
    regions, _ = find(paint)
    assert len(regions) == len(middles)
    for region in regions:
        assert region["area"] == pytest.approx(numpy.pi * 6 ** 2, rel=0.12)
        assert judge_region(region, "clothing")["type"] == "skin_on_clothing"


def test_a_colour_found_all_over_a_garment_is_its_own() -> None:
    def paint(x, y, labels, colours) -> None:       # dots of skin colour, a pattern
        colours[(labels == CLOTHING) & (x % 6 < 3) & (y % 6 < 3)] = SKIN
    assert find(paint)[0] == []


def test_skin_past_the_border_touches_the_skin() -> None:
    (region,), _ = find(disc(60, 40, 8, SKIN))
    assert judge_region(region, "clothing")["type"] == "boundary_bleed"


def test_a_stain_is_not_another_colour_nor_a_garment_of_skin_colour() -> None:
    assert find(disc(60, 85, 6, (50.0, -40.0, 30.0)))[0] == []      # green: no part's colour

    def beige(x, y, labels, colours) -> None:
        colours[labels == CLOTHING] = SKIN
    regions, alike = find(beige)
    assert regions == [] and alike > 0.9        # cannot be told apart, and says so


def test_what_no_view_shows_neither_hides_a_stain_nor_joins_it() -> None:
    # A second wall right behind the first, all in skin colour, as generated meshes have.
    made, _ = surface(disc(60, 85, 6, SKIN))
    behind, _ = surface(lambda *_: None)
    behind["cube"] = behind["cube"] + (0, 1, 0)
    behind["colour"] = numpy.full_like(behind["colour"], 0.0) + SKIN
    both = {name: numpy.concatenate([made[name], behind[name]])
            for name in ("label", "cube", "area", "colour", "fine", "piece")}
    pairs, seen = patches.neighbours(both["cube"]), numpy.arange(2 * 120 ** 2) < 120 ** 2
    look = (both, pairs, CLOTHING, BODY, patches.SearchParameters())
    assert patches.search(*look)[0] == []           # counted together it is at home
    (region,), alike = patches.search(*look, compared=seen)
    assert region["area"] == pytest.approx(numpy.pi * 6 ** 2, rel=0.12) and alike < 0.01
    assert seen[region["patches"]].all() and region["step"] > 30.0
    assert judge_region(region, "clothing")["type"] == "skin_on_clothing"


def test_only_what_is_wanted_is_in_a_region() -> None:
    made, pairs = surface(disc(60, 85, 8, SKIN))
    left = made["cube"][:, 0] <= 60
    (region,), _ = patches.search(made, pairs, CLOTHING, BODY, patches.SearchParameters(),
                                  wanted=left)
    assert left[region["patches"]].all()
    assert region["area"] == pytest.approx(numpy.pi * 8 ** 2 / 2, rel=0.2)


def test_black_cloth_is_found_on_an_arm_though_the_hair_is_black() -> None:
    def paint(x, y, labels, colours) -> None:
        colours[labels == CLOTHING] = BLACK
        colours[(labels == BODY) & (x < 30)] = BLACK                 # hair
        disc(100, 15, 5, BLACK, BODY)(x, y, labels, colours)
    regions, _ = find(paint, BODY)
    assert len(regions) == 1 and regions[0]["area"] == pytest.approx(81, abs=5)
    assert judge_region(regions[0], "body")["type"] == "clothing_on_skin"
