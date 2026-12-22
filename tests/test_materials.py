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
    assert profile["pbr"] == {"metallic": 0.0, "roughness": 0.68, "ior": 1.45}


def test_profile_refinement_only_returns_supported_sockets() -> None:
    profile = load_profile("worn_leather", ROOT / "config" / "material-profiles")
    current = {"roughness": 0.2, "metallic": 0.8}
    assert refined_values(current, profile) == {"roughness": 0.68, "metallic": 0.0}
    assert current == {"roughness": 0.2, "metallic": 0.8}


@pytest.mark.parametrize(("name", "expected"), [
    ("Leather_Belt", "leather"), ("Worn-Leather.001", "leather"),
    ("linen_tunic", "fabric"), ("IronArmor", "unknown"), ("Material.001", "unknown"),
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
