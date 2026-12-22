"""Material profiles and conservative material classification."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from modularcharacter.core.materials.profiles import (
    MaterialProfileError, classify_material, load_profile, refined_values,
)

ROOT = Path(__file__).resolve().parents[1]


def test_worn_leather_profile_has_expected_starting_values() -> None:
    profile = load_profile("worn_leather", ROOT / "config" / "material-profiles")
    assert profile["material_type"] == "leather"
    assert profile["pbr"] == {"metallic": 0.0, "roughness": 0.68, "ior": 1.45,
                              "coat_weight": 0.0, "normal_strength": 0.25,
                              "bump_strength": 0.12}


def test_profile_refinement_only_returns_supported_sockets() -> None:
    profile = load_profile("worn_leather", ROOT / "config" / "material-profiles")
    current = {"roughness": 0.2, "metallic": 0.8}
    assert refined_values(current, profile) == {"roughness": 0.68, "metallic": 0.0}
    assert current == {"roughness": 0.2, "metallic": 0.8}


@pytest.mark.parametrize(("name", "expected"), [
    ("Leather_Belt", "leather"), ("Worn-Leather.001", "leather"),
    ("linen_tunic", "fabric"), ("IronArmor", "unknown"), ("Material.001", "unknown"),
    ("Steel_Buckle", "metal"), ("oak-shield", "wood"), ("Skin_Head", "skin"),
])
def test_material_name_classification_is_conservative(name: str, expected: str) -> None:
    assert classify_material(name)[0] == expected


def test_unknown_profile_fails_closed() -> None:
    with pytest.raises(MaterialProfileError, match="not found"):
        load_profile("made_up_profile", ROOT / "config" / "material-profiles")


def test_invalid_profile_value_is_rejected(tmp_path: Path) -> None:
    profile = {"schema_version": "1.0", "profile_id": "bad", "pbr": {"roughness": 1.5}}
    (tmp_path / "bad.json").write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(MaterialProfileError, match="outside its valid range"):
        load_profile("bad", tmp_path)


def test_a_value_outside_the_profiles_own_range_is_rejected(tmp_path: Path) -> None:
    profile = {"schema_version": "1.1", "profile_id": "tight", "pbr": {"roughness": 0.3},
               "ranges": {"roughness": {"minimum": 0.48, "maximum": 0.88}}}
    (tmp_path / "tight.json").write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(MaterialProfileError, match="outside the range the profile allows"):
        load_profile("tight", tmp_path)


def test_a_value_no_profile_can_set_is_rejected(tmp_path: Path) -> None:
    profile = {"schema_version": "1.1", "profile_id": "odd", "pbr": {"sheen": 0.3}}
    (tmp_path / "odd.json").write_text(json.dumps(profile), encoding="utf-8")
    with pytest.raises(MaterialProfileError, match="not one a profile can set"):
        load_profile("odd", tmp_path)


def test_the_shipped_profile_matches_its_schema() -> None:
    from jsonschema import Draft202012Validator
    schema = json.loads((ROOT / "schemas" / "material-profile.schema.json").read_text("utf-8"))
    profile = json.loads(
        (ROOT / "config" / "material-profiles" / "worn_leather.json").read_text("utf-8"))
    assert list(Draft202012Validator(schema).iter_errors(profile)) == []


def test_a_weak_name_is_recorded_below_the_confidence_refinement_needs() -> None:
    from modularcharacter.core.materials.profiles import AUTO_CONFIDENCE
    assert classify_material("Body_MAT") == ("skin", 0.5, "material_name_weak")
    assert classify_material("Skin_Face")[1] >= AUTO_CONFIDENCE > 0.5


def test_every_shipped_profile_loads_and_matches_the_schema() -> None:
    from jsonschema import Draft202012Validator
    from modularcharacter.core.materials.profiles import available_profiles
    schema = json.loads((ROOT / "schemas" / "material-profile.schema.json").read_text("utf-8"))
    names = available_profiles()
    assert names == ["aged_wood", "natural_skin", "worn_leather", "worn_metal", "woven_fabric"]
    types = set()
    for name in names:
        profile = load_profile(name)
        assert list(Draft202012Validator(schema).iter_errors(profile)) == [], name
        assert profile["ai"]["prompt"]
        types.add(profile["material_type"])
    assert types == {"leather", "fabric", "metal", "wood", "skin"}
