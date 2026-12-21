"""The JSON schemas must be valid and must accept and reject what they claim to."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA_FILES = sorted(SCHEMA_DIR.glob("*.schema.json"))


def load(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    validator = Draft202012Validator(load(schema_name))
    return [error.message for error in validator.iter_errors(document)]


def test_expected_schemas_exist() -> None:
    assert {path.name for path in SCHEMA_FILES} == {
        "assembly-plan.schema.json",
        "character.schema.json",
        "inspection-report.schema.json",
        "manifest.schema.json",
        "part.schema.json",
        "pose-profile.schema.json",
        "skeleton-profile.schema.json",
    }


@pytest.mark.parametrize("path", SCHEMA_FILES, ids=lambda path: path.name)
def test_schema_is_valid_draft_2020_12(path: Path) -> None:
    schema = json.loads(path.read_text(encoding="utf-8"))
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"].endswith("/schemas/" + path.name)
    Draft202012Validator.check_schema(schema)


CHARACTER = {
    "schema_version": "1.0",
    "asset_id": "asset-0001",
    "source": {"file_name": "hero.fbx", "format": "fbx"},
    "inspection": {"object_count": 2, "mesh_count": 1},
}

PART = {
    "schema_version": "1.0",
    "part_id": "part-0001",
    "category": "hair",
    "source_asset_id": "asset-0001",
    "geometry": {"vertex_count": 8, "edge_count": 12, "polygon_count": 6},
    "rig": None,
}

REPORT = {
    "schema_version": "1.1",
    "generated_at": "2026-12-21T00:00:00+00:00",
    "source": {"file_name": "hero.fbx", "path": None, "format": "fbx", "sha256": "0" * 64},
    "blender": {"version": "4.5.18 LTS"},
    "scene": {
        "name": "Scene",
        "unit_system": "METRIC",
        "scale_length": 1.0,
        "coordinate_frame": {"up_axis": "Z", "forward_axis": "-Y", "handedness": "right"},
        "object_count": 1,
        "mesh_count": 0,
        "armature_count": 0,
        "material_count": 0,
    },
    "objects": [
        {
            "name": "Empty",
            "type": "EMPTY",
            "parent": None,
            "location_local": [0.0, 0.0, 0.0],
            "rotation_mode": "XYZ",
            "rotation_euler": [0.0, 0.0, 0.0],
            "rotation_quaternion": [1.0, 0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
            "matrix_world": [
                [1.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 1.0],
            ],
            "dimensions_world": [0.0, 0.0, 0.0],
            "bounds_world": None,
            "materials": [],
            "modifiers": [],
            "constraints": [],
            "action": None,
        }
    ],
    "images": [],
    "actions": [],
    "warnings": ["No mesh objects were found."],
}


@pytest.mark.parametrize(
    ("schema_name", "document"),
    [
        ("character.schema.json", CHARACTER),
        ("part.schema.json", PART),
        ("inspection-report.schema.json", REPORT),
    ],
)
def test_minimal_document_is_accepted(schema_name: str, document: dict) -> None:
    assert errors(schema_name, document) == []


@pytest.mark.parametrize(
    ("schema_name", "document", "missing"),
    [
        ("character.schema.json", CHARACTER, "asset_id"),
        ("part.schema.json", PART, "category"),
        ("inspection-report.schema.json", REPORT, "scene"),
    ],
)
def test_missing_required_field_is_rejected(schema_name: str, document: dict, missing: str) -> None:
    broken = {key: value for key, value in document.items() if key != missing}
    assert any(missing in message for message in errors(schema_name, broken))


def test_unknown_part_category_is_rejected() -> None:
    assert errors("part.schema.json", {**PART, "category": "wings"})


def test_refinements_are_subcategories_not_categories() -> None:
    assert errors("part.schema.json", {**PART, "category": "footwear"})
    refined = {**PART, "category": "clothing", "subcategory": "footwear",
               "parent_part_id": "part-0000"}
    assert errors("part.schema.json", refined) == []


def test_part_requires_a_rig_entry() -> None:
    without_rig = {key: value for key, value in PART.items() if key != "rig"}
    assert any("rig" in message for message in errors("part.schema.json", without_rig))


def test_report_is_not_a_character_record() -> None:
    """KI-2: an inspection report and a character record are different documents."""
    assert errors("character.schema.json", REPORT)


def test_report_rejects_malformed_hash() -> None:
    broken = {**REPORT, "source": {**REPORT["source"], "sha256": "abc"}}
    assert errors("inspection-report.schema.json", broken)


SKELETON = {
    "schema_version": "1.0", "skeleton_profile_id": "skeleton-001",
    "profile_kind": "source", "fingerprint_version": "v1",
    "skeleton_fingerprint": "sha256:structural", "bind_pose_fingerprint": "sha256:bind",
    "coordinate_system": "Blender_Z_UP_Y_FORWARD", "unit_scale": 1.0,
    "bones": [{"name": "root", "parent_name": None, "use_deform": True,
               "rest_matrix": [1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}],
}
ASSEMBLY = {
    "schema_version": "1.0", "assembly_id": "assembly-001",
    "compatibility_policy_version": "same-skeleton-v1",
    "target_skeleton_profile_id": "skeleton-001",
    "target_bind_pose_fingerprint": "sha256:bind",
    "parts": [{"part_id": "part-0001", "category": "hair", "accepted": True,
               "compatibility_class": "exact", "reasons": []}],
    "status": "planned",
}

@pytest.mark.parametrize(("schema", "document"), [
    ("skeleton-profile.schema.json", SKELETON),
    ("assembly-plan.schema.json", ASSEMBLY),
])
def test_skeleton_and_assembly_contracts_accept_minimal_documents(schema: str, document: dict) -> None:
    assert errors(schema, document) == []

def test_skeleton_profile_requires_bone_hierarchy() -> None:
    broken = {key: value for key, value in SKELETON.items() if key != "bones"}
    assert errors("skeleton-profile.schema.json", broken)

def test_assembly_plan_requires_target_skeleton() -> None:
    broken = {key: value for key, value in ASSEMBLY.items() if key != "target_skeleton_profile_id"}
    assert errors("assembly-plan.schema.json", broken)


POSE = {
    "schema_version": "1.0", "pose_profile_id": "pose-001",
    "source_asset_id": "asset-0001", "source_asset_sha256": "0" * 64,
    "rig_status": "rigged", "source_pose": "t_pose", "target_pose": "a_pose",
    "normalization_method": "bone_transform", "status": "planned",
    "algorithm_version": "v1",
}


def test_pose_profile_contract_accepts_a_minimal_document() -> None:
    assert errors("pose-profile.schema.json", POSE) == []


def test_pose_profile_targets_a_pose_only() -> None:
    assert errors("pose-profile.schema.json", {**POSE, "target_pose": "t_pose"})
    assert errors("pose-profile.schema.json", {**POSE, "rig_status": "skinned"})

