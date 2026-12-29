"""Compatibility gate: which parts may share a target skeleton, and why not."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import UsageError, load_target_profile
from modularcharacter.core.compatibility.gate import (
    POLICY_VERSION,
    REASONS,
    build_plan,
    classify_skeleton,
    compare_sizes,
    difference_text,
    evaluate_part,
)
from modularcharacter.core.extraction.parts import build_part_record
from modularcharacter.core.rigging.fingerprint import (
    build_skeleton_profile,
    profile_rest_matrices,
    structure_difference,
)
from modularcharacter.core.validation.deformation import measured_bones

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def at(x: float, z: float) -> list[list[float]]:
    return [[1.0, 0.0, 0.0, x], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, z], [0.0, 0.0, 0.0, 1.0]]


def skeleton(*, tip: str = "Tip", tip_x: float = 0.0, unit_scale: float = 1.0) -> dict:
    bones = [
        {"name": "Root", "parent": None, "use_deform": True, "matrix_local": at(0.0, 0.0)},
        {"name": tip, "parent": "Root", "use_deform": True, "matrix_local": at(tip_x, 0.5)},
    ]
    return build_skeleton_profile("Rig", bones, IDENTITY, asset_id="asset-t", unit_scale=unit_scale)


def part(
    part_id: str = "part-a",
    *,
    on: dict | None = None,
    armature: str | None = "Rig",
    weighted: int = 8,
    parent_bone: str | None = None,
    category: str = "body",
    unit_scale: float | None = 1.0,
    pose_profile_id: str | None = "pose-1",
    pose_label: str = "a_pose",
    pose_status: str = "passed",
) -> dict:
    """A part record as extraction writes it, skinned to the skeleton `on`."""
    bounds = {"min": [0.0, 0.0, 0.0], "max": [1.0, 1.0, 1.0]}
    welded = {"tolerance": 1e-5, "vertex_count": 8, "connected_component_count": 1,
              "boundary_edge_count": 0, "non_manifold_edge_count": 0}
    raw = {
        "part_id": part_id,
        "extraction": {"method": "object", "object_name": "Body", "material_name": None},
        "file": {"path": f"parts/{part_id}.glb", "format": "glb"},
        "geometry": {"vertex_count": 8, "edge_count": 12, "polygon_count": 6,
                     "connected_component_count": 1, "boundary_edge_count": 0,
                     "non_manifold_edge_count": 0, "welded": welded,
                     "bounds_local": bounds, "bounds_world": bounds},
        "transform": {"origin": [0.0, 0.0, 0.0], "rotation_quaternion": [1.0, 0.0, 0.0, 0.0],
                      "scale": [1.0, 1.0, 1.0], "matrix_world": IDENTITY},
        "uv_layers": ["UVMap"], "vertex_groups": ["Root"], "shape_keys": [], "materials": ["Skin"],
        "rig": {"armature": armature, "parent_bone": parent_bone,
                "vertex_count": 8, "weighted_vertex_count": weighted},
    }
    record = build_part_record(
        raw, asset_id="asset-p",
        source={"file_name": "hero.fbx", "format": "fbx", "sha256": "0" * 64},
        unit_scale=unit_scale,
        category_rules=[{"match": "body", "category": category}] if category != "unknown" else [],
        skeleton_profiles={"Rig": on if on is not None else skeleton()},
        pose=({"pose_profile_id": pose_profile_id, "label": pose_label, "status": pose_status}
              if pose_profile_id else None),
    )
    return record


def codes(record: dict, target: dict | None = None, **options) -> tuple[str, list[str], bool]:
    entry = evaluate_part(record, target or skeleton(), **options)
    return entry["compatibility_class"], entry["reason_codes"], entry["accepted"]


def test_part_on_the_same_skeleton_is_accepted() -> None:
    entry = evaluate_part(part(), skeleton())
    assert entry["compatibility_class"] == "exact" and entry["accepted"] is True
    assert entry["reason_codes"] == [] and entry["reasons"] == []
    assert entry["attachment_anchor"] == "skeleton"
    assert entry["local_transform"] == IDENTITY


@pytest.mark.parametrize(("record", "expected_class", "expected_codes"), [
    (part(on=skeleton(tip_x=0.1)), "incompatible", ["bind_pose_mismatch"]),
    (part(on=skeleton(tip="Head")), "incompatible",
     ["skeleton_structure_mismatch", "bind_pose_mismatch"]),
    (part(weighted=0), "incompatible", ["weights_missing"]),
    (part(armature=None), "unknown", ["not_rigged"]),
    (part(armature=None, parent_bone="Tip"), "unknown", ["rigid_attachment_unsupported"]),
    (part(weighted=5), "exact", ["weights_partial"]),
    (part(category="unknown"), "exact", ["category_unknown"]),
    (part(unit_scale=None), "exact", ["unit_scale_unknown"]),
    (part(unit_scale=0.01), "exact", ["unit_scale_mismatch"]),
    (part(pose_profile_id=None), "exact", ["pose_unknown"]),
    (part(pose_status="needs_review"), "exact", ["pose_not_validated"]),
    (part(pose_label="t_pose"), "exact", ["pose_not_target"]),
    (part(pose_label="unknown", pose_status="needs_review"), "exact", ["pose_not_validated"]),
])
def test_everything_else_is_rejected_with_a_reason(
    record: dict, expected_class: str, expected_codes: list[str]
) -> None:
    assert codes(record) == (expected_class, expected_codes, False)


def test_a_rejection_names_the_bones_that_differ() -> None:
    other = skeleton(tip="Head")
    entry = evaluate_part(part(on=other), skeleton(), skeleton=other)
    # The same verdict as without the profile; only more is said of it.
    assert entry["reason_codes"] == ["skeleton_structure_mismatch", "bind_pose_mismatch"]
    assert entry["skeleton_difference"] == {"missing": ["Tip"], "extra": ["Head"],
                                            "reparented": []}
    assert difference_text(entry) == "Deform bones: missing 1 (Tip); not in the target 1 (Head)."
    unsaid = evaluate_part(part(on=other), skeleton())
    assert unsaid["skeleton_difference"] is None and difference_text(unsaid) is None
    assert unsaid["reason_codes"] == entry["reason_codes"]

    far = skeleton(tip_x=0.1)
    entry = evaluate_part(part(on=far), skeleton(), rest=profile_rest_matrices(far), skeleton=far)
    assert entry["skeleton_difference"] is None
    assert entry["bind_pose_match"]["bone"] == "Tip"
    assert entry["bind_pose_match"]["target_height"] == 0.5
    said = difference_text(entry)
    assert said is not None and "0.1 scene units apart (20.00%" in said and "at Tip" in said
    same = evaluate_part(part(), skeleton(), skeleton=skeleton())
    assert same["accepted"] and same["skeleton_difference"] is None
    assert difference_text(same) is None


def limbs(hand_on: str = "Spine", *, scale: float = 1.0, more: tuple = ()) -> dict:
    """Three bones one above the other, and `more` as (name, parent, x, z)."""
    placed = [("Root", None, 0.0, 0.0), ("Spine", "Root", 0.0, 0.5), ("Hand", hand_on, 0.0, 0.8),
              *more]
    return build_skeleton_profile(
        "Rig", [{"name": name, "parent": parent, "use_deform": True,
                 "matrix_local": at(x * scale, z * scale)} for name, parent, x, z in placed],
        IDENTITY, asset_id="asset-t", unit_scale=1.0)


def test_a_bone_on_another_parent_is_told_from_the_profiles() -> None:
    other = limbs("Root")
    entry = evaluate_part(part(on=other), limbs(), skeleton=other)
    assert entry["reason_codes"] == ["skeleton_structure_mismatch"]
    assert entry["skeleton_difference"] == {"missing": [], "extra": [], "reparented": [
        {"bone": "Hand", "parent": "Root", "target_parent": "Spine"}]}
    assert difference_text(entry) == (
        "Deform bones: on another parent 1 (Hand on Root, in the target on Spine).")


@pytest.mark.parametrize(("scale", "said"), [
    (1.0, False), (1.05, False), (1 / 1.05, False), (1.2, True), (1 / 1.2, True), (2.0, True)])
def test_a_skeleton_of_another_size_is_told(scale: float, said: bool) -> None:
    other = limbs(scale=scale)
    entry = evaluate_part(part(on=other), limbs(), rest=profile_rest_matrices(other),
                          skeleton=other)
    assert entry["skeleton_size"] == {
        "height": pytest.approx(0.8 * scale, abs=1e-6), "target_height": 0.8,
        "ratio": pytest.approx(scale, abs=1e-5)}
    assert entry["accepted"] is (scale == 1.0)
    expected = ["bind_pose_mismatch"] if scale != 1.0 else []
    assert entry["reason_codes"] == expected + (["skeleton_size_mismatch"] if said else [])
    assert ("times as high" in (difference_text(entry) or "")) is said


def test_the_size_is_told_beside_the_bones_that_differ() -> None:
    other = limbs("Root", scale=2.0)
    entry = evaluate_part(part(on=other), limbs(), skeleton=other)
    assert entry["reason_codes"] == [
        "skeleton_structure_mismatch", "bind_pose_mismatch", "skeleton_size_mismatch"]
    said = difference_text(entry)
    assert said is not None and said.startswith("Deform bones: ") and said.endswith(
        "The skeleton is 2 times as high as the target's (1.6 against 0.8 scene units).")


def test_no_size_is_given_where_no_skeleton_was_compared() -> None:
    other = limbs(scale=2.0)
    # The verdict without the profile is the one it always was.
    unsaid = evaluate_part(part(on=other), limbs())
    assert unsaid["skeleton_size"] is None and unsaid["reason_codes"] == ["bind_pose_mismatch"]
    rigid = evaluate_part(part(armature=None), limbs(), skeleton=other)
    assert rigid["skeleton_size"] is None and rigid["reason_codes"] == ["not_rigged"]
    flat = build_skeleton_profile("Rig", [{"name": "Root", "parent": None, "use_deform": True,
                                           "matrix_local": at(0.0, 0.0)}],
                                  IDENTITY, asset_id="asset-t", unit_scale=1.0)
    assert compare_sizes(flat, limbs()) is None and compare_sizes(limbs(), flat) is None


def test_far_points_are_no_part_of_the_height_and_far_feet_are() -> None:
    # Most bones in the face, as on some real rigs: the usual distance from the middle is
    # small, and the feet are many times as far away as that.
    face = tuple((f"Face{n}", "Hand", 0.05 * (n % 5 - 2), 1.5 + 0.05 * (n % 4))
                 for n in range(40))
    legs = tuple((f"Leg{n}", f"Leg{n - 1}" if n else "Root", 0.1, 1.2 - 0.3 * n) for n in range(5))
    whole = limbs(more=(*face, *legs))
    heads = {bone["name"]: [row[3] for row in bone["rest_matrix"][:3]] for bone in whole["bones"]}
    parents = {bone["name"]: bone["parent_name"] for bone in whole["bones"]}
    assert "Leg4" not in measured_bones(parents, (), heads)
    assert compare_sizes(whole, limbs())["height"] == pytest.approx(1.65, abs=1e-6)
    shots = limbs(more=(*face, *legs, ("Shots", "Root", 0.0, -22.0)))
    assert compare_sizes(shots, whole)["ratio"] == 1.0


def test_a_bone_on_another_parent_is_told_and_long_lists_are_cut() -> None:
    def bones(parent: str, *more: str) -> list[dict]:
        return [{"name": name, "parent": on, "use_deform": True} for name, on in
                [("Root", None), ("Spine", "Root"), ("Hand", parent), *((n, "Root") for n in more)]]

    found = structure_difference(bones("Root", *(f"Extra{n}" for n in range(9))), bones("Spine"))
    assert found["missing"] == [] and len(found["extra"]) == 9
    assert found["reparented"] == [{"bone": "Hand", "parent": "Root", "target_parent": "Spine"}]
    said = difference_text({"reason_codes": ["skeleton_structure_mismatch"],
                            "skeleton_difference": found})
    assert said is not None and "Extra5 and 3 more" in said and "Extra6" not in said
    assert "Hand on Root, in the target on Spine" in said
    assert structure_difference(bones("Root"), bones("Root")) == {
        "missing": [], "extra": [], "reparented": []}


def test_a_bind_pose_a_little_off_is_compared_by_its_rest_transforms() -> None:
    """The same rig from another file: its fingerprint may differ, its bones do not."""
    near = skeleton(tip_x=0.00005 + 7e-6)
    target = skeleton(tip_x=0.00005 - 1e-6)
    assert near["bind_pose_fingerprint"] != target["bind_pose_fingerprint"]
    rest = profile_rest_matrices(near)
    entry = evaluate_part(part(on=near), target, rest=rest)
    assert entry["accepted"] and entry["bind_pose_match"]["by"] == "tolerance"
    assert entry["bind_pose_match"]["position_error"] == pytest.approx(8e-6)
    # Without the rest transforms only the fingerprint can say, and it says no.
    assert codes(part(on=near), target)[:2] == ("incompatible", ["bind_pose_mismatch"])
    far = skeleton(tip_x=0.1)
    entry = evaluate_part(part(on=far), target, rest=profile_rest_matrices(far))
    assert entry["reason_codes"] == ["bind_pose_mismatch"]
    assert entry["bind_pose_match"]["position_error"] == pytest.approx(0.1, abs=1e-4)
    assert evaluate_part(part(), skeleton())["bind_pose_match"] == {"by": "fingerprint"}


def test_reasons_accumulate() -> None:
    record = part(on=skeleton(tip_x=0.1), category="unknown", pose_profile_id=None, weighted=5)
    assert codes(record) == (
        "incompatible",
        ["bind_pose_mismatch", "category_unknown", "weights_partial", "pose_unknown"],
        False,
    )


def test_missing_evidence_is_unknown_not_compatible() -> None:
    no_prints = part()
    no_prints["rig"]["bind_pose_fingerprint"] = None
    assert codes(no_prints)[:2] == ("unknown", ["fingerprints_missing"])

    other_version = part()
    other_version["rig"]["fingerprint_version"] = "v-other"
    assert codes(other_version)[:2] == ("unknown", ["fingerprint_version_mismatch"])

    # Records that agree on a version the tool no longer computes: the assembler
    # would fingerprint the files anew and find another skeleton.
    old_part, old_target = part(), skeleton()
    old_part["rig"]["fingerprint_version"] = old_target["fingerprint_version"] = "v1"
    found = build_plan([old_part], old_target)
    assert found["status"] == "rejected"
    assert found["parts"][0]["reason_codes"] == ["fingerprint_version_unsupported"]
    assert found["parts"][0]["compatibility_class"] == "unknown"

    no_rig = part()
    no_rig["rig"] = None
    assert codes(no_rig)[:2] == ("unknown", ["rig_status_unknown"])

    empty_target = skeleton()
    for bone in empty_target["bones"]:
        bone["use_deform"] = False
    assert classify_skeleton(part(), empty_target) == ("unknown", ["target_fingerprints_missing"])


def test_coordinate_system_must_be_known_and_equal() -> None:
    record = part()
    record["transform"]["coordinate_system"] = None
    assert codes(record)[1] == ["coordinate_system_unknown"]
    other = skeleton()
    other["coordinate_system"] = "unreal_z_up_x_forward"
    assert codes(part(), other)[1] == ["coordinate_system_mismatch"]


def test_part_file_state_is_a_requirement() -> None:
    assert codes(part(), file_state="ok")[2] is True
    assert codes(part(), file_state="missing")[1] == ["part_file_missing"]
    assert codes(part(), file_state="changed")[1] == ["part_file_changed"]


def test_unknown_pose_is_allowed_only_on_request_and_recorded() -> None:
    record = part(pose_profile_id=None)
    assert codes(record, require_pose_profile=False) == ("exact", [], True)
    plan = build_plan([record], skeleton(), require_pose_profile=False)
    assert plan["status"] == "planned"
    assert plan["policy"] == {"accepted_classes": ["exact"], "require_pose_profile": False,
                              "experimental_override": True, "approvals_used": [],
                              "conversions_used": []}
    assert any("not a production assembly" in warning for warning in plan["warnings"])
    assert codes(part(pose_label="t_pose"), require_pose_profile=False)[2] is True
    strict = build_plan([record], skeleton())
    assert strict["status"] == "rejected" and strict["warnings"] == []
    assert strict["policy"]["experimental_override"] is False
    assert strict["assembly_id"] != plan["assembly_id"]


def test_one_rejected_part_rejects_the_plan() -> None:
    good, bad = part("part-a"), part("part-b", on=skeleton(tip_x=0.1))
    plan = build_plan([bad, good], skeleton())
    assert plan["status"] == "rejected"
    assert plan["summary"] == {"part_count": 2, "accepted": 1, "rejected": 1}
    assert [entry["part_id"] for entry in plan["parts"]] == ["part-a", "part-b"]
    assert [entry["accepted"] for entry in plan["parts"]] == [True, False]
    assert build_plan([good], skeleton())["status"] == "planned"


def test_empty_plan_is_rejected() -> None:
    plan = build_plan([], skeleton())
    assert plan["status"] == "rejected" and plan["warnings"] == ["No parts were given."]


def test_plan_is_deterministic_and_names_its_target() -> None:
    target = skeleton()
    first = build_plan([part("part-a"), part("part-b")], target)
    second = build_plan([part("part-b"), part("part-a")], target)
    assert first == second
    assert first["compatibility_policy_version"] == POLICY_VERSION
    assert first["target_skeleton_profile_id"] == target["skeleton_profile_id"]
    assert first["target_bind_pose_fingerprint"] == target["bind_pose_fingerprint"]
    assert build_plan([part("part-a")], target)["assembly_id"] != first["assembly_id"]


def test_duplicate_part_is_an_error() -> None:
    with pytest.raises(ValueError, match="more than once"):
        build_plan([part("part-a"), part("part-a")], skeleton())


def test_one_file_under_two_ids_is_an_error_unless_anchors_place_the_copies() -> None:
    def rigid(part_id: str) -> dict:
        return {**part(part_id, armature=None), "file": {"path": "x.blend", "sha256": "a" * 64}}

    body, copies = part("part-c"), [rigid("part-a"), rigid("part-b")]
    with pytest.raises(ValueError, match="more than once: part-a and part-b"):
        build_plan([body, *copies], skeleton())
    anchor = {"bone": "Hips"}
    with pytest.raises(ValueError, match="more than once"):
        build_plan([body, *copies, rigid("part-d")], skeleton(), anchors={"part-a": anchor})


@pytest.mark.parametrize("parts", [
    [],
    [part()],
    [part("part-a"), part("part-b", armature=None), part("part-c", on=skeleton(tip="Head"))],
    [part("part-a"), part("part-d", on=limbs(scale=2.0))],
])
def test_plan_matches_the_schema(parts: list[dict]) -> None:
    schema = json.loads((SCHEMAS / "assembly-plan.schema.json").read_text(encoding="utf-8"))
    plan = build_plan(parts, skeleton(), skeletons={"part-a": skeleton(),
                                                    "part-d": limbs(scale=2.0)})
    assert [error.message for error in Draft202012Validator(schema).iter_errors(plan)] == []
    for entry in plan["parts"]:
        assert entry["accepted"] == (not entry["reason_codes"])
        assert len(entry["reasons"]) == len(entry["reason_codes"])
        assert set(entry["reason_codes"]) <= set(REASONS)


def test_a_garment_somebody_mapped_is_convertible_and_no_more_accepted() -> None:
    other = skeleton(tip="Head")

    def judged(category: str, on: dict, mapped: tuple = ("part-a",)) -> tuple[str, list[str]]:
        plan = build_plan([part("part-a", on=on, category=category)], skeleton(), mapped=mapped)
        [entry] = plan["parts"]
        assert entry["accepted"] == (not entry["reason_codes"])
        return entry["compatibility_class"], entry["reason_codes"]

    assert judged("clothing", other, ()) == (
        "incompatible", ["skeleton_structure_mismatch", "bind_pose_mismatch"])
    assert judged("clothing", other) == ("convertible", [
        "skeleton_structure_mismatch", "bind_pose_mismatch", "conversion_required"])
    # Only a garment is converted, and one with the target's bones takes no mapping.
    assert judged("body", other)[0] == "incompatible"
    assert judged("clothing", skeleton(tip_x=0.3)) == ("incompatible", ["bind_pose_mismatch"])
    assert judged("clothing", skeleton()) == ("exact", [])


def segmented(**changes) -> dict:
    """A part cut out of a mesh by face labels, as `segment --separate` records it."""
    record = part(category="clothing")
    record["segmentation"] = {
        "method": "topology_only", "model": None, "confidence": 0.95, "mask_domain": "face",
        "label": "clothing", "review_required": False, "review_reasons": [],
        "preservation": {"result": "passed", "checks": ["uvs"], "not_checked": []}}
    record["segmentation"].update(changes)
    return record


def test_a_segmented_part_nothing_sent_to_review_is_accepted() -> None:
    assert codes(segmented()) == ("exact", [], True)


@pytest.mark.parametrize("changes", [
    {"review_required": True, "review_reasons": ["low_confidence"]},
    {"preservation": {"result": "failed", "checks": ["uvs"], "not_checked": []}},
    {"preservation": None},
])
def test_a_segmented_part_that_needs_review_is_rejected(changes: dict) -> None:
    assert codes(segmented(**changes)) == ("exact", ["segmentation_needs_review"], False)


def test_a_segmented_part_that_does_not_say_is_rejected() -> None:
    record = segmented()
    del record["segmentation"]["review_required"]
    assert codes(record) == ("exact", ["segmentation_needs_review"], False)


def test_the_pose_is_required_of_segmented_parts_as_of_any_other() -> None:
    record = segmented()
    record["pose_profile_id"] = None
    assert codes(record) == ("exact", ["pose_unknown"], False)


def test_extracted_parts_are_judged_as_before() -> None:
    # Extraction marks a part it could not name for review; that is `category_unknown`.
    record = part(category="unknown")
    assert record["segmentation"]["review_required"]
    assert codes(record) == ("exact", ["category_unknown"], False)
    assert "segmentation_needs_review" in REASONS


def test_an_asset_without_a_skeleton_is_told_so(tmp_path: Path) -> None:
    (tmp_path / "character.json").write_text('{"skeleton_profiles": []}', encoding="utf-8")
    with pytest.raises(UsageError, match="has no skeleton.*bones and weights first"):
        load_target_profile(tmp_path)
