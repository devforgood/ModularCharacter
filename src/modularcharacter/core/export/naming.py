"""Names of exported files and the export manifest (docs/EXPORT.md)."""
from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.assembly.order import assembly_order

EXPORT_SCHEMA_VERSION = "1.11"
SKELETAL_MESH_PREFIX = "SK_"
# Unreal's FBX importer drops a root node with this name instead of making it a bone.
ARMATURE_NAME = "Armature"
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def check_name(name: str) -> str:
    """Return `name` if it can be part of an asset name, else raise ValueError."""
    if not _NAME.fullmatch(name) or len(name) > 48:
        raise ValueError(
            f"Invalid character name {name!r}: use up to 48 letters, digits and underscores, "
            "starting with a letter."
        )
    return name


def part_names(name: str, entries: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """Map each part ID to its skeletal-mesh name, SK_<Name>_<Category><NN>.

    Parts are numbered per category in assembly order, so the names depend only
    on the plan.
    """
    check_name(name)
    seen: Counter[str] = Counter()
    names = {}
    for entry in assembly_order(entries):
        category = str(entry.get("category") or "unknown").capitalize()
        seen[category] += 1
        names[entry["part_id"]] = f"{SKELETAL_MESH_PREFIX}{name}_{category}{seen[category]:02d}"
    return names


def export_plan(name: str, entries: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """File and object names of an export."""
    meshes = part_names(name, entries)
    return {
        "name": name,
        "armature": ARMATURE_NAME,
        "combined": f"{SKELETAL_MESH_PREFIX}{name}.fbx",
        "review": f"{name}_review.glb",
        "parts": [
            {"part_id": entry["part_id"], "mesh_name": meshes[entry["part_id"]],
             "file": meshes[entry["part_id"]] + ".fbx"}
            for entry in assembly_order(entries)
        ],
    }


def same_unreal_names(names: Sequence[str], *, bone: bool = False) -> list[list[str]]:
    """Names that Unreal Engine would take for one: each group, and the names in it, sorted.

    Two names are one there when `unreal_name` makes them equal, or equal but for
    upper and lower case: the engine compares names without regard to case.
    """
    groups: dict[str, set[str]] = {}
    for name in names:
        groups.setdefault(unreal_name(name, bone=bone).lower(), set()).add(name)
    return sorted(sorted(group) for group in groups.values() if len(group) > 1)


# INVALID_OBJECTNAME_CHARACTERS of Unreal Engine 5.9.
_UNREAL_INVALID = "\"' ,/.:|&!~\n\r\t@#(){}[]=;^%$`"


def unreal_name(name: str, *, bone: bool = False) -> str:
    """The name Unreal's FBX import gives a bone, material or morph target.

    As Interchange does in 5.9 with its default settings: everything up to the
    last colon is a namespace and is dropped, a bone name keeps its spaces as
    dashes, and any other character an object name cannot hold becomes `_`.
    """
    name = name.rpartition(":")[2]
    if bone:
        name = name.replace(" ", "-").replace("+", "_")
    return "".join("_" if character in _UNREAL_INVALID else character for character in name)
