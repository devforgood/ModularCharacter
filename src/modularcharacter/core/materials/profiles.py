"""Versioned material profiles and safe PBR value calculations."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any


class MaterialProfileError(ValueError):
    """A material profile is missing or invalid."""


def load_profile(profile_id: str, profile_dir: Path | None = None) -> dict[str, Any]:
    if not profile_id or Path(profile_id).name != profile_id:
        raise MaterialProfileError("Profile must be a simple profile identifier.")
    root = profile_dir or Path(__file__).resolve().parents[4] / "config" / "material-profiles"
    path = root / f"{profile_id}.json"
    if not path.is_file():
        raise MaterialProfileError(f"Material profile not found: {profile_id}")
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise MaterialProfileError(f"Cannot read material profile {path}: {error}") from error
    if profile.get("profile_id") != profile_id or profile.get("schema_version") != "1.0":
        raise MaterialProfileError(f"Invalid identity or schema version in {path}.")
    pbr = profile.get("pbr")
    if not isinstance(pbr, dict):
        raise MaterialProfileError(f"Profile {profile_id} has no PBR settings.")
    for key, value in pbr.items():
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise MaterialProfileError(f"PBR value {key} must be numeric.")
        if not 0.0 <= float(value) <= 1.0 and key not in {"ior"}:
            raise MaterialProfileError(f"PBR value {key} is outside its valid range.")
    if "ior" in pbr and not 1.0 <= float(pbr["ior"]) <= 2.5:
        raise MaterialProfileError("IOR must be between 1.0 and 2.5.")
    return profile


def refined_values(current: dict[str, float], profile: dict[str, Any]) -> dict[str, float]:
    """Return profile values for supported scalar sockets; never mutate the input."""
    targets = profile["pbr"]
    return {key: float(targets[key]) for key in ("roughness", "metallic", "ior")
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
