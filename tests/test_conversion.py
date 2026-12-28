"""Garment conversions by their records and numbers; no Blender. See docs/CONVERSION.md."""
from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError
from test_compatibility import part, skeleton

from modularcharacter.config import ConversionConfig
from modularcharacter.core.compatibility.gate import (
    assembly_id,
    build_plan,
    evaluate_part,
)
from modularcharacter.core.conversion.record import (
    ConversionError,
    against_author,
    check_conversion,
    comparison_findings,
    crossing_at_rest,
    digest,
    failures,
    findings,
    limb_change,
    place,
    worst_bend,
)
from modularcharacter.core.review.requests import gate_reviews, make_request

SETTINGS = ConversionConfig().model_dump(mode="json")
APPROVAL = {"approval_id": "approval-1", "subject": "conversion", "reviewer": "someone",
            "approved_at": "2026-12-28T00:00:00+00:00", "accepted": [], "kind": "human"}
EARLIER = {**APPROVAL, "approval_id": "approval-0", "subject": "segmentation"}


def converted_part() -> tuple[dict, dict]:
    """A part whose weights were converted for `skeleton()`, and its conversion record."""
    target = skeleton()
    garment = part("part-c", category="clothing")
    garment["file"]["sha256"] = "c" * 64
    garment["rig"]["conversion"] = {"conversion_id": "conversion-1"}
    source = {"asset_id": "asset-s", "part_id": "part-s", "file_sha256": "a" * 64}
    record = {
        "schema_version": "1.0", "conversion_id": "conversion-1", "status": "needs_review",
        "algorithm_version": "weight-transfer-v1", "tool_version": "0",
        "method": "nearest_surface", "scale": {"factor": 1.2}, "reasons": ["Look at it."],
        "source": {**source, "approvals": [EARLIER]},
        "target": {"skeleton_profile_id": target["skeleton_profile_id"],
                   "body": {"asset_id": "asset-b", "part_id": "part-b", "file_sha256": "b" * 64}},
        "output": {"part_id": "part-c", "file_sha256": "c" * 64}}
    return garment, record


def judged(garment: dict, record: dict | None, approved: bool = True, on: dict | None = None):
    entry = evaluate_part(garment, on or skeleton(), conversion=record,
                          approvals={"conversion": APPROVAL} if approved else {})
    return entry["compatibility_class"], entry["reason_codes"], entry["accepted"]


def test_a_converted_part_needs_its_record_and_an_approval_and_is_never_exact() -> None:
    garment, record = converted_part()
    assert judged(garment, record) == ("converted", [], True)
    assert judged(garment, record, approved=False) == (
        "converted", ["conversion_needs_review"], False)
    assert judged(garment, None) == ("unknown", ["conversion_record_missing"], False)
    entry = evaluate_part(garment, skeleton(), conversion=record,
                          approvals={"conversion": APPROVAL})
    assert [item["approval_id"] for item in entry["approvals"]] == ["approval-1", "approval-0"]


@pytest.mark.parametrize(("change", "kind", "code"), [
    ({"schema_version": "2.0"}, "unknown", "conversion_record_unsupported"),
    ({"status": "passed"}, "unknown", "conversion_record_unsupported"),
    ({"status": "failed"}, "incompatible", "conversion_failed"),
    ({"conversion_id": "conversion-2"}, "unknown", "conversion_record_mismatch"),
    ({"output": {"part_id": "part-c", "file_sha256": "d" * 64}}, "unknown",
     "conversion_record_mismatch"),
    ({"output": {"part_id": "part-d", "file_sha256": "c" * 64}}, "unknown",
     "conversion_record_mismatch"),
    ({"output": None}, "unknown", "conversion_record_mismatch"),
    ({"target": {"skeleton_profile_id": "skeleton-other"}}, "unknown",
     "conversion_record_mismatch"),
])
def test_an_approval_does_not_carry_a_record_that_does_not_hold(
    change: dict, kind: str, code: str
) -> None:
    garment, record = converted_part()
    assert judged(garment, {**record, **change}) == (kind, [code], False)


def test_a_part_converted_for_another_skeleton_is_rejected_as_any_other() -> None:
    garment, record = converted_part()
    kind, codes, accepted = judged(garment, record, on=skeleton(tip_x=0.1))
    assert (kind, accepted) == ("incompatible", False) and codes[0] == "bind_pose_mismatch"


def test_a_plan_says_what_was_converted_and_other_plans_keep_their_id() -> None:
    garment, record = converted_part()
    body = part("part-b")
    body["file"]["sha256"] = "b" * 64
    options = {"approvals": {"part-c": {"conversion": APPROVAL}},
               "conversions": {"part-c": record}}
    plan = build_plan([garment, body], skeleton(), **options)
    assert plan["policy"]["conversions_used"] == ["conversion-1"]
    said = " ".join(plan["warnings"])
    assert "are not its author's" in said and "planned without the body" not in said
    body["file"]["sha256"] = "e" * 64
    assert "The body part-b changed" in " ".join(
        build_plan([garment, body], skeleton(), **options)["warnings"])

    plain = build_plan([body], skeleton())
    assert plain["policy"]["accepted_classes"] == ["exact"]
    assert plain["policy"]["conversions_used"] == [] and plain["parts"][0]["conversion"] is None
    assert plain["assembly_id"] == assembly_id(
        plain["target_skeleton_profile_id"], ["part-b"], True)


def test_only_a_conversion_that_needs_review_can_be_approved() -> None:
    _, record = converted_part()
    assert check_conversion(record) == ["Look at it."]
    for status in ("failed", "passed", None):
        with pytest.raises(ConversionError):
            check_conversion({**record, "status": status})


def test_a_record_speaks_for_the_two_files_it_was_made_with_and_no_others() -> None:
    _, record = converted_part()
    pair = {"a": "part-c", "b": "part-b", "face_pairs": 3}
    record["trial"] = {"intersections": [pair]}
    files, target = {"part-b": "b" * 64, "part-c": "c" * 64}, record["target"]
    on = target["skeleton_profile_id"]
    assert crossing_at_rest(record, files, on) == pair
    assert crossing_at_rest(record, files, "skeleton-other") is None
    assert crossing_at_rest(record, files, None) is None
    for part_id in files:
        assert crossing_at_rest(record, {**files, part_id: "d" * 64}, on) is None
    assert crossing_at_rest(record, {"part-x": "b" * 64, "part-c": "c" * 64}, on) is None
    assert crossing_at_rest({**record, "status": "failed"}, files, on) is None
    assert crossing_at_rest({**record, "trial": None}, files, on) is None


def test_the_id_changes_with_every_input() -> None:
    first = ("a", "b", "skeleton-1", SETTINGS, None)
    assert digest(*first) == digest(*copy.deepcopy(first))
    others = [("x", *first[1:]), (first[0], "x", *first[2:]), (*first[:2], "x", *first[3:]),
              (*first[:3], {**SETTINGS, "max_influences": 4}, None), (*first[:4], 1.0)]
    assert len({digest(*first), *(digest(*other) for other in others)}) == 6


def test_the_garment_is_scaled_by_height_and_stands_where_the_target_stands() -> None:
    source, target = skeleton(), skeleton()
    for bone in target["bones"]:        # twice the size and a metre up
        for row in range(3):
            bone["rest_matrix"][row][3] = 2 * bone["rest_matrix"][row][3] + (row == 2)
    ours = {"left_hip": [0.1, 0, 0.3], "right_hip": [-0.1, 0, 0.3]}
    theirs = {"left_hip": [0.5, 0.2, 1.6], "right_hip": [0.1, 0.2, 1.6], "head": [0, 0, 2]}
    placed = place(source, target, ours, theirs)
    assert placed["scale"] == {"factor": pytest.approx(2.0), "from": "skeleton_height",
                               "source_height": 0.5, "target_height": 1.0}
    assert placed["offset"] == pytest.approx([0.3, 0.2, 1.0])
    assert placed["joint_distances"] == {"left_hip": pytest.approx(0.0),
                                         "right_hip": pytest.approx(0.0)}
    given = place(source, target, ours, theirs, 3.0)
    assert given["scale"]["from"] == "given" and given["scale"]["factor"] == 3.0
    for wrong in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ConversionError, match="above 0"):
            place(source, target, ours, theirs, wrong)
    with pytest.raises(ConversionError, match="hip joints of the target"):
        place(source, target, ours, {})


@pytest.mark.parametrize(("before", "after", "change"), [
    ("left_arm", "left_arm", None), ("left_leg", "right_leg", "opposite_side"),
    ("left_arm", "right_leg", "opposite_side"), ("left_arm", "left_leg", "arm_against_leg"),
    ("trunk", "left_leg", "limb_against_trunk"), ("right_arm", "trunk", "limb_against_trunk"),
])
def test_what_kind_of_limb_change(before: str, after: str, change: str | None) -> None:
    assert limb_change(before, after) == change


def measured(**changes) -> dict:
    distances = changes.pop("distances", [0.0, 0.0])
    beyond = [{"mark": mark, "count": sum(one > mark for one in distances), "share": 0.5}
              for mark in SETTINGS["distance_marks"]]
    return {"transfer_distance": {"vertex_count": 2, "median": 0.0, "largest": max(distances),
                                  "beyond": beyond, "inside": {"count": 0, "share": 0.0},
                                  "far_bones": {"Hand": 1}},
            "body_under_garment": {"on_rim_share": 0.0}, **changes}


def test_findings_are_said_from_the_marks_on() -> None:
    def said(scale: float = 1.0, **changes) -> list[str]:
        return [item["code"] for item in findings(measured(**changes), {"factor": scale}, SETTINGS)]

    assert said() == [] and said(1.09) == [] and said(1 / 1.09) == []
    assert said(1.1) == said(1 / 1.1) == ["scale_large"]
    assert said(distances=[0.0, 0.03]) == ["off_the_body"]
    assert said(distances=[0.0, 0.06]) == ["far_vertices", "off_the_body"]
    assert said(body_under_garment={"on_rim_share": 0.06}) == ["body_ends_under_garment"]
    assert said(limb_agreement={"changed": {"opposite_side": 1, "arm_against_leg": 0,
                                            "limb_against_trunk": 2}}
                ) == ["opposite_side", "limb_against_trunk"]


def test_a_broken_file_is_a_failure() -> None:
    good = {"preservation": {"problems": []}, "skeleton_problems": [],
            "weights": {"unweighted_vertices": 0, "max_sum_error": 0.0, "on_other_bones": [],
                        "max_difference": 0.0}}
    trial = {"bend": {"follow_error": {"p": 0.0}, "finite": True}}
    limits = {"weight_sum_tolerance": 1e-4, "follow_tolerance": 1e-4}
    assert failures(good, trial, "p", **limits) == []
    for change in ({"unweighted_vertices": 1}, {"max_sum_error": 0.1}, {"max_difference": 0.1},
                   {"max_sum_error": float("nan")}, {"on_other_bones": ["Helper"]}):
        broken = {**good, "weights": {**good["weights"], **change}}
        assert len(failures(broken, trial, "p", **limits)) == 1, change
    assert failures({**good, "skeleton_problems": ["x"]}, None, "p", **limits)
    assert failures({**good, "preservation": {"problems": ["x"]}}, trial, "p", **limits)
    for bend in ({"follow_error": {}, "finite": True}, {"follow_error": {"p": 1.0}, "finite": True},
                 {"follow_error": {"p": 0.0}, "finite": False}):
        assert len(failures(good, {"bend": bend}, "p", **limits)) == 1


def moved(mesh: str, torn: dict[str, float], poses: dict[str, int], tested: int = 5) -> dict:
    """What `pose_tests` and `compound_pose_tests` say of one mesh."""
    return {"bend": {"bones_tested": tested, "torn_poses": [
                {"bone": bone, "mesh": mesh, "largest_change": change}
                for bone, change in torn.items()]},
            "compound_poses": {"status": "measured", "poses": [
                {"name": name, "meshes": {mesh: {"max_edge_stretch": 2.0, "tears": {
                    "torn": count > 0, "long_changes": count, "largest_change": 0.1}}}}
                for name, count in poses.items()]}}


def test_the_converted_garment_is_put_beside_the_author_s() -> None:
    trial = {**moved("part-c", {"Arm": 0.1, "Neck": 0.3, "Leg": 0.2}, {"crouch": 9, "twist": 0}),
             "author": {"mesh": "Shirt", **moved("Shirt", {"Leg": 0.4, "Hand": 0.1},
                                                 {"crouch": 2}, tested=6)}}
    compared = against_author(trial, "part-c")
    assert compared["bends"] == {
        "bones_tested": {"author": 6, "transferred": 5},
        "torn": {"author": ["Hand", "Leg"], "transferred": ["Arm", "Leg", "Neck"]},
        "torn_only_transferred": ["Arm", "Neck"], "torn_only_author": ["Hand"]}
    assert [(pose["name"], pose["author"] and pose["author"]["long_changes"],
             pose["transferred"]["long_changes"]) for pose in compared["poses"]] == [
        ("crouch", 2, 9), ("twist", None, 0)]
    bends, poses = comparison_findings(compared)
    assert "at 3 bones" in bends["text"] and "at 2. Only with the transferred" in bends["text"]
    assert "crouch (9 against 2)" in poses["text"] and "twist" not in poses["text"]
    assert worst_bend(trial) == "Neck"

    calm = {**moved("part-c", {}, {}), "author": {"mesh": "Shirt", **moved("Shirt", {}, {})}}
    assert comparison_findings(against_author(calm, "part-c")) == []
    assert worst_bend(calm) is None


def test_a_conversion_is_asked_about_in_its_own_workspace() -> None:
    garment, record = converted_part()
    garment["source_asset_id"] = "asset-converted"
    plan = build_plan([garment], skeleton(), conversions={"part-c": record})
    assert gate_reviews(plan) == [("conversion", "asset-converted")]
    garment["pose_status"] = "needs_review"
    plan = build_plan([garment], skeleton(), conversions={"part-c": record})
    assert gate_reviews(plan) == [("pose", "asset-b"), ("conversion", "asset-converted")]
    request = make_request("conversion", "asset-converted", result="needs_review",
                           findings=["Look at it."], files={"conversion.json": "a" * 64})
    assert request["pictures_required"] and request["scope"] == "asset"


def test_settings_are_checked() -> None:
    for wrong in ({"max_influences": 0}, {"min_weight": 1.0}, {"distance_marks": [0.05, 0.02]},
                  {"distance_marks": [0.0, 0.02]}, {"size_ratio_band": 0.9}, {"method": "other"}):
        with pytest.raises(ValidationError):
            ConversionConfig(**wrong)
