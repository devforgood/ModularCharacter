"""What an Unreal material has to be made of, read from an export manifest.

Pure data: `unreal/Scripts/materials.py` builds it in the engine. Nothing is guessed.
A link the manifest does not describe exactly is not made but told, to be made by hand.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Principled inputs with a counterpart in Unreal, and how a texture on each is read.
KINDS = {"Base Color": "colour", "Emission Color": "colour", "Normal": "normal",
         "Metallic": "data", "Roughness": "data", "Specular IOR Level": "data",
         "Alpha": "data", "Emission Strength": "data"}
_ORDER = ("colour", "normal", "data")


def material_plans(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """For each material of an export: its `inputs`, whether it is `masked`, and what is
    left to do `by_hand`.

    An input is `{"file", "channel", "inverted"}`, a normal map with its `strength`, or
    `{"value"}`. `files` says for every
    texture whether Unreal has to read it as `colour`, `normal` or `data`. A material whose
    shader is not one Principled BSDF has `inputs` None: it is left as it was imported.
    """
    if "materials" not in manifest:
        raise ValueError(
            "The export's manifest does not describe its materials (schema "
            f"{manifest.get('schema_version')}, before 1.13). Export the character again.")
    materials = manifest["materials"]
    kinds = _kinds(materials)
    plans = {}
    for material in materials:
        name, by_hand = material["name"], []
        if material["shader"] != "principled":
            plans[name] = {"inputs": None, "masked": False, "files": {},
                           "by_hand": ["the whole material: it is not one Principled BSDF"]}
            continue
        inputs: dict[str, dict[str, Any]] = {
            key: {"value": value} for key, value in material["values"].items() if key in KINDS}
        dark = inputs.get("Emission Strength", {}).get("value") == 0
        for link in material["links"]:
            key, file, channel = link["input"], link["file"], link["channel"]
            if dark and key == "Emission Color":
                continue  # nothing glows, whatever its colour
            wanted = _kind(key, channel)
            if key not in KINDS:
                by_hand.append(f"{key}: Unreal's default shading has no such input")
            elif file is None:
                by_hand.append(f"{key}: nodes between the texture and the shader change it")
            elif wanted is not None and wanted != kinds[file]:
                by_hand.append(f"{key}: {file} is read as {kinds[file]} for another input")
            elif channel == "a" and kinds[file] == "normal":
                by_hand.append(f"{key}: Unreal keeps no alpha channel in the normal map {file}")
            else:
                inputs[key] = {"file": file, "channel": channel, "inverted": link["inverted"]}
                if "strength" in link:
                    inputs[key]["strength"] = link["strength"]
        if dark or not {"Emission Color", "Emission Strength"} <= set(inputs):
            inputs.pop("Emission Color", None)  # colour and strength only count together
            inputs.pop("Emission Strength", None)
        alpha = inputs.pop("Alpha", {"value": 1})
        masked = "file" in alpha
        if masked:
            inputs["Alpha"] = alpha
        elif alpha["value"] < 1:
            by_hand.append(f"Alpha: {alpha['value']:g} over the whole surface needs a "
                           "translucent material")
        plans[name] = {
            "inputs": inputs, "masked": masked, "by_hand": sorted(by_hand),
            "files": {entry["file"]: kinds[entry["file"]]
                      for entry in inputs.values() if "file" in entry}}
    return plans


def _kind(key: str, channel: str | None) -> str | None:
    """How a texture has to be read for an input; None where it does not matter: the
    alpha channel is the same however the colours are read."""
    return None if channel == "a" else KINDS.get(key)


def _kinds(materials: list[Mapping[str, Any]]) -> dict[str, str]:
    """One way to read each texture: Unreal keeps it with the texture, not with the link."""
    found: dict[str, set[str]] = {}
    for material in materials:
        for link in material["links"]:
            if link["file"] is not None:
                found.setdefault(link["file"], set()).add(
                    _kind(link["input"], link["channel"]) or "")
    return {file: next((kind for kind in _ORDER if kind in kinds), "data")
            for file, kinds in found.items()}
