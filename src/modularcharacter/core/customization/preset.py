"""Customization presets: parameter values for one exported character. Standard library only.

A preset holds values only. Applying it never changes the character's files; a
preview is a separate, derived file.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

PRESET_SCHEMA_VERSION = "1.0"
RESULT_SCHEMA_VERSION = "1.0"


def resolve_values(
    customization: Mapping[str, Any], requested: Mapping[str, Any]
) -> dict[str, Any]:
    """Turn requested values into the values this character can take.

    A name is a catalog parameter ID or the name of one of the character's own
    parameters. A value for a parameter the character does not support is left
    out, never forced, and a value outside the supported range is clamped; both
    are reported. Parameters that are not named stay at their default.
    """
    catalog = {entry["parameter_id"]: entry for entry in customization["parameters"]}
    own = {entry["name"]: entry for entry in customization["asset_parameters"]}
    values, asset_values, ignored, clamped = {}, {}, [], []
    for name in sorted(requested):
        value = requested[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"The value of {name!r} is not a number.")
        entry = catalog.get(name) or own.get(name)
        if entry is None:
            ignored.append({"name": name, "reason": "unknown"})
            continue
        if not entry["bindings"]:
            ignored.append({"name": name, "reason": "unsupported"})
            continue
        low, high = entry["range"]
        applied = min(max(float(value), low), high)
        if applied != float(value):
            clamped.append({"name": name, "requested": float(value), "applied": applied})
        (values if name in catalog else asset_values)[name] = applied
    return {"values": values, "asset_values": asset_values,
            "ignored": ignored, "clamped": clamped}


def operations(customization: Mapping[str, Any], resolved: Mapping[str, Any]) -> dict[str, Any]:
    """What to set on the character's meshes and bones for the resolved values.

    Every morph target a parameter of the character drives is listed, at 0 when
    its parameter is at rest, so the result does not depend on the weights the
    files were saved with.
    """
    morphs: dict[tuple[str, str], float] = {}
    bones: dict[str, list[float]] = {}
    entries = [(entry, resolved["values"].get(entry["parameter_id"], entry["default"]))
               for entry in customization["parameters"]]
    entries += [(entry, resolved["asset_values"].get(entry["name"], entry["default"]))
                for entry in customization["asset_parameters"]]
    for entry, value in entries:
        for binding in entry["bindings"]:
            if binding["kind"] == "morph_target":
                weight = max(-value, 0.0) if binding["direction"] == "negative" \
                    else max(value, 0.0)
                key = (binding["mesh_name"], binding["morph_target"])
                morphs[key] = max(morphs.get(key, 0.0), weight)
            elif value:
                moved = bones.setdefault(binding["bone"], [0.0, 0.0, 0.0])
                for axis in range(3):
                    moved[axis] = round(moved[axis] + value * binding["offset"][axis], 6)
    return {
        "morph_targets": [{"mesh_name": mesh, "morph_target": name, "weight": weight}
                          for (mesh, name), weight in sorted(morphs.items())],
        "bones": [{"bone": bone, "offset": offset} for bone, offset in sorted(bones.items())],
    }


def preset_id(assembly_id: str, catalog_fingerprint: str, resolved: Mapping[str, Any]) -> str:
    """Identity of a preset. A value of 0, the default, counts as not set."""
    set_values = [{name: value for name, value in resolved[group].items() if value}
                  for group in ("values", "asset_values")]
    identity = json.dumps([assembly_id, catalog_fingerprint, *set_values],
                          sort_keys=True, separators=(",", ":"))
    return "preset-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]


def judge_preview(
    measured: Mapping[str, Any], *, max_edge_stretch: float, source_status: str,
    validated: bool,
) -> tuple[str, dict[str, str], list[str]]:
    """Verdict on a character measured with a preset applied.

    Returns the overall result, the result of each check and the findings.
    """
    checks, findings = {}, []
    checks["finite"] = "passed" if measured["finite"] else "failed"
    if not measured["finite"]:
        findings.append("A mesh has non-finite vertex positions with the preset applied.")
    stretched = [mesh for mesh in measured["meshes"]
                 if mesh["max_edge_stretch"] > max_edge_stretch]
    checks["edge_stretch"] = "needs_review" if stretched else "passed"
    findings += [f"{mesh['name']}: an edge changes length by a factor of "
                 f"{mesh['max_edge_stretch']:g}." for mesh in stretched]
    worse = [pair for pair in measured["intersections"]
             if pair["face_pairs"] > pair["baseline_face_pairs"]]
    checks["intersections"] = "needs_review" if worse else "passed"
    findings += [f"{pair['a']} and {pair['b']} intersect in {pair['face_pairs']} face pairs, "
                 f"{pair['baseline_face_pairs']} before the preset." for pair in worse]
    checks["source"] = "passed" if source_status == "passed" and validated else "needs_review"
    if source_status != "passed":
        findings.append(f"The character's customization parameters are {source_status}.")
    if not validated:
        findings.append("The character was exported from a plan that is not validated.")
    if "failed" in checks.values():
        return "failed", checks, findings
    return ("needs_review" if "needs_review" in checks.values() else "passed"), checks, findings
