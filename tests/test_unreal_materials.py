"""What an Unreal material is made of, planned from an export manifest."""
from __future__ import annotations

import pytest

from modularcharacter.core.export.unreal_materials import material_plans

A, B, C = "textures/T_A.png", "textures/T_B.png", "textures/T_C.png"


def link(key: str, file: str | None, channel: str | None = "rgb", inverted: bool = False) -> dict:
    return {"input": key, "file": file, "channel": channel, "inverted": inverted}


def material(name: str, *links: dict, **values: object) -> dict:
    return {"name": name, "shader": "principled", "links": list(links), "values": values}


def plan(*materials: dict) -> dict:
    return material_plans({"schema_version": "1.13", "materials": list(materials)})


def test_every_link_and_value_reaches_the_plan() -> None:
    skin = plan(material(
        "Skin", link("Base Color", A), link("Alpha", A, "a"), link("Normal", B),
        link("Roughness", C, "g", True), link("Specular IOR Level", C, "r"),
        **{"Metallic": 0.25, "Emission Color": [1, 1, 1], "Emission Strength": 0.0}))["Skin"]
    assert skin["by_hand"] == [] and skin["masked"] is True
    assert skin["files"] == {A: "colour", B: "normal", C: "data"}
    assert skin["inputs"]["Roughness"] == {"file": C, "channel": "g", "inverted": True}
    assert skin["inputs"]["Metallic"] == {"value": 0.25}
    assert not any("Emission" in key for key in skin["inputs"])  # nothing glows


def test_a_glow_needs_colour_and_strength() -> None:
    lamp = plan(material("Lamp", link("Emission Color", A), **{"Emission Strength": 3.0}))["Lamp"]
    assert lamp["inputs"]["Emission Strength"] == {"value": 3.0}
    assert lamp["files"] == {A: "colour"}
    lost = plan(material("Lamp", link("Emission Color", None, None),
                         **{"Emission Strength": 3.0}))["Lamp"]
    assert lost["inputs"] == {} and len(lost["by_hand"]) == 1
    dark = plan(material("Lamp", link("Emission Color", A), **{"Emission Strength": 0.0}))["Lamp"]
    assert dark["inputs"] == {} and dark["by_hand"] == [] and dark["files"] == {}


def test_what_cannot_be_made_exactly_is_left_to_a_person() -> None:
    found = plan(
        material("Mixed", link("Base Color", None, None), link("Coat Weight", A)),
        material("Glass", **{"Alpha": 0.4}),
        material("Twice", link("Base Color", B), link("Roughness", B, "g")),
        material("Bump", link("Normal", C), link("Alpha", C, "a")),
        {"name": "Toon", "shader": None, "links": [], "values": {}})
    assert len(found["Mixed"]["by_hand"]) == 2 and found["Mixed"]["inputs"] == {}
    assert "translucent" in found["Glass"]["by_hand"][0] and not found["Glass"]["masked"]
    # Unreal keeps with the texture whether it is colour: it cannot be both.
    assert set(found["Twice"]["inputs"]) == {"Base Color"}
    assert "read as colour" in found["Twice"]["by_hand"][0]
    assert "alpha" in found["Bump"]["by_hand"][0] and not found["Bump"]["masked"]
    assert found["Toon"]["inputs"] is None and found["Toon"]["by_hand"]


def test_a_normal_map_keeps_its_strength() -> None:
    skin = plan(material("Skin", {**link("Normal", B), "strength": 0.5}))["Skin"]
    assert skin["inputs"]["Normal"] == {
        "file": B, "channel": "rgb", "inverted": False, "strength": 0.5}


def test_one_texture_is_read_one_way_in_all_materials() -> None:
    found = plan(material("One", link("Base Color", A)), material("Two", link("Metallic", A, "b")))
    assert found["One"]["files"] == {A: "colour"} and found["Two"]["files"] == {}
    assert found["Two"]["by_hand"]


def test_an_older_manifest_is_refused() -> None:
    with pytest.raises(ValueError, match="1.12.*Export the character again"):
        material_plans({"schema_version": "1.12", "textures": []})
