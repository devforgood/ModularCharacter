"""Findings about a face's textures, and the measure of fine detail they rest on."""
from __future__ import annotations

import copy

import pytest

from modularcharacter.core.face_repair.detectors import DETAIL_LIMITS, diagnose

UV = {"overlap_ratio": 0.0, "degenerate_area_ratio": 0.0, "outside_unit_square": 0,
      "largest_island_ratio": 0.9}


def number(value: float) -> dict:
    return {"value": value, "image": None, "linked": False}


def sound() -> dict:
    return {
        "active_uv_layer": "UVMap",
        "detail": {part: {"pixels": 900, "fine": limit * 1.1}
                   for part, limit in DETAIL_LIMITS.items()},
        "regions": {"face_skin": {"uv": {"UVMap": dict(UV)}, "materials": [
            {"material": "Hair", "triangle_count": 5, "problem": "no UV map", "scalars": {}},
            {"material": "Skin", "triangle_count": 90, "problem": None, "scalars": {},
             "colorspace": "sRGB",
             "alpha": {"see_through_ratio": 0.0, "hole_ratio": 0.0}}]}},
        "materials": {"Skin": {"metallic": number(0.0), "roughness": number(0.6),
                               "coat": number(0.0), "transmission": number(0.0),
                               "normal": {"linked": False, "images": []}}}}


def names(measured: dict) -> list[tuple[str, str, str]]:
    return [(entry["kind"], entry["finding"], entry["where"])
            for entry in diagnose(measured)["findings"]]


def test_a_sound_face_has_no_findings_and_hair_on_the_skin_is_not_its_material() -> None:
    found = diagnose(sound())
    assert found["findings"] == [] and found["not_judged"] == []


def test_a_part_without_detail_is_found_and_one_too_small_is_not_called_sound() -> None:
    measured = sound()
    measured["detail"]["eyes"]["fine"] = 0.5
    measured["detail"]["lips"]["fine"] = None
    found = diagnose(measured)
    assert names(measured) == [("artifact", "lacks_fine_detail", "eyes")]
    assert found["findings"][0]["value"] == 0.5 and found["findings"][0]["limit"] == 1.7
    assert found["not_judged"] == ["lips"]


@pytest.mark.parametrize("change, expected", [
    (lambda m, u: m.update(metallic=number(0.5)), "metallic_skin"),
    (lambda m, u: m.update(roughness=number(0.1)), "glossy_skin"),
    (lambda m, u: m.update(coat=number(0.5)), "coated_skin"),
    (lambda m, u: m.update(transmission=number(0.5)), "glassy_skin"),
    (lambda m, u: m["normal"].update(linked=True), "normal_without_image"),
    (lambda m, u: m["normal"].update(linked=True, images=[{"colorspace": "sRGB"}]),
     "normal_colour_space"),
    (lambda m, u: u.update(colorspace="Non-Color"), "base_colour_space"),
    (lambda m, u: u["alpha"].update(see_through_ratio=1.0), "see_through")])
def test_what_skin_does_not_do_is_an_artifact(change, expected: str) -> None:
    measured = sound()
    change(measured["materials"]["Skin"], measured["regions"]["face_skin"]["materials"][1])
    assert names(measured) == [("artifact", expected, "Skin")]


def test_a_texture_decides_an_input_only_by_what_it_holds_on_the_skin() -> None:
    measured = sound()
    measured["materials"]["Skin"]["metallic"] = {"value": None, "image": "orm", "linked": True}
    assert names(measured) == []                       # not worked out: no claim
    use = measured["regions"]["face_skin"]["materials"][1]
    use["scalars"]["metallic"] = 0.02
    assert names(measured) == []
    use["scalars"]["metallic"] = 0.7
    assert names(measured) == [("artifact", "metallic_skin", "Skin")]


@pytest.mark.parametrize("change, expected", [
    ({"overlap_ratio": 0.9}, "texels_shared"), ({"degenerate_area_ratio": 0.2}, "uv_degenerate"),
    ({"outside_unit_square": 3}, "uv_outside_unit_square"),
    ({"largest_island_ratio": 0.2}, "uv_shattered")])
def test_what_keeps_texels_from_being_repaired_alone_is_a_blocker(change, expected) -> None:
    measured = sound()
    measured["regions"]["face_skin"]["uv"]["UVMap"].update(change)
    assert names(measured) == [("blocker", expected, "face_skin")]
    without = copy.deepcopy(measured)
    without["active_uv_layer"] = None
    assert ("blocker", "no_uv_map", "face_skin") in names(without)


def test_smoothing_a_texture_lowers_its_detail_and_hair_beside_it_does_not_count() -> None:
    numpy = pytest.importorskip("numpy")
    from modularcharacter.adapters.blender.texture_measures import detail, smooth
    size = 120
    grain = numpy.random.default_rng(1).normal(0.0, 6.0, (size, size)) + 150.0
    regions = numpy.full((size, size), "", dtype="<U16")
    regions[20:100, 20:80] = "face_skin"
    regions[20:30, 20:30] = "lips"

    def measure(luma) -> dict:
        picture = numpy.repeat(luma[..., None], 3, axis=2)
        picture[:, 80:] = 0.0                          # dark hair against the skin's edge
        return detail(picture, regions)
    sharp, soft, flat = (measure(luma) for luma in (
        grain, smooth(grain, 3.0), numpy.full((size, size), 150.0)))
    assert sharp["skin"]["fine"] > 3.0 > 0.3 > soft["skin"]["fine"] > flat["skin"]["fine"]
    assert flat["skin"]["fine"] == pytest.approx(0.0, abs=1e-6)
    assert sharp["lips"]["fine"] is None and sharp["lips"]["pixels"] < 300
    assert detail(numpy.zeros((9, 9, 3)), numpy.full((9, 9), ""))["eyes"]["fine"] is None
