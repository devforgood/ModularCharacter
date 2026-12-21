"""Customization parameters of an exported character. Standard library only.

A character is assembled from parts of one or several assets. Each asset may
have a deformation profile; this combines them into what the exported files
support, by exported mesh name.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_ORDER = ("not_applicable", "passed", "needs_review")


def combine_profiles(
    profiles: Mapping[str, Mapping[str, Any]], parts: Sequence[Mapping[str, Any]],
    skeleton_profile_id: str | None = None,
) -> dict[str, Any] | None:
    """Combine the deformation profiles of the assets a character's parts came from.

    `profiles` maps asset IDs to deformation profiles. `parts` are the exported
    parts: {"part_id", "source_asset_id", "file_sha256", "mesh_name", "file"}.
    Bone bindings are kept only when they were made for `skeleton_profile_id`,
    the skeleton the character is assembled on. Returns None when no part's
    asset has a profile. Raises ValueError when the profiles cannot describe
    these parts.
    """
    used = sorted({part["source_asset_id"] for part in parts} & set(profiles))
    if not used:
        return None
    catalogs = {profiles[asset]["catalog"]["fingerprint"] for asset in used}
    if len(catalogs) > 1:
        raise ValueError(
            "The deformation profiles of " + ", ".join(used) + " use different parameter "
            "catalogs. Run `parameters` on each with the same catalog.")
    exported = {part["part_id"]: part for part in parts}
    for asset in used:
        recorded = {entry["part_id"]: entry["file_sha256"] for entry in profiles[asset]["parts"]}
        for part in parts:
            if part["source_asset_id"] == asset and \
                    recorded.get(part["part_id"]) != part["file_sha256"]:
                raise ValueError(
                    f"The deformation profile of {asset} does not describe part "
                    f"{part['part_id']} as it was assembled. Run `parameters` on it again.")

    def placed(bindings: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        bones = [dict(binding) for binding in bindings
                 if binding["kind"] == "bone_translation"
                 and binding["skeleton_profile_id"] == skeleton_profile_id]
        return bones + [{
            "kind": binding["kind"],
            "source": binding["source"],
            "part_id": binding["part_id"],
            "mesh_name": exported[binding["part_id"]]["mesh_name"],
            "file": exported[binding["part_id"]]["file"],
            "morph_target": binding["shape_key"],
            "direction": binding["direction"],
        } for binding in bindings
            if binding["kind"] == "morph_target" and binding["part_id"] in exported]

    parameters: dict[str, dict[str, Any]] = {}
    own: dict[str, list[dict[str, Any]]] = {}
    for asset in used:
        for entry in profiles[asset]["parameters"]:
            merged = parameters.setdefault(entry["parameter_id"], {
                "parameter_id": entry["parameter_id"], "group": entry["group"],
                "status": "unsupported", "range": [entry["default"], entry["default"]],
                "default": entry["default"], "bindings": [],
            })
            bindings = placed(entry["bindings"])
            if bindings:
                merged["status"] = "supported"
                merged["range"] = [min(merged["range"][0], entry["range"][0]),
                                   max(merged["range"][1], entry["range"][1])]
                for binding in bindings:
                    same_bone = [other for other in merged["bindings"]
                                 if other["kind"] == binding["kind"] == "bone_translation"
                                 and other["bone"] == binding["bone"]]
                    if same_bone and same_bone[0]["offset"] != binding["offset"]:
                        raise ValueError(
                            f"The deformation profiles of {', '.join(used)} move bone "
                            f"{binding['bone']} differently for {entry['parameter_id']}. "
                            "Generate them with the same settings.")
                    if not same_bone:
                        merged["bindings"].append(binding)
        for entry in profiles[asset]["asset_parameters"]:
            bindings = placed(entry["bindings"])
            if bindings:
                own.setdefault(entry["name"], []).extend(bindings)
    statuses = [profiles[asset]["status"] for asset in used]
    return {
        "catalog": dict(profiles[used[0]]["catalog"]),
        "status": max(statuses, key=lambda status: _ORDER.index(status)
                      if status in _ORDER else len(_ORDER)),
        "source_profiles": [{
            "asset_id": asset,
            "deformation_profile_id": profiles[asset]["deformation_profile_id"],
            "status": profiles[asset]["status"],
        } for asset in used],
        "assets_without_profile": sorted(
            {part["source_asset_id"] for part in parts} - set(used)),
        "parameters": list(parameters.values()),
        "asset_parameters": [{"name": name, "range": [0.0, 1.0], "default": 0.0,
                              "bindings": bindings} for name, bindings in sorted(own.items())],
    }


def missing_morph_targets(
    customization: Mapping[str, Any] | None, files: Mapping[str, Mapping[str, Any]],
    combined: str,
) -> list[str]:
    """Bindings whose morph target is not in the exported files.

    `files` maps file names to what was read back: {"meshes": {name: {"shape_keys": [...]}}}.
    Every binding must be found in its part file and in the combined file.
    """
    if not customization:
        return []
    missing = []
    entries = customization["parameters"] + customization["asset_parameters"]
    for binding in (b for entry in entries for b in entry["bindings"]
                    if b["kind"] == "morph_target"):
        for file_name in (binding["file"], combined):
            mesh = files.get(file_name, {}).get("meshes", {}).get(binding["mesh_name"], {})
            if binding["morph_target"] not in mesh.get("shape_keys", []):
                missing.append(f"{file_name}: {binding['mesh_name']} has no morph target "
                               f"{binding['morph_target']!r}")
    return missing
