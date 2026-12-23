"""Anchors of rigid parts: reading them, placing with them, and what the gate says."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_compatibility import IDENTITY, part, skeleton
from test_validation import judge, measured

from modularcharacter.core.assembly.anchors import (
    AnchorError,
    bone_frame,
    parse_anchors,
    scene_transform,
)
from modularcharacter.core.compatibility.gate import build_plan
from modularcharacter.core.rigging.fingerprint import multiply

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
MOVED = [[1.0, 0.0, 0.0, 0.1], [0.0, 1.0, 0.0, 0.2], [0.0, 0.0, 1.0, 0.3], [0.0, 0.0, 0.0, 1.0]]


def schema_errors(name: str, document: dict) -> list[str]:
    schema = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def anchor(**changes) -> dict:
    return {"bone": "Tip", "space": "bone", "transform": MOVED, "note": None, **changes}


def document(*anchors: dict, target: str = "skeleton-1") -> dict:
    return {"schema_version": "1.0", "target_skeleton_profile_id": target,
            "anchors": list(anchors) or [{"part_id": "part-h", **anchor()}]}


def helmet(part_id: str = "part-h", **options) -> dict:
    return part(part_id, armature=None, weighted=0, category="accessory",
                **{"pose_profile_id": None, **options})


def close(a, b, tolerance: float = 1e-9) -> bool:
    return all(abs(x - y) <= tolerance for left, right in zip(a, b, strict=True)
               for x, y in zip(left, right, strict=True))


# -- the file


def test_a_sound_file_is_read_and_matches_its_schema() -> None:
    found = document()
    assert schema_errors("attachment-anchors.schema.json", found) == []
    assert parse_anchors(found, "skeleton-1") == {"part-h": anchor()}


MIRROR = [[-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
SHEAR = [[1, 0.1, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
FLAT = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 0], [0, 0, 0, 1]]
COLUMNS_FIRST = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0.1, 0.2, 0.3, 1]]
NOT_A_NUMBER = [[1, 0, 0, math.nan], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


@pytest.mark.parametrize(("transform", "text"), [
    (MIRROR, "mirrors"), (SHEAR, "sheared"), (FLAT, "flattens"), (COLUMNS_FIRST, "rows first"),
    (NOT_A_NUMBER, "finite"), ([1.0] * 16, "four rows"), (None, "four rows"),
])
def test_a_transform_no_object_can_have_is_refused(transform, text: str) -> None:
    with pytest.raises(AnchorError, match=text):
        parse_anchors(document({"part_id": "part-h", **anchor(transform=transform)}), "skeleton-1")


@pytest.mark.parametrize(("broken", "text"), [
    ({**document(), "schema_version": "2.0"}, "schema_version"),
    ({**document(), "extra": 1}, "unknown entries extra"),
    (document(target="skeleton-2"), "for skeleton skeleton-2"),
    ({**document(), "anchors": []}, "no anchors"),
    (document({"part_id": "part-h", **anchor(space="world")}), "expected bone or scene"),
    (document({"part_id": "part-h", **anchor(bone="")}), "bone is not a name"),
    (document({"part_id": "part-h", **anchor()}, {"part_id": "part-h", **anchor()}),
     "more than one anchor"),
    (document({"part_id": "part-h", **anchor(), "tranform": MOVED}), "unknown entries tranform"),
    ([], "not a JSON object"),
])
def test_a_file_that_does_not_say_everything_is_refused(broken, text: str) -> None:
    with pytest.raises(AnchorError, match=text):
        parse_anchors(broken, "skeleton-1")


@pytest.mark.parametrize("missing", ["part_id", "bone", "space", "transform"])
def test_nothing_is_filled_in(missing: str) -> None:
    incomplete = {"part_id": "part-h", **anchor()}
    del incomplete[missing]
    with pytest.raises(AnchorError, match=f"does not say {missing}"):
        parse_anchors(document(incomplete), "skeleton-1")
    assert schema_errors("attachment-anchors.schema.json", document(incomplete))


# -- the place

# A bone that points along scene X, a hundred times larger under an armature at 0.01.
SIDEWAYS = [[0.0, 0.01, 0.0, 1.0], [0.0, 0.0, 0.01, 2.0], [0.01, 0.0, 0.0, 3.0]]


def test_the_bone_frame_has_unit_axes_whatever_the_rig_is_scaled_by() -> None:
    frame = bone_frame(SIDEWAYS)
    assert close(frame, [[0, 1, 0, 1], [0, 0, 1, 2], [1, 0, 0, 3], [0, 0, 0, 1]])
    larger = [[value * 100 for value in row[:3]] + row[3:] for row in SIDEWAYS]
    assert close(bone_frame(larger), frame)


def test_a_transform_is_applied_in_the_space_it_names() -> None:
    rests = {"Tip": SIDEWAYS}
    # 0.1 along the bone's X is up here, 0.2 along the bone is scene X, 0.3 is scene Y.
    assert close(scene_transform(anchor(), rests),
                 [[0, 1, 0, 1.2], [0, 0, 1, 2.3], [1, 0, 0, 3.1], [0, 0, 0, 1]])
    assert scene_transform(anchor(space="scene"), rests) == MOVED


def test_rounded_numbers_come_out_at_right_angles_and_keep_their_scale() -> None:
    s = 0.707  # of 0.70711: three decimals, at twice the size
    given = [[2 * s, -2 * s, 0, 0], [2 * s, 2 * s + 0.001, 0, 0], [0, 0, 2, 0], [0, 0, 0, 1]]
    found = scene_transform(anchor(space="scene", transform=given), {})
    columns = [[found[row][column] for row in range(3)] for column in range(3)]
    for a, b in ((0, 1), (1, 2), (0, 2)):
        assert abs(sum(x * y for x, y in zip(columns[a], columns[b], strict=True))) < 1e-8
    assert close(found, given, 2e-3)


# -- the gate


def test_an_anchor_admits_a_rigid_part_and_says_where_it_goes() -> None:
    plan = build_plan([part(), helmet()], skeleton(), anchors={"part-h": anchor(note="on top")})
    assert plan["status"] == "planned"
    body, placed = plan["parts"]
    assert body["attachment_anchor"] == "skeleton" and body["anchor"] is None
    assert placed["compatibility_class"] == "anchored"
    assert placed["attachment_anchor"] == "bone" and placed["anchor"] == anchor(note="on top")
    assert close(placed["local_transform"], multiply(  # Tip rests at 0.5, unturned
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0.5], [0, 0, 0, 1]], MOVED))
    assert plan["policy"]["accepted_classes"] == ["exact", "anchored"]
    assert any("placed by anchors a person gave" in warning for warning in plan["warnings"])
    assert schema_errors("assembly-plan.schema.json", plan) == []


@pytest.mark.parametrize(("options", "code"), [
    ({}, "not_rigged"), ({"parent_bone": "Tip"}, "rigid_attachment_unsupported"),
])
def test_without_an_anchor_a_rigid_part_stops_the_plan_as_before(options: dict, code: str) -> None:
    """Not even the bone a part was parented to is taken for an anchor."""
    plan = build_plan([part(), helmet(**options)], skeleton(), require_pose_profile=False)
    assert plan["status"] == "rejected"
    entry = plan["parts"][1]
    assert entry["reason_codes"] == [code] and entry["compatibility_class"] == "unknown"
    assert entry["attachment_anchor"] is entry["anchor"] is entry["local_transform"] is None
    assert plan["policy"]["accepted_classes"] == ["exact"]
    given = build_plan([part(), helmet(**options)], skeleton(), anchors={"part-h": anchor()})
    assert given["status"] == "planned"


def test_an_anchor_does_not_move_a_part_that_has_its_own_binding() -> None:
    for record in (part("part-h"), part("part-h", weighted=0), part("part-h", weighted=5)):
        plan = build_plan([part(), record], skeleton(), anchors={"part-h": anchor()})
        assert plan["status"] == "rejected"
        assert "anchor_not_applicable" in plan["parts"][1]["reason_codes"]
        assert schema_errors("assembly-plan.schema.json", plan) == []


def test_an_anchor_needs_a_deform_bone_and_a_skeleton_to_hang_on() -> None:
    def codes(target: dict, records: list, **changes) -> list[str]:
        plan = build_plan(records, target, anchors={"part-h": anchor(**changes)})
        assert plan["status"] == "rejected"
        assert schema_errors("assembly-plan.schema.json", plan) == []
        return plan["parts"][-1]["reason_codes"]

    assert codes(skeleton(), [part(), helmet()], bone="tip") == ["anchor_bone_unknown"]
    control = skeleton()
    control["bones"][1]["use_deform"] = False
    assert codes(control, [part(), helmet()]) == ["anchor_bone_not_deform"]
    assert codes(skeleton(), [helmet()]) == ["anchor_without_skeleton"]


def test_an_anchor_answers_only_where_the_part_goes() -> None:
    def codes(record: dict, **options) -> list[str]:
        plan = build_plan([part(), record], skeleton(), anchors={"part-h": anchor()}, **options)
        return plan["parts"][1]["reason_codes"]

    nameless = helmet()
    nameless["category"] = "unknown"
    assert codes(nameless) == ["category_unknown"]
    assert codes(helmet(unit_scale=0.01)) == ["unit_scale_mismatch"]
    assert codes(helmet(), file_states={"part-h": "changed"}) == ["part_file_changed"]
    # The pose of the skinned part is still required.
    plan = build_plan([part(pose_profile_id=None), helmet()], skeleton(),
                      anchors={"part-h": anchor()})
    assert plan["parts"][0]["reason_codes"] == ["pose_unknown"]


def test_another_place_is_another_assembly_and_a_note_is_not() -> None:
    def identity(**changes) -> str:
        return build_plan([part(), helmet()], skeleton(),
                          anchors={"part-h": anchor(**changes)})["assembly_id"]

    assert identity() == identity(note="why")
    assert len({identity(), identity(bone="Root"), identity(space="scene"),
                identity(transform=IDENTITY)}) == 4
    # An anchor for a part that is not planned is none of this plan's business.
    alone = build_plan([part()], skeleton())
    assert build_plan([part()], skeleton(), anchors={"part-h": anchor()}) == alone


# -- the verdict

BOUNDS = {"min": [0.0, 0.0, 1.0], "max": [0.1, 0.1, 1.2]}
PLANNED = {"part-b": {"bone": "Tip", "bounds_world": BOUNDS}}
RIGID = {"bone": "Tip", "bounds_world": BOUNDS, "rigid_error": 0.0}


def test_anchored_parts_are_judged_only_where_there_are_any() -> None:
    assert "attachments" not in judge(measured())["results"]
    verdict = judge(measured(attachments={"part-b": RIGID}), attachments=PLANNED)
    assert verdict["results"]["attachments"] == "passed" and verdict["overall"] == "passed"


@pytest.mark.parametrize(("found", "text"), [
    (None, "was not measured"),
    ({**RIGID, "bone": "Root"}, "it is to Root"),
    ({**RIGID, "bone": None}, "follow several bones"),
    ({**RIGID, "rigid_error": 0.01}, "does not follow Tip rigidly"),
    ({**RIGID, "bounds_world": {**BOUNDS, "max": [0.1, 0.1, 1.3]}}, "not where its anchor"),
])
def test_an_anchored_part_that_came_loose_fails(found: dict | None, text: str) -> None:
    attachments = {} if found is None else {"part-b": copy.deepcopy(found)}
    verdict = judge(measured(attachments=attachments), attachments=PLANNED)
    assert verdict["results"]["attachments"] == "failed" and verdict["overall"] == "failed"
    assert text in " ".join(verdict["findings"]["attachments"])
