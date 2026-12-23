"""Every FBX option of an export for Unreal Engine is named."""
from __future__ import annotations

import json

from modularcharacter.core.export.fbx import FBX_OPTIONS, fbx_options, missing_options


def test_one_export_names_the_table_and_the_two_settings() -> None:
    options = fbx_options(deform_bones_only=True, mesh_smooth_type="FACE")
    assert options["use_armature_deform_only"] is True and options["mesh_smooth_type"] == "FACE"
    assert {key: options[key] for key in FBX_OPTIONS} == FBX_OPTIONS
    assert json.loads(json.dumps(options)) == options  # goes into the manifest as it is


def test_axes_and_scale_are_the_ones_the_unreal_import_was_checked_with() -> None:
    """Change one of these and tools/verify_unreal.py has to be run again."""
    assert {key: FBX_OPTIONS[key] for key in (
        "global_scale", "apply_unit_scale", "apply_scale_options", "use_space_transform",
        "bake_space_transform", "axis_forward", "axis_up", "primary_bone_axis",
        "secondary_bone_axis", "armature_nodetype", "add_leaf_bones", "use_tspace",
    )} == {
        "global_scale": 1.0, "apply_unit_scale": True, "apply_scale_options": "FBX_SCALE_NONE",
        "use_space_transform": True, "bake_space_transform": False, "axis_forward": "-Z",
        "axis_up": "Y", "primary_bone_axis": "Y", "secondary_bone_axis": "X",
        "armature_nodetype": "NULL", "add_leaf_bones": False, "use_tspace": False,
    }


def test_an_option_the_exporter_lacks_is_named() -> None:
    options = fbx_options(deform_bones_only=False, mesh_smooth_type="OFF")
    assert missing_options(options, [*options, "filepath"]) == []
    assert missing_options(options, set(options) - {"use_tspace", "axis_up"}) == [
        "axis_up", "use_tspace"]
