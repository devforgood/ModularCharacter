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

def test_export_manifest_requires_the_complete_typed_fbx_options() -> None:
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "export-manifest.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert EXPORT_SCHEMA_VERSION == "1.17"
    assert "1.17" in schema["properties"]["schema_version"]["enum"]
    settings_schema = schema["$defs"]["fbx_settings_v17"]
    settings_schema = {
        **settings_schema,
        "properties": {
            **settings_schema["properties"],
            "options": schema["$defs"]["fbx_export_options"],
        },
    }
    validator = Draft202012Validator(settings_schema)
    options = fbx_options(deform_bones_only=True, mesh_smooth_type="FACE")
    settings = {
        "deform_bones_only": True,
        "mesh_smooth_type": "FACE",
        "add_leaf_bones": False,
        "bake_anim": False,
        "object_types": ["ARMATURE", "MESH"],
        "options": options,
    }
    validator.validate(settings)
    missing_axis = {**settings, "options": {key: value for key, value in options.items()
                                            if key != "axis_up"}}
    assert list(validator.iter_errors(missing_axis))
    wrong_type = {**settings, "options": {**options, "apply_unit_scale": "true"}}
    assert list(validator.iter_errors(wrong_type))
    unknown = {**settings, "options": {**options, "new_unknown_option": True}}
    assert list(validator.iter_errors(unknown))
    # The document's own rule applies it to every version that has the table.
    for version, checked in (("1.6", False), ("1.7", True), ("1.8", True), ("1.9", True), ("1.10", True),
                             ("1.11", True), ("1.12", True), ("1.13", True), ("1.14", True), ("1.15", True),
                             ("1.16", True), ("1.17", True)):
        found = Draft202012Validator(schema).iter_errors(
            {"schema_version": version, "fbx_settings": {"nonsense": 1}})
        assert any("fbx_settings" in error.json_path for error in found) is checked, version
    # Historical manifests retain their permissive fbx_settings object schema.
    assert schema["properties"]["fbx_settings"]["type"] == "object"
