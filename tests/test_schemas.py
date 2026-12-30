"""The JSON schemas must be valid and must accept and reject what they claim to."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.formats import COORDINATE_SYSTEM, PART_CATEGORIES

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA_FILES = sorted(SCHEMA_DIR.glob("*.schema.json"))


def load(name: str) -> dict:
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    validator = Draft202012Validator(load(schema_name))
    return [error.message for error in validator.iter_errors(document)]


def test_expected_schemas_exist() -> None:
    assert {path.name for path in SCHEMA_FILES} == {
        "approvals.schema.json",
        "attachment-anchors.schema.json",
        "body-reconstruction-report.schema.json",
        "bone-mapping.schema.json",
        "body-fit-report.schema.json",
        "body-fit-request.schema.json",
        "body-reconstruction-binding.schema.json",
        "body-region-approval.schema.json",
        "body-region-approvals.schema.json",
        "body-region-decisions.schema.json",
        "body-template-profile.schema.json",
        "assembly-plan.schema.json",
        "export-manifest.schema.json",
        "validation-approvals.schema.json",
        "character.schema.json",
        "customization-preset.schema.json",
        "customization-result.schema.json",
        "conversion-record.schema.json",
        "deformation-profile.schema.json",
        "intersection-baseline.schema.json",
        "face-apply.schema.json",
        "face-diagnosis.schema.json",
        "face-regions.schema.json",
        "face-repair.schema.json",
        "face-run.schema.json",
        "model-registry.schema.json",
        "inspection-report.schema.json",
        "manifest.schema.json",
        "material-profile.schema.json",
        "material-manifest.schema.json",
        "material-validation.schema.json",
        "parameter-catalog.schema.json",
        "pair-baseline.schema.json",
        "part.schema.json",
        "pose-profile.schema.json",
        "run-report.schema.json",
        "review-decisions.schema.json",
        "segmentation-report.schema.json",
        "segmentation-score.schema.json",
        "skeleton-profile.schema.json",
        "texture-contamination-report.schema.json",
        "texture-contamination-inpaint.schema.json",
        "texture-contamination-repair.schema.json",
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


def test_part_may_say_what_it_is_as_triangles() -> None:
    counts = {"triangle_count": 12, "boundary_edge_count": 0, "non_manifold_edge_count": 0}
    with_counts = {**PART, "schema_version": "1.2",
                   "geometry": {**PART["geometry"], "triangulated": counts}}
    assert errors("part.schema.json", with_counts) == []
    del counts["triangle_count"]
    assert errors("part.schema.json", with_counts)


def test_part_requires_a_rig_entry() -> None:
    without_rig = {key: value for key, value in PART.items() if key != "rig"}
    assert any("rig" in message for message in errors("part.schema.json", without_rig))


def test_report_is_not_a_character_record() -> None:
    """KI-2: an inspection report and a character record are different documents."""
    assert errors("character.schema.json", REPORT)


def test_report_rejects_malformed_hash() -> None:
    broken = {**REPORT, "source": {**REPORT["source"], "sha256": "abc"}}
    assert errors("inspection-report.schema.json", broken)


IDENTITY = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
STRUCTURAL = "sha256:" + "a" * 64
BIND = "sha256:" + "b" * 64

SKELETON = {
    "schema_version": "1.0", "skeleton_profile_id": "skeleton-001",
    "profile_kind": "source", "fingerprint_version": "v2",
    "skeleton_fingerprint": STRUCTURAL, "bind_pose_fingerprint": BIND,
    "coordinate_system": "blender_z_up_neg_y_forward", "unit_scale": 1.0,
    "bones": [{"name": "root", "parent_name": None, "use_deform": True,
               "rest_matrix": IDENTITY}],
}
ASSEMBLY = {
    "schema_version": "1.0", "assembly_id": "assembly-001",
    "compatibility_policy_version": "same-skeleton-v2",
    "target_skeleton_profile_id": "skeleton-001",
    "target_bind_pose_fingerprint": BIND,
    "parts": [{"part_id": "part-0001", "category": "hair", "accepted": True,
               "compatibility_class": "exact", "local_transform": IDENTITY, "reasons": []}],
    "status": "planned",
}
POSE = {
    "schema_version": "1.0", "pose_profile_id": "pose-001",
    "source_asset_id": "asset-0001", "source_asset_sha256": "0" * 64,
    "rig_status": "rigged", "source_pose": "t_pose", "target_pose": "a_pose",
    "normalization_method": "bone_transform", "status": "planned",
    "algorithm_version": "v1",
}


@pytest.mark.parametrize(("schema", "document"), [
    ("skeleton-profile.schema.json", SKELETON),
    ("assembly-plan.schema.json", ASSEMBLY),
    ("pose-profile.schema.json", POSE),
])
def test_rig_and_assembly_contracts_accept_minimal_documents(schema: str, document: dict) -> None:
    assert errors(schema, document) == []


def test_skeleton_profile_requires_bone_hierarchy() -> None:
    broken = {key: value for key, value in SKELETON.items() if key != "bones"}
    assert errors("skeleton-profile.schema.json", broken)


def test_assembly_plan_requires_target_skeleton() -> None:
    broken = {key: value for key, value in ASSEMBLY.items() if key != "target_skeleton_profile_id"}
    assert errors("assembly-plan.schema.json", broken)


def test_pose_profile_targets_a_pose_only() -> None:
    assert errors("pose-profile.schema.json", {**POSE, "target_pose": "t_pose"})
    assert errors("pose-profile.schema.json", {**POSE, "rig_status": "skinned"})


# -- conventions shared by every contract (docs/ARCHITECTURE.md section 7) ------


def test_matrices_are_row_major_4x4_everywhere() -> None:
    flat = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    bone = {**SKELETON["bones"][0], "rest_matrix": flat}
    assert errors("skeleton-profile.schema.json", {**SKELETON, "bones": [bone]})
    part = {**ASSEMBLY["parts"][0], "local_transform": flat}
    assert errors("assembly-plan.schema.json", {**ASSEMBLY, "parts": [part]})
    assert errors("part.schema.json", {**PART, "transform": {"matrix_world": IDENTITY}}) == []


@pytest.mark.parametrize("fingerprint", ["sha256:structural", "a" * 64, "sha256:" + "A" * 64])
def test_fingerprints_have_one_format(fingerprint: str) -> None:
    assert errors("skeleton-profile.schema.json", {**SKELETON, "skeleton_fingerprint": fingerprint})
    assert errors("skeleton-profile.schema.json", {**SKELETON, "bind_pose_fingerprint": fingerprint})
    assert errors("assembly-plan.schema.json",
                  {**ASSEMBLY, "target_bind_pose_fingerprint": fingerprint})
    rig = {"status": "skinned", "skeleton_fingerprint": fingerprint}
    assert errors("part.schema.json", {**PART, "rig": rig})
    profile = {"skeleton_profile_id": "s", "profile_kind": "source",
               "bind_pose_fingerprint": fingerprint}
    assert errors("character.schema.json", {**CHARACTER, "skeleton_profiles": [profile]})


def test_coordinate_system_has_one_name() -> None:
    assert COORDINATE_SYSTEM == "blender_z_up_neg_y_forward"
    wrong = "Blender_Z_UP_Y_FORWARD"
    assert errors("skeleton-profile.schema.json", {**SKELETON, "coordinate_system": wrong})
    assert errors("pose-profile.schema.json", {**POSE, "coordinate_system": wrong})
    assert errors("part.schema.json", {**PART, "transform": {"coordinate_system": wrong}})
    for schema, document in [
        ("skeleton-profile.schema.json", {**SKELETON, "coordinate_system": COORDINATE_SYSTEM}),
        ("pose-profile.schema.json", {**POSE, "coordinate_system": COORDINATE_SYSTEM}),
        ("part.schema.json", {**PART, "transform": {"coordinate_system": COORDINATE_SYSTEM}}),
    ]:
        assert errors(schema, document) == []


def test_pose_labels_are_shared() -> None:
    assert errors("pose-profile.schema.json", {**POSE, "source_pose": "T-Pose"})
    assert errors("skeleton-profile.schema.json", {**SKELETON, "pose_label": "T-Pose"})
    assert errors("part.schema.json", {**PART, "transform": {"pose": "T-Pose"}})
    assert errors("part.schema.json", {**PART, "rig": {"status": "skinned", "pose": "T-Pose"}})
    assert errors("part.schema.json", {**PART, "transform": {"pose": "a_pose"}}) == []
    assert errors("skeleton-profile.schema.json", {**SKELETON, "pose_label": "unknown"}) == []


def test_check_results_use_one_vocabulary() -> None:
    assert errors("pose-profile.schema.json", {**POSE, "status": "pass"})
    assert errors("pose-profile.schema.json", {**POSE, "validation": {"symmetry": "fail"}})
    done = {**POSE, "status": "needs_review",
            "validation": {"symmetry": "passed", "distortion": "needs_review",
                           "self_intersection": "not_run", "weight_integrity": "not_applicable"}}
    assert errors("pose-profile.schema.json", done) == []


def test_categories_in_code_match_the_contracts() -> None:
    part_enum = load("part.schema.json")["properties"]["category"]["enum"]
    plan_enum = load("assembly-plan.schema.json")["properties"]["parts"]["items"][
        "properties"]["category"]["enum"]
    assert list(PART_CATEGORIES) == part_enum == plan_enum


# -- manifest: a stage that failed must not look like one that completed --------

MANIFEST = {
    "schema_version": "1.1",
    "asset_id": "asset-0001",
    "source": {"file_name": "hero.fbx", "format": "fbx", "sha256": "0" * 64},
    "tool": {"name": "modularcharacter", "version": "0.1.0"},
    "updated_at": "2026-12-21T00:00:00+00:00",
    "config": {},
    "stages": {},
    "files": {},
}
FAILED = {"status": "failed", "completed_at": "2026-12-21T00:00:00+00:00", "mode": "objects",
          "export_format": "glb", "error": "Blender crashed", "part_count": 0, "files": []}
COMPLETED = {**FAILED, "status": "completed", "blender_version": "4.5.18 LTS", "part_count": 1,
             "source_polygon_count": 6, "part_polygon_count": 6, "skipped": [],
             "files": ["parts/part-a.glb", "parts/part-a.json"]}


def manifest_with(**stages: dict) -> dict:
    return {**MANIFEST, "stages": stages}


def test_manifest_accepts_completed_failed_and_not_run_stages() -> None:
    for stages in (
        {"extraction": COMPLETED},
        {"extraction": FAILED},
        {"pose_normalization": {"status": "not_run", "reason": "not implemented"}},
    ):
        assert errors("manifest.schema.json", manifest_with(**stages)) == []


def test_failed_extraction_cannot_list_outputs_or_omit_the_error() -> None:
    with_files = {**FAILED, "files": ["parts/part-a.glb"]}
    assert errors("manifest.schema.json", manifest_with(extraction=with_files))
    without_error = {key: value for key, value in FAILED.items() if key != "error"}
    assert errors("manifest.schema.json", manifest_with(extraction=without_error))


def test_completed_extraction_must_account_for_its_polygons() -> None:
    partial = {key: value for key, value in COMPLETED.items() if key != "part_polygon_count"}
    assert errors("manifest.schema.json", manifest_with(extraction=partial))


def test_stage_status_has_one_vocabulary() -> None:
    assert errors("manifest.schema.json", manifest_with(extraction={**COMPLETED, "status": "ok"}))
    assert errors("manifest.schema.json",
                  manifest_with(pose_normalization={"status": "skipped"}))


RUN_REPORT = {
    "schema_version": "1.6", "run_id": "run-0123456789abcdef", "status": "cancelled",
    "stopped_at": "plan", "tool": {"name": "modularcharacter", "version": "0.1.0"},
    "finished_at": "2026-12-24T03:00:00+00:00",
    "inputs": [{"file_name": "hero.fbx", "sha256": "a" * 64}],
    "policy": {"require_pose_profile": True, "require_validated": True, "approvals_used": []},
    "workspaces": [], "plan": None, "next_steps": [],
    "stages": [{"stage": stage, "status": "not_run", "findings": [], "outputs": [],
                "started_at": None, "seconds": None}
               for stage in ("extract", "plan", "assemble", "validate", "export")],
    "stop_request": {"requested_by": "Kim", "requested_at": "2026-12-24T02:59:00+00:00",
                     "note": None, "honoured": True},
}


def test_a_run_report_may_say_that_the_run_was_cancelled_and_who_asked() -> None:
    assert errors("run-report.schema.json", RUN_REPORT) == []
    assert errors("run-report.schema.json", {**RUN_REPORT, "stop_request": None}) == []
    # Reports before 1.6 have no such field and are still accepted.
    earlier = {key: value for key, value in RUN_REPORT.items() if key != "stop_request"}
    log = {"path": "asset-1/logs/extract.log", "sha256": "c" * 64}
    for logs, good in (([], True), ([log], True), ([{**log, "sha256": None}], False)):
        stages = [{**stage, "logs": logs} for stage in RUN_REPORT["stages"]]
        found = errors("run-report.schema.json", {**RUN_REPORT, "schema_version": "1.8",
                                                  "stages": stages})
        assert (found == []) is good
    # Nor do reports before 1.7 say anything of anchors.
    anchors = {"file_name": "anchors.json", "sha256": "b" * 64}
    for said in (None, anchors):
        assert errors("run-report.schema.json", {**RUN_REPORT, "schema_version": "1.7",
                                                 "attachment_anchors": said}) == []
    assert errors("run-report.schema.json", {**RUN_REPORT, "attachment_anchors": {
        **anchors, "path": "somewhere"}})
    # Since 1.9: the chosen parts, or null. An empty choice is no choice.
    for parts, good in ((None, True), (["part-1"], True), ([], False), (["a", "a"], False)):
        found = errors("run-report.schema.json", {**RUN_REPORT, "schema_version": "1.9",
                                                  "chosen_parts": parts})
        assert (found == []) is good
    assert errors("run-report.schema.json", {**earlier, "schema_version": "1.5",
                                             "status": "needs_review"}) == []
    assert errors("run-report.schema.json", {**RUN_REPORT, "status": "queued"})
    for broken in ({"requested_by": "Kim"}, {**RUN_REPORT["stop_request"], "requested_by": ""},
                   {**RUN_REPORT["stop_request"], "honoured": "yes"},
                   {**RUN_REPORT["stop_request"], "pid": 7}):
        assert errors("run-report.schema.json", {**RUN_REPORT, "stop_request": broken})


def test_the_writer_of_run_reports_writes_the_newest_version() -> None:
    from modularcharacter import run_cli

    versions = load("run-report.schema.json")["properties"]["schema_version"]["enum"]
    assert run_cli.SCHEMA_VERSION == versions[-1] == "1.13"


def test_body_reconstruction_report_contract_distinguishes_occlusion_and_missing_geometry() -> None:
    report = {
        "schema_version": "1.0",
        "source": {"asset_id": "asset-0001", "sha256": "0" * 64},
        "reference": {"kind": "body_template", "id": "base-human-v1", "sha256": "1" * 64},
        "regions": [
            {
                "region_id": "left_forearm",
                "status": "clothing_occluded",
                "expected_area": 0.25,
                "observed_area": 0.0,
                "clothing_occluded_area": 0.25,
                "intentionally_internal_area": 0.0,
                "unexplained_missing_area": 0.0,
                "coverage_ratio": 0.0,
                "confidence": 0.9,
                "evidence": [{"kind": "garment_occlusion", "source": "raycast-v1"}],
                "review_reasons": ["body_surface_not_present"],
            },
            {
                "region_id": "right_forearm",
                "status": "missing_geometry",
                "expected_area": 0.24,
                "observed_area": 0.0,
                "clothing_occluded_area": 0.0,
                "intentionally_internal_area": 0.0,
                "unexplained_missing_area": 0.24,
                "coverage_ratio": 0.0,
                "confidence": 0.8,
                "evidence": [{"kind": "topology", "source": "mesh-analysis-v1"}],
                "review_reasons": ["unexplained_surface_gap"],
            },
            {
                "region_id": "torso_inner",
                "status": "intentionally_internal",
                "expected_area": 0.1,
                "observed_area": 0.0,
                "clothing_occluded_area": 0.0,
                "intentionally_internal_area": 0.1,
                "unexplained_missing_area": 0.0,
                "coverage_ratio": 0.0,
                "confidence": 0.95,
                "evidence": [{"kind": "internal_surface", "source": "profile-v1"}],
                "review_reasons": [],
            },
        ],
        "summary": {
            "region_count": 3,
            "review_required": True,
            "review_reasons": ["body_completion_candidates_present"],
        },
    }
    assert errors("body-reconstruction-report.schema.json", report) == []
    broken = {**report, "regions": [{**report["regions"][0], "status": "probably_missing"}]}
    assert errors("body-reconstruction-report.schema.json", broken)

# -- immutable anatomical template profile ------------------------------------

BODY_TEMPLATE = {
    "schema_version": "1.0",
    "template_id": "human-base",
    "template_version": "1.0.0",
    "asset": {"asset_id": "human-base-mesh", "sha256": "a" * 64,
              "media_type": "model/gltf-binary"},
    "coordinate_system": COORDINATE_SYSTEM,
    "unit_scale": 1.0,
    "canonical_orientation": {
        "up_axis": "Z", "forward_axis": "-Y", "handedness": "right",
    },
    "regions": [
        {"region_id": "left_forearm", "surface_area": 0.25,
         "face_indices": [10, 11, 12], "vertex_indices": [20, 21, 22, 23]},
        {"region_id": "right_forearm", "surface_area": 0.24,
         "face_indices": [30, 31, 32], "vertex_indices": [40, 41, 42, 43]},
        {"region_id": "pelvis", "surface_area": 0.5,
         "face_indices": [50, 51, 52], "vertex_indices": [60, 61, 62, 63]},
    ],
    "landmarks": [
        {"landmark_id": "left_elbow", "name": "Left elbow",
         "position": [-0.2, 0.0, 1.4], "confidence": 1.0,
         "region_ids": ["left_forearm"]},
        {"landmark_id": "right_elbow", "name": "Right elbow",
         "position": [0.2, 0.0, 1.4], "confidence": 1.0,
         "region_ids": ["right_forearm"]},
        {"landmark_id": "pelvis_center", "name": "Pelvis center",
         "position": [0.0, 0.0, 0.9], "confidence": 0.95,
         "region_ids": ["pelvis"]},
    ],
}


def test_body_template_profile_accepts_hash_bound_regions_and_landmarks() -> None:
    assert errors("body-template-profile.schema.json", BODY_TEMPLATE) == []


@pytest.mark.parametrize(
    "broken",
    [
        {**BODY_TEMPLATE, "asset": {**BODY_TEMPLATE["asset"], "sha256": "bad"}},
        {**BODY_TEMPLATE, "coordinate_system": "y_up"},
        {**BODY_TEMPLATE, "unit_scale": 0},
        {**BODY_TEMPLATE, "canonical_orientation": {
            **BODY_TEMPLATE["canonical_orientation"], "forward_axis": "+Y"}},
        {**BODY_TEMPLATE, "regions": [{**BODY_TEMPLATE["regions"][0],
                                        "face_indices": [1, 1]}]},
        {**BODY_TEMPLATE, "landmarks": BODY_TEMPLATE["landmarks"][:2]},
        {**BODY_TEMPLATE, "landmarks": [{**BODY_TEMPLATE["landmarks"][0],
                                          "confidence": 1.2},
                                         *BODY_TEMPLATE["landmarks"][1:]]},
    ],
)
def test_body_template_profile_rejects_unreproducible_or_unsafe_metadata(broken: dict) -> None:
    assert errors("body-template-profile.schema.json", broken)
