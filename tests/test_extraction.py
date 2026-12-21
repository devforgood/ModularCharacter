from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.extraction.parts import (
    build_part_record,
    diagnose,
    make_part_id,
    match_category,
    rig_state,
)
from modularcharacter.core.extraction.split import polygons_by_material, seam_edge_counts
from modularcharacter.core.inspection.topology import island_polygon_counts, weld_by_position

PART_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "part.schema.json"

CUBE_CORNERS = [
    (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
    (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
]
#             bottom        top           front         right         back          left
CUBE_FACES = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]


def test_polygons_by_material_groups_in_slot_order() -> None:
    assert polygons_by_material([1, 0, 1, 2, 0]) == {0: [1, 4], 1: [0, 2], 2: [3]}
    assert polygons_by_material([]) == {}


def test_single_material_has_no_seams() -> None:
    assert seam_edge_counts(CUBE_FACES, [0] * 6) == {0: 0}


def test_seams_are_counted_once_per_edge_for_each_side() -> None:
    # Top and right faces are material 1. They share one edge, so the region's
    # outline is 4 + 4 - 2 = 6 edges, each shared with material 0.
    assert seam_edge_counts(CUBE_FACES, [0, 1, 0, 1, 0, 0]) == {0: 6, 1: 6}


def test_three_materials_meeting_at_edges() -> None:
    counts = seam_edge_counts(CUBE_FACES, [0, 1, 2, 2, 2, 2])
    assert counts == {0: 4, 1: 4, 2: 8}


def test_seams_need_welding_when_vertices_are_split() -> None:
    faces, positions = [], []
    for face in CUBE_FACES:
        start = len(positions)
        positions.extend(CUBE_CORNERS[index] for index in face)
        faces.append(tuple(range(start, start + 4)))
    materials = [0, 1, 0, 1, 0, 0]
    assert seam_edge_counts(faces, materials) == {0: 0, 1: 0}
    mapping = weld_by_position(positions, 1e-5)
    assert seam_edge_counts(faces, materials, mapping) == {0: 6, 1: 6}


def test_island_polygon_counts_largest_first() -> None:
    polygons = [(0, 1, 2), (10, 11, 12), (1, 2, 3), (2, 3, 4)]
    assert island_polygon_counts(polygons) == [3, 1]
    assert island_polygon_counts([]) == []


def test_part_ids_are_stable_distinct_and_file_safe() -> None:
    first = make_part_id("asset-0123456789abcdef", "material", "Suit", "Jacket")
    assert first == make_part_id("asset-0123456789abcdef", "material", "Suit", "Jacket")
    assert first.startswith("part-0123456789abcdef-")
    others = {
        make_part_id("asset-0123456789abcdef", "material", "Suit", "Trim"),
        make_part_id("asset-0123456789abcdef", "object", "Suit", None),
        make_part_id("asset-0123456789abcdef", "material", "SuitJacket", None),
        make_part_id("asset-fedcba9876543210", "material", "Suit", "Jacket"),
    }
    assert first not in others and len(others) == 4
    unicode_id = make_part_id("asset-0123456789abcdef", "object", "머리카락/髪 *?", None)
    assert unicode_id.isascii() and all(c.isalnum() or c == "-" for c in unicode_id)


RULES = [
    {"match": "*hair*", "category": "hair"},
    {"match": "*boot*", "category": "clothing", "subcategory": "footwear",
     "applies_to": "material"},
    {"match": "body", "category": "body", "applies_to": "object"},
]


@pytest.mark.parametrize(
    ("object_name", "material_name", "expected"),
    [
        ("Hair_Long", None, ("hair", None, "*hair*")),
        ("Mesh01", "M_HAIR", ("hair", None, "*hair*")),
        ("Boots", "Leather", ("unknown", None, None)),
        ("Mesh02", "LeftBoot", ("clothing", "footwear", "*boot*")),
        ("BODY", "Skin", ("body", None, "body")),
        ("Mesh03", "body", ("unknown", None, None)),
        ("Mesh04", None, ("unknown", None, None)),
    ],
)
def test_category_rules(object_name: str, material_name: str | None, expected: tuple) -> None:
    assert match_category(RULES, object_name, material_name) == expected


def test_first_matching_rule_wins() -> None:
    rules = [{"match": "*", "category": "clothing"}, {"match": "*hair*", "category": "hair"}]
    assert match_category(rules, "Hair", None) == ("clothing", None, "*")


@pytest.mark.parametrize("category", ["wings", "footwear", "face"])
def test_rule_with_non_canonical_category_is_an_error(category: str) -> None:
    with pytest.raises(ValueError, match=category):
        match_category([{"match": "*", "category": category}], "Mesh", None)


def welded(boundary: int = 0, non_manifold: int = 0) -> dict:
    return {
        "tolerance": 1e-5, "vertex_count": 8, "connected_component_count": 1,
        "boundary_edge_count": boundary, "non_manifold_edge_count": non_manifold,
    }


def raw_part(**geometry_overrides) -> dict:
    """What scripts/blender_extract.py reports for one part."""
    bounds = {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]}
    geometry = {
        "vertex_count": 24, "edge_count": 24, "polygon_count": 6,
        "connected_component_count": 6, "boundary_edge_count": 24, "non_manifold_edge_count": 0,
        "welded": welded(),
        "islands": {"count": 1, "tiny_count": 0, "tiny_threshold": 4, "largest": [6]},
        "cut_boundary_edge_count": 0,
        "bounds_local": bounds,
        "bounds_world": bounds,
    }
    geometry.update(geometry_overrides)
    return {
        "part_id": "part-0123456789abcdef-aaaaaaaa",
        "extraction": {"method": "material", "object_name": "Suit", "material_name": "Jacket"},
        "file": {"path": "parts/part-0123456789abcdef-aaaaaaaa.glb", "format": "glb"},
        "geometry": geometry,
        "transform": {
            "origin": [0.0, 0.0, 0.0],
            "rotation_quaternion": [1.0, 0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
            "matrix_world": [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]],
        },
        "uv_layers": ["UVMap"],
        "vertex_groups": ["Root"],
        "shape_keys": [],
        "materials": ["Jacket"],
        "rig": {
            "armature": "Rig", "parent_bone": None,
            "vertex_count": 24, "weighted_vertex_count": 24,
        },
    }


@pytest.mark.parametrize(
    ("rig", "expected"),
    [
        ({"armature": "Rig", "vertex_count": 8, "weighted_vertex_count": 8}, ("skinned", "valid")),
        ({"armature": "Rig", "vertex_count": 8, "weighted_vertex_count": 5},
         ("skinned", "partial")),
        ({"armature": "Rig", "vertex_count": 8, "weighted_vertex_count": 0},
         ("invalid", "missing")),
        ({"armature": None, "parent_bone": "Hand_R", "vertex_count": 8},
         ("rigid_attached", "missing")),
        ({"armature": None, "parent_bone": None, "vertex_count": 8}, ("unrigged", "missing")),
        ({}, ("unrigged", "missing")),
    ],
)
def test_rig_state(rig: dict, expected: tuple) -> None:
    assert rig_state(rig) == expected


def test_clean_part_has_no_warnings() -> None:
    assert diagnose(raw_part()) == []


def test_diagnostics_separate_cut_edges_from_source_boundaries() -> None:
    warnings = diagnose(raw_part(welded=welded(boundary=10), cut_boundary_edge_count=6))
    assert warnings == [
        "Splitting by material opened 6 boundary edges; the part is not closed there.",
        "Part has 4 open boundary edges from the source mesh.",
    ]


def test_diagnostics_report_non_manifold_and_tiny_islands() -> None:
    raw = raw_part(
        welded=welded(non_manifold=2),
        islands={"count": 5, "tiny_count": 3, "tiny_threshold": 4, "largest": [90, 12, 2, 1, 1]},
    )
    assert diagnose(raw) == [
        "Part has 2 non-manifold edges.",
        "3 of 5 islands have fewer than 4 polygons.",
    ]


def test_diagnostics_report_missing_uvs_materials_and_polygons() -> None:
    raw = raw_part()
    raw["uv_layers"], raw["materials"] = [], []
    assert diagnose(raw) == ["Part has no UV layers.", "Part has no material."]
    assert diagnose(raw_part(polygon_count=0)) == ["Part has no polygons."]


def test_diagnostics_report_weight_problems() -> None:
    raw = raw_part()
    raw["rig"]["weighted_vertex_count"] = 20
    assert diagnose(raw) == ["4 of 24 vertices have no weight on the armature."]
    raw["rig"]["weighted_vertex_count"] = 0
    assert diagnose(raw) == [
        "Part has an armature modifier but no vertex is weighted to its bones."
    ]


def build(raw: dict, **overrides) -> dict:
    options = {
        "asset_id": "asset-0123456789abcdef",
        "source": {"file_name": "hero.fbx", "format": "fbx", "sha256": "0" * 64, "path": None},
        "unit_scale": 1.0,
    }
    options.update(overrides)
    return build_part_record(raw, **options)


def schema_errors(record: dict) -> list[str]:
    schema = json.loads(PART_SCHEMA.read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(record)]


def test_record_is_valid_and_keeps_provenance() -> None:
    record = build(
        raw_part(),
        material_textures={"Jacket": [{"image": "jacket.png", "used_for": ["Base Color"]}]},
        file_sha256="1" * 64,
    )
    assert schema_errors(record) == []
    assert record["schema_version"] == "1.0"
    assert record["source_asset_id"] == "asset-0123456789abcdef"
    assert record["source_objects"] == ["Suit"]
    assert record["source_file_sha256"] == "0" * 64
    assert record["source"] == {"file_name": "hero.fbx", "format": "fbx"}
    assert record["extraction"]["material_name"] == "Jacket"
    assert record["file"]["sha256"] == "1" * 64
    assert record["attributes"]["material_refs"] == ["Jacket"]
    assert record["attributes"]["texture_refs"] == ["jacket.png"]
    assert record["attributes"]["uv_layers"] == ["UVMap"]
    assert record["transform"]["coordinate_system"] == "blender_z_up_neg_y_forward"
    assert record["transform"]["unit_scale"] == 1.0
    assert record["export"] == {"status": "not_exported", "format": None, "path": None}


def test_geometry_uses_welded_counts_for_the_verdict() -> None:
    """The raw part is glTF-style: 6 islands and 24 open edges before welding."""
    geometry = build(raw_part())["geometry"]
    assert geometry["connected_component_count_raw"] == 6
    assert geometry["connected_component_count_welded"] == 1
    assert geometry["boundary_edge_count"] == 0
    assert geometry["boundary_edge_count_raw"] == 24
    assert geometry["is_manifold"] is True
    assert geometry["bounds_world"] == {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]}

    opened = build(raw_part(welded=welded(boundary=4)))
    assert opened["geometry"]["is_manifold"] is False
    assert schema_errors(opened) == []


def test_uncategorised_part_is_flagged_for_review() -> None:
    record = build(raw_part())
    assert record["category"] == "unknown"
    assert record["subcategory"] is None
    assert record["category_source"] == {"method": "unassigned", "rule": None}
    assert record["segmentation"]["review_required"] is True
    assert record["segmentation"]["confidence"] is None
    assert record["segmentation"]["mask_domain"] == "face"


def test_rule_assigns_category_and_subcategory() -> None:
    rules = [{"match": "jack*", "category": "clothing", "subcategory": "jacket"}]
    record = build(raw_part(), category_rules=rules)
    assert record["category"] == "clothing"
    assert record["subcategory"] == "jacket"
    assert record["category_source"] == {"method": "rule", "rule": "jack*"}
    assert record["segmentation"]["review_required"] is False
    assert schema_errors(record) == []


def test_skinned_part_keeps_its_rig_but_is_not_yet_eligible_for_assembly() -> None:
    record = build(raw_part())
    assert record["rig"]["status"] == "skinned"
    assert record["rig"]["armature_id"] == "Rig"
    assert record["rig"]["weight_status"] == "valid"
    assert record["rig"]["skeleton_fingerprint"] is None
    assert record["compatibility"] == {
        "class": "unknown",
        "policy_version": None,
        "accepted_for_same_skeleton_mvp": False,
        "reasons": ["Skeleton profile and fingerprints have not been computed.",
                    "Pose has not been classified or normalized."],
    }


def test_unrigged_part() -> None:
    raw = raw_part()
    raw["rig"] = {"armature": None, "parent_bone": None, "vertex_count": 24,
                  "weighted_vertex_count": 0}
    raw["extraction"] = {"method": "object", "object_name": "Prop", "material_name": None}
    record = build(raw)
    assert record["rig"]["status"] == "unrigged"
    assert record["rig"]["weight_status"] == "missing"
    assert record["compatibility"]["accepted_for_same_skeleton_mvp"] is False
    assert record["compatibility"]["reasons"] == [
        "Part is not rigged.", "Pose has not been classified or normalized."]
    assert record["pose_profile_id"] is None and record["pose_status"] is None
    assert record["segmentation"]["mask_domain"] == "object"
    assert schema_errors(record) == []


def test_part_inherits_the_pose_of_its_asset() -> None:
    passed = build(raw_part(), pose={"pose_profile_id": "pose-1", "label": "a_pose",
                                     "status": "passed"})
    assert (passed["pose_profile_id"], passed["pose_status"]) == ("pose-1", "passed")
    assert passed["transform"]["pose"] == passed["rig"]["pose"] == "a_pose"
    assert len(passed["compatibility"]["reasons"]) == 1  # only the skeleton comparison is open
    assert passed["compatibility"]["accepted_for_same_skeleton_mvp"] is False
    assert schema_errors(passed) == []

    review = build(raw_part(), pose={"pose_profile_id": "pose-2", "label": "t_pose",
                                     "status": "needs_review"})
    assert review["transform"]["pose"] == "t_pose" and review["pose_status"] == "needs_review"
    assert any("needs review" in reason for reason in review["compatibility"]["reasons"])
    assert schema_errors(review) == []
