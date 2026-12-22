"""Versioned material profiles and safe PBR value calculations."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any


class MaterialProfileError(ValueError):
    """A material profile is missing or invalid."""


PROFILE_DIR = Path(__file__).resolve().parents[4] / "config" / "material-profiles"
PROFILE_VERSIONS = ("1.0", "1.1", "1.2")
PBR_KEYS = ("metallic", "roughness", "ior", "coat_weight", "normal_strength", "bump_strength")


def profile_path(profile_id: str, profile_dir: Path | None = None) -> Path:
    if not profile_id or Path(profile_id).name != profile_id:
        raise MaterialProfileError("Profile must be a simple profile identifier.")
    return (profile_dir or PROFILE_DIR) / f"{profile_id}.json"


def load_profile(profile_id: str, profile_dir: Path | None = None) -> dict[str, Any]:
    path = profile_path(profile_id, profile_dir)
    if not path.is_file():
        raise MaterialProfileError(f"Material profile not found: {profile_id}")
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MaterialProfileError(f"Cannot read material profile {path}: {error}") from error
    if (profile.get("profile_id") != profile_id
            or profile.get("schema_version") not in PROFILE_VERSIONS):
        raise MaterialProfileError(f"Invalid identity or schema version in {path}.")
    pbr = profile.get("pbr")
    if not isinstance(pbr, dict):
        raise MaterialProfileError(f"Profile {profile_id} has no PBR settings.")
    for key, value in pbr.items():
        if key not in PBR_KEYS:
            raise MaterialProfileError(f"PBR value {key} is not one a profile can set.")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise MaterialProfileError(f"PBR value {key} must be numeric.")
        if not 0.0 <= float(value) <= 1.0 and key not in {"ior"}:
            raise MaterialProfileError(f"PBR value {key} is outside its valid range.")
    if "ior" in pbr and not 1.0 <= float(pbr["ior"]) <= 2.5:
        raise MaterialProfileError("IOR must be between 1.0 and 2.5.")
    for key, limits in (profile.get("ranges") or {}).items():
        if key in pbr and not limits["minimum"] <= float(pbr[key]) <= limits["maximum"]:
            raise MaterialProfileError(
                f"PBR value {key} is outside the range the profile allows for it.")
    return profile


def refined_values(current: dict[str, float], profile: dict[str, Any]) -> dict[str, float]:
    """Return profile values for supported scalar sockets; never mutate the input."""
    targets = profile["pbr"]
    return {key: float(targets[key]) for key in PBR_KEYS
            if key in targets and key in current}


def classify_material(name: str) -> tuple[str, float, str]:
    """Conservative name-based fallback; slot/polygon context is recorded separately."""
    normalized = name.casefold().replace("_", " ").replace("-", " ")
    tokens = set(re.findall(r"[a-z]+", normalized))
    rules = (
        ("leather", {"leather", "hide", "suede"}),
        ("fabric", {"fabric", "cloth", "linen", "cotton", "wool", "silk"}),
        ("metal", {"metal", "iron", "steel", "gold", "silver", "bronze"}),
        ("wood", {"wood", "timber", "oak", "walnut"}),
        ("skin", {"skin", "flesh", "body"}),
    )
    for material_type, words in rules:
        if tokens & words:
            return material_type, 0.75, "material_name"
    return "unknown", 0.0, "unclassified"
