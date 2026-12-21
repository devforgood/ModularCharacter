"""Deformation profile of one asset: which parameters it supports and how.

Shape keys the asset already has are mapped to catalog parameters by rules a
person wrote. Bone-driven parameters generated from the rig may be added. No
shape is generated or judged: `passed` means the mapping is unambiguous and any
generated parameter was accepted, not that the result looks right. Standard
library only.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from typing import Any

from modularcharacter.core.customization.catalog import catalog_fingerprint

DEFORMATION_PROFILE_SCHEMA_VERSION = "1.1"
ALGORITHM_VERSION = "shape-key-map-v1"
DIRECTIONS = ("positive", "negative")


def check_rules(rules: Sequence[Mapping[str, Any]], catalog: Mapping[str, Any]) -> None:
    known = {parameter["id"] for parameter in catalog["parameters"]}
    for rule in rules:
        if rule["parameter"] not in known:
            raise ValueError(
                f"Shape key rule {rule['match']!r} names parameter {rule['parameter']!r}, "
                f"which is not in catalog {catalog['catalog_id']} {catalog['version']}."
            )
        if rule.get("direction", "positive") not in DIRECTIONS:
            raise ValueError(f"Shape key rule {rule['match']!r} has an unknown direction.")


def match_rule(rules: Sequence[Mapping[str, Any]], shape_key: str) -> Mapping[str, Any] | None:
    """The first rule whose glob matches the shape key name, ignoring case."""
    for rule in rules:
        if fnmatchcase(shape_key.lower(), rule["match"].lower()):
            return rule
    return None


def part_shape_keys(part: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Shape keys of a part record other than its first, the basis.

    Records written before part schema 1.1 have names only; what such a key
    moves is then unknown (None), not zero.
    """
    names = list(part.get("attributes", {}).get("shape_keys", []))[1:]
    details = {entry["name"]: entry
               for entry in part.get("attributes", {}).get("shape_key_details") or []}
    return [{
        "name": name,
        "authored_value": details.get(name, {}).get("value"),
        "moved_vertices": details.get(name, {}).get("moved_vertices"),
        "max_offset": details.get(name, {}).get("max_offset"),
    } for name in names]


def _binding(part_id: str, key: Mapping[str, Any], direction: str, rule: str | None) -> dict:
    return {
        "kind": "morph_target",
        "source": "source_shape_key",
        "part_id": part_id,
        "shape_key": key["name"],
        "direction": direction,
        "rule": rule,
        "authored_value": key["authored_value"],
        "moved_vertices": key["moved_vertices"],
        "max_offset": key["max_offset"],
    }


def build_deformation_profile(
    parts: Sequence[Mapping[str, Any]], catalog: Mapping[str, Any],
    rules: Sequence[Mapping[str, Any]], *, asset_id: str,
    generated: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Map the shape keys of an asset's parts to catalog parameters.

    `generated` describes bone-driven parameters made from the rig:
    {"settings", "accepted", "bindings": {parameter: [...]}, "checks":
    {parameter: {...}}, "rejected": [...], "warnings": [...]}. Until accepted,
    a profile with generated bindings needs review.
    """
    check_rules(rules, catalog)
    generated = generated or {}
    made = {name: list(found) for name, found in generated.get("bindings", {}).items()
            if name in generated.get("checks", {})}
    unknown = sorted(set(made) - {parameter["id"] for parameter in catalog["parameters"]})
    if unknown:
        raise ValueError("Generated parameters are not in the catalog: " + ", ".join(unknown))
    rules = [{"match": rule["match"], "parameter": rule["parameter"],
              "direction": rule.get("direction", "positive")} for rule in rules]
    parts = sorted(parts, key=lambda part: part["part_id"])

    bound: dict[str, list[dict]] = {parameter["id"]: [] for parameter in catalog["parameters"]}
    own: dict[str, list[dict]] = {}
    ignored, warnings, used_rules = [], list(generated.get("warnings", [])), set()
    for part in parts:
        for key in part_shape_keys(part):
            if key["moved_vertices"] == 0:
                ignored.append({"part_id": part["part_id"], "shape_key": key["name"],
                                "reason": "no_effect"})
                continue
            if key["authored_value"]:
                warnings.append(
                    f"Shape key {key['name']!r} of {part['part_id']} is at "
                    f"{key['authored_value']:g} in the source, so the asset as authored "
                    "already shows part of it.")
            rule = match_rule(rules, key["name"])
            if rule is None:
                own.setdefault(key["name"], []).append(
                    _binding(part["part_id"], key, "positive", None))
                continue
            used_rules.add(rule["match"])
            bound[rule["parameter"]].append(
                _binding(part["part_id"], key, rule["direction"], rule["match"]))

    ambiguous = False
    parameters = []
    for parameter in catalog["parameters"]:
        bindings = bound[parameter["id"]]
        slots = [(binding["part_id"], binding["direction"]) for binding in bindings]
        for slot in sorted(set(slots)):
            if slots.count(slot) > 1:
                ambiguous = True
                names = [b["shape_key"] for b in bindings
                         if (b["part_id"], b["direction"]) == slot]
                warnings.append(
                    f"Parameter {parameter['id']!r} has {len(names)} {slot[1]} shape keys on "
                    f"{slot[0]}: {', '.join(names)}. Decide which one it drives.")
        bindings = bindings + made.get(parameter["id"], [])
        directions = {binding["direction"] for binding in bindings}
        low, high = parameter["range"]
        down, up = directions & {"negative", "both"}, directions & {"positive", "both"}
        parameters.append({
            "parameter_id": parameter["id"],
            "group": parameter["group"],
            "status": "supported" if bindings else "unsupported",
            "range": [float(low) if down else float(parameter["default"]),
                      float(high) if up else float(parameter["default"])],
            "default": float(parameter["default"]),
            "bindings": bindings,
            "generated_check": generated.get("checks", {}).get(parameter["id"]),
        })
    for rule in rules:
        if rule["match"] not in used_rules:
            warnings.append(f"Shape key rule {rule['match']!r} matched no shape key.")

    asset_parameters = [{"name": name, "range": [0.0, 1.0], "default": 0.0, "bindings": bindings}
                        for name, bindings in sorted(own.items())]
    listed = [{
        "part_id": part["part_id"],
        "file_sha256": part.get("file", {}).get("sha256"),
        "shape_keys": [key["name"] for key in part_shape_keys(part)],
    } for part in parts]
    has_keys = any(entry["shape_keys"] for entry in listed)
    accepted = bool(generated.get("accepted"))
    if made and not accepted:
        warnings.append("Generated parameters (" + ", ".join(sorted(made)) + ") have not been "
                        "reviewed. Look at them, then set "
                        "customization.bone_parameters.accept_generated.")
    if ambiguous or (made and not accepted):
        status = "needs_review"
    else:
        status = "passed" if has_keys or made else "not_applicable"

    catalog_ref = {"catalog_id": catalog["catalog_id"], "version": catalog["version"],
                   "fingerprint": catalog_fingerprint(catalog)}
    identity = json.dumps(
        [asset_id, catalog_ref["fingerprint"], ALGORITHM_VERSION, rules,
         made, accepted, generated.get("settings"),
         [[entry["part_id"], entry["file_sha256"], part_shape_keys(part)]
          for entry, part in zip(listed, parts, strict=True)]],
        sort_keys=True, separators=(",", ":"))
    supported = sum(1 for parameter in parameters if parameter["status"] == "supported")
    return {
        "schema_version": DEFORMATION_PROFILE_SCHEMA_VERSION,
        "deformation_profile_id":
            "deform-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16],
        "asset_id": asset_id,
        "catalog": catalog_ref,
        "algorithm_version": ALGORITHM_VERSION,
        "rules": rules,
        "status": status,
        "parameters": parameters,
        "asset_parameters": asset_parameters,
        "ignored": ignored,
        "generated": ({"settings": generated["settings"], "accepted": accepted,
                       "parameters": sorted(made)} if generated else None),
        "rejected": list(generated.get("rejected", [])),
        "parts": listed,
        "summary": {
            "catalog_parameters": len(parameters),
            "supported": supported,
            "unsupported": len(parameters) - supported,
            "asset_parameters": len(asset_parameters),
            "bindings": sum(len(p["bindings"]) for p in parameters + asset_parameters),
            "ignored": len(ignored),
        },
        "warnings": warnings,
    }
