"""Every FBX option of an export for Unreal Engine is named."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from modularcharacter.core.export.fbx import FBX_OPTIONS, fbx_options, missing_options
from modularcharacter.core.export.naming import EXPORT_SCHEMA_VERSION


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


def test_export_manifest_17_requires_the_complete_typed_fbx_options() -> None:
    schema_path = Path(__file__).resolve().parents[3] / "schemas" / "export-manifest.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert EXPORT_SCHEMA_VERSION == "1.7"
    validator = Draft202012Validator(schema)
    options = fbx_options(deform_bones_only=True, mesh_smooth_type="FACE")
    settings = {
        "deform_bones_only": True,
        "mesh_smooth_type": "FACE",
        "add_leaf_bones": False,
        "bake_anim": False,
        "object_types": ["ARMATURE", "MESH"],
        "options": options,
    }
    # Validate the versioned settings contract independently of unrelated manifest fields.
    contract = {"schema_version": "1.7", "fbx_settings": settings}
    errors = list(validator.iter_errors(contract))
    assert not any(error.validator == "if" for error in errors)
    broken = {**settings, "options": {key: value for key, value in options.items()
                                     if key != "axis_up"}}
    errors = list(validator.iter_errors({
        "schema_version": "1.7", "fbx_settings": broken,
    }))
    assert any("axis_up" in error.message for error in errors)
    wrong_type = {**settings, "options": {**options, "apply_unit_scale": "true"}}
    errors = list(validator.iter_errors({
        "schema_version": "1.7", "fbx_settings": wrong_type,
    }))
    assert errors
    # Historical manifests keep their permissive settings shape.
    assert not list(validator.iter_errors({
        "schema_version": "1.6", "fbx_settings": {},
    }))
