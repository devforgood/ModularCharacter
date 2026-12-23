"""The options an FBX file for Unreal Engine is written with (docs/EXPORT.md).

Every option that decides what the engine receives is named here, also where the value
is the one Blender's exporter has by default: a default can change between Blender
versions, and the import into Unreal Engine was checked with these values. Standard
library only; the Blender script and the export manifest read the same table.
"""
from __future__ import annotations

from collections.abc import Collection
from typing import Any

# Values as of Blender 4.5.18, where they are also the exporter's defaults, except
# those under "ours". Changing one means checking the import into Unreal Engine again
# (tools/verify_unreal.py).
FBX_OPTIONS: dict[str, Any] = {
    # what is written
    "use_selection": True,                  # ours: the armature and the meshes named
    "use_visible": False,
    "use_active_collection": False,
    "object_types": ["ARMATURE", "MESH"],   # ours: no cameras, lights or empties
    "batch_mode": "OFF",
    # size and axes
    "global_scale": 1.0,
    "apply_unit_scale": True,
    "apply_scale_options": "FBX_SCALE_NONE",
    "use_space_transform": True,
    "bake_space_transform": False,
    "axis_forward": "-Z",
    "axis_up": "Y",
    # skeleton
    "add_leaf_bones": False,                # ours: no end bones the source did not have
    "primary_bone_axis": "Y",
    "secondary_bone_axis": "X",
    "armature_nodetype": "NULL",
    # meshes
    "use_mesh_modifiers": True,
    "use_mesh_modifiers_render": True,
    "use_subsurf": False,
    "use_mesh_edges": False,
    "use_tspace": False,
    "use_triangles": False,
    "colors_type": "SRGB",
    "prioritize_active_color": False,
    "use_custom_props": False,
    # animation and textures
    "bake_anim": False,                     # ours: a character, not a clip
    "path_mode": "RELATIVE",                # ours: textures are files beside the FBX
    "embed_textures": False,
    "use_metadata": True,
}


def fbx_options(*, deform_bones_only: bool, mesh_smooth_type: str) -> dict[str, Any]:
    """Every option of one export, in JSON's types: the table and the two that are settings."""
    return {**FBX_OPTIONS, "use_armature_deform_only": deform_bones_only,
            "mesh_smooth_type": mesh_smooth_type}


def missing_options(options: Collection[str], available: Collection[str]) -> list[str]:
    """Options this Blender's exporter does not have, by name.

    Such an export is refused: leaving the option out would write a file with whatever
    that Blender does instead, under a manifest that names a value it never applied.
    """
    return sorted(set(options) - set(available))
