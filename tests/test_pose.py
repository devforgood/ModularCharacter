"""Rest-pose classification and pose profiles, without Blender."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.pose.classify import classify_rest_pose
from modularcharacter.core.pose.profile import (
    build_pose_profile,
    mesh_rig_class,
    part_pose,
    rig_class_from_report,
)
from modularcharacter.core.rigging.fingerprint import build_skeleton_profile
from modularcharacter.core.validation.deformation import summarize_edge_changes

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
IDENTITY = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]


def humanoid(left: float = 45.0, right: float | None = None, *, clavicles: bool = True,
             wrists: bool = True, fingers: bool = False, twist: bool = False,
             elbow_bend: float = 0.0, scale: float = 1.0, legs: bool = True) -> list[dict]:
    """Profile bones of a humanoid; arm angles are degrees below horizontal.

    Names are meaningless on purpose.
    """
    right = left if right is None else right
    bones: list[dict] = []

    def bone(head: tuple[float, float, float], parent: str | None, deform: bool = True) -> str:
        name = f"b{len(bones):02d}"
        matrix = [[1.0, 0.0, 0.0, head[0] * scale], [0.0, 1.0, 0.0, head[1] * scale],
                  [0.0, 0.0, 1.0, head[2] * scale], [0.0, 0.0, 0.0, 1.0]]
        bones.append({"name": name, "parent_name": parent, "use_deform": deform,
                      "rest_matrix": matrix})
        return name

    hips = bone((0, 0, 1.0), None)
    spine = bone((0, 0, 1.2), hips)
    chest = bone((0, 0, 1.4), spine)
    neck = bone((0, 0, 1.5), chest)
    bone((0, 0, 1.6), neck)
    for side, angle in ((1, left), (-1, right)):
        def along(start, length, degrees, side=side):
            return (start[0] + length * math.cos(math.radians(degrees)) * side, 0.0,
                    start[2] - length * math.sin(math.radians(degrees)))
        shoulder = (0.18 * side, 0.0, 1.45)
        parent = bone((0.03 * side, 0, 1.45), chest) if clavicles else chest
        upper = bone(shoulder, parent)
        elbow = along(shoulder, 0.28, angle)
        if twist:
            bone(along(shoulder, 0.14, angle), upper)
        fore = bone(elbow, upper)
        if wrists:
            wrist = along(elbow, 0.26, angle + elbow_bend)
            hand = bone(wrist, fore)
            if fingers:
                for spread in (-10, 0, 10):
                    bone(along(wrist, 0.09, angle + spread), hand)
        if legs:
            thigh = bone((0.1 * side, 0, 1.0), hips)
            shin = bone((0.1 * side, 0, 0.55), thigh)
            bone((0.1 * side, 0, 0.1), shin)
    return bones


@pytest.mark.parametrize(("angle", "expected"), [
    (0.0, "t_pose"), (10.0, "t_pose"), (-10.0, "t_pose"),
    (30.0, "a_pose"), (45.0, "a_pose"), (60.0, "a_pose"),
    (20.0, "other"), (85.0, "other"), (-60.0, "other"),
])
def test_arm_angle_decides_the_label(angle: float, expected: str) -> None:
    result = classify_rest_pose(humanoid(angle))
    assert result["label"] == expected
    assert result["arm_angles"]["mean"] == pytest.approx(angle, abs=1e-3)


@pytest.mark.parametrize("options", [
    {"clavicles": False}, {"fingers": True}, {"twist": True}, {"scale": 100.0},
    {"scale": 0.01}, {"clavicles": False, "fingers": True, "twist": True},
])
def test_rig_details_do_not_change_the_verdict(options: dict) -> None:
    result = classify_rest_pose(humanoid(45.0, **options))
    assert result["label"] == "a_pose" and result["confidence"] == 1.0
    assert result["arm_angles"]["left"] == pytest.approx(45.0, abs=1e-3)


def joints_only(*chains: list[tuple[float, float, float]], center: float = 0.0) -> list[dict]:
    """Hips, spine and neck with limbs given by their joints. The first two chains
    hang on the neck, the others on the hips."""
    points = [("hips", None, (0, 0, 1.0)), ("spine", "hips", (0, 0, 1.2)),
              ("neck", "spine", (center, 0, 1.49)), ("head", "neck", (center, 0, 1.6))]
    for index, chain in enumerate(chains):
        parent = "neck" if index < 2 else "hips"
        for step, head in enumerate(chain):
            points.append((f"c{index}_{step}", parent, head))
            parent = f"c{index}_{step}"
    return [{"name": name, "parent_name": parent, "use_deform": True, "rest_matrix": [
        [1.0, 0.0, 0.0, head[0]], [0.0, 1.0, 0.0, head[1]], [0.0, 0.0, 1.0, head[2]],
        [0.0, 0.0, 0.0, 1.0]]} for name, parent, head in points]


LEGS = [[(side * 0.09, 0, 1.0), (side * 0.09, 0, 0.55), (side * 0.09, 0, 0.1),
         (side * 0.09, -0.12, 0.03)] for side in (1, -1)]


def test_a_long_clavicle_is_not_taken_for_the_upper_arm() -> None:
    """Proportions of a real rig: the clavicle is 0.74 of the upper arm and slopes up,
    which read as an upper arm above horizontal and an elbow bent by 38 degrees."""
    arms = [[(side * 0.04, 0, 1.39), (side * 0.216, 0, 1.466), (side * 0.467, 0, 1.396),
             (side * 0.742, 0, 1.368), (side * 0.85, 0, 1.36)] for side in (1, -1)]
    result = classify_rest_pose(joints_only(*arms, *LEGS))
    assert result["arm_bones"] == {"left": "c0_1", "right": "c1_1"}
    assert result["arm_angles"]["mean"] == pytest.approx(15.58, abs=0.01)
    assert max(result["arm_angles"]["elbow_bend"]) < 11
    assert result["label"] == "other" and result["convertible"]


def test_arms_off_the_centre_line_are_still_a_pair() -> None:
    """Also from a real rig: the neck is 1.2 cm to the side, so one clavicle starts
    closer to X = 0 than the tolerance and the other does not."""
    arms = [[(0.012 + side * 0.029, 0, 1.464), (0.012 + side * 0.143, 0, 1.447),
             (0.012 + side * 0.28, 0, 1.279), (0.012 + side * 0.386, 0, 1.146)]
            for side in (1, -1)]
    result = classify_rest_pose(joints_only(*arms, *LEGS, center=0.012))
    assert result["label"] == "a_pose" and result["confidence"] == 1.0
    assert result["arm_bones"] == {"left": "c0_1", "right": "c1_1"}
    assert result["arm_angles"]["mean"] == pytest.approx(50.8, abs=0.1)


def test_one_sided_limbs_are_not_a_pair() -> None:
    both_left = [[(0.05 + shift, 0, 1.46), (0.2 + shift, 0, 1.45), (0.4 + shift, 0, 1.3),
                  (0.6 + shift, 0, 1.1)] for shift in (0.0, 0.05)]
    assert classify_rest_pose(joints_only(*both_left, *LEGS))["label"] == "unknown"


@pytest.mark.parametrize(("options", "convertible"), [
    ({"left": 0.0}, True), ({"left": 20.0}, True), ({"left": 45.0, "right": 0.0}, True),
    ({"left": 45.0}, False),  # nothing to do
    ({"left": 85.0}, False), ({"left": -60.0}, False),
    ({"left": 20.0, "elbow_bend": 50.0}, False),
])
def test_what_turning_the_arms_can_bring_to_a_pose(options: dict, convertible: bool) -> None:
    assert classify_rest_pose(humanoid(**options))["convertible"] is convertible


def test_landmarks_name_sides_and_joints() -> None:
    result = classify_rest_pose(humanoid(45.0))
    landmarks = {item["name"]: item["position"] for item in result["landmarks"]}
    assert set(landmarks) == {
        f"{side}_{joint}" for side in ("left", "right")
        for joint in ("shoulder", "elbow", "wrist", "hip", "knee", "ankle")
    }
    assert landmarks["left_shoulder"] == pytest.approx([0.18, 0.0, 1.45])  # past the clavicle
    assert landmarks["right_shoulder"][0] < 0 < landmarks["left_shoulder"][0]
    assert landmarks["left_knee"] == pytest.approx([0.1, 0.0, 0.55])


def test_bone_order_and_helper_bones_do_not_matter() -> None:
    bones = humanoid(45.0)
    helper = {"name": "ik", "parent_name": None, "use_deform": False,
              "rest_matrix": [[1, 0, 0, 5.0], [0, 1, 0, 0], [0, 0, 1, 9.0], [0, 0, 0, 1]]}
    shuffled = [*reversed(bones), helper]
    first, second = classify_rest_pose(bones), classify_rest_pose(shuffled)
    assert (first["label"], first["arm_angles"]) == (second["label"], second["arm_angles"])


def with_bones(bones: list[dict], *added: tuple[str, str, tuple[float, float, float]]
               ) -> list[dict]:
    return [*bones, *({"name": name, "parent_name": parent, "use_deform": True, "rest_matrix": [
        [1.0, 0.0, 0.0, head[0]], [0.0, 1.0, 0.0, head[1]], [0.0, 0.0, 1.0, head[2]],
        [0.0, 0.0, 0.0, 1.0]]} for name, parent, head in added)]


def test_helper_bones_as_far_as_the_joint_do_not_hide_a_limb() -> None:
    """As on a game rig: a second bone at the knee whose own child goes back up, and one
    behind the shoulder that lies farther from the clavicle than the upper arm does."""
    bones = humanoid(45.0)
    at = {bone["name"]: [bone["rest_matrix"][row][3] for row in range(3)] for bone in bones}
    parents = {bone["name"]: bone["parent_name"] for bone in bones}
    knees = [name for name, head in at.items() if head[2] == 0.55]
    clavicles = [name for name, head in at.items() if abs(head[0]) == 0.03]
    assert len(knees) == len(clavicles) == 2
    added = []
    for index, knee in enumerate(knees):
        x, y, z = at[knee]
        added += [(f"z{index}", parents[knee], (x, y, z)), (f"y{index}", f"z{index}", (x, y, 0.75))]
    for index, clavicle in enumerate(clavicles):
        x, _, z = at[clavicle]
        added.append((f"x{index}", clavicle, (x + (0.16 if x > 0 else -0.16), 0.06, z - 0.02)))
    result = classify_rest_pose(with_bones(bones, *added))
    assert result["label"] == "a_pose"
    assert result["arm_angles"]["mean"] == pytest.approx(45.0, abs=1e-3)
    assert result["arm_bones"] == classify_rest_pose(bones)["arm_bones"]
    assert "Helper bones" in result["reasons"][-1]


def named(bones: list[dict], *at: tuple[float, float, float]) -> list[str]:
    """The bones whose heads are at these places."""
    return [next(bone["name"] for bone in bones if [bone["rest_matrix"][row][3]
                 for row in range(3)] == pytest.approx(list(place))) for place in at]


def knees_with_helpers(bones: list[dict]) -> list[tuple]:
    """A second bone at each knee, first by distance: only the other way finds the limbs."""
    thighs = named(bones, (0.1, 0, 1.0), (-0.1, 0, 1.0))
    return [(f"z{index}", thigh, (0.1 * side, 0, 0.55))
            for index, (thigh, side) in enumerate(zip(thighs, (1, -1), strict=True))]


def test_a_weapon_in_one_hand_does_not_hide_the_arms() -> None:
    """As on four game rigs: a chain of weapon bones in one hand, longer than the arm, and
    a point for gunfire 22 metres under the floor that made the legs look short."""
    bones = humanoid(45.0)
    x = 0.18 + 0.54 * math.cos(math.radians(45))
    z = 1.45 - 0.54 * math.sin(math.radians(45))
    [hand] = named(bones, (x, 0, z))
    rigged = with_bones(bones, *knees_with_helpers(bones),
                        ("weapon", hand, (x + 0.1, 0, z)), ("blade", "weapon", (x + 1.2, 0, z)),
                        ("gunfire", hand, (19.0, 0, -22.0)))
    plain, result = classify_rest_pose(bones), classify_rest_pose(rigged)
    assert result["label"] == "a_pose" and "weapons hid the limbs" in result["reasons"][-1]
    for key in ("arm_bones", "leg_bones", "arm_angles"):
        assert result[key] == plain[key]


def test_a_hip_bone_in_the_place_of_the_thigh_is_not_its_partner() -> None:
    bones = humanoid(45.0)
    [hips] = named(bones, (0, 0, 1.0))
    rigged = with_bones(bones, *knees_with_helpers(bones), ("a", hips, (0.1, 0, 1.0)),
                        ("b", hips, (-0.1, 0, 1.0)))
    result = classify_rest_pose(rigged)
    assert result["label"] == "a_pose"
    assert result["leg_bones"] == classify_rest_pose(bones)["leg_bones"]


def test_weapons_at_the_belt_do_not_stand_in_for_hidden_arms() -> None:
    """The first look finds the belt weapons, a pair above the legs, and no arms: an elbow
    guard lies farther from the shoulder than the elbow, and beside a skeleton that a weapon
    makes taller what is left of the arm is too short for one."""
    arms = [[(side * 0.05, 0, 1.45), (side * 0.18, 0, 1.45), (side * 0.28, 0, 1.2),
             (side * 0.38, 0, 0.96)] for side in (1, -1)]
    guards = [(f"guard{index}", f"c{index}_1", (side * 0.29, 0.08, 1.19))
              for index, side in enumerate((1, -1))]
    weapons = [bone for index, side in enumerate((1, -1)) for bone in (
        (f"w{index}", "hips", (side * 0.21, 0, 1.11)),
        (f"v{index}", f"w{index}", (side * 0.21, -0.1, 1.31)),
        (f"u{index}", f"v{index}", (side * 0.21, -0.2, 1.13)))]
    blade = ("blade", "hips", (0.3, 0, -0.7))
    result = classify_rest_pose(with_bones(joints_only(*arms, *LEGS), *guards, *weapons, blade))
    assert result["arm_bones"] == {"left": "c0_1", "right": "c1_1"}
    assert result["arm_angles"]["mean"] == pytest.approx(68.2, abs=0.1)


def test_the_legs_reach_the_ground_and_a_skirt_does_not() -> None:
    """As on a game rig: chains of a skirt start beside the thighs, a little lower."""
    skirt = [[(side * 0.17, 0, 0.92), (side * 0.18, 0, 0.74), (side * 0.2, 0, 0.54),
              (side * 0.22, 0, 0.34)] for side in (1, -1)]
    arms = [[(side * 0.18, 0, 1.45), (side * 0.38, 0, 1.25), (side * 0.56, 0, 1.07)]
            for side in (1, -1)]
    result = classify_rest_pose(joints_only(*arms, *skirt, *LEGS))
    assert result["leg_bones"] == {"left": "c4_0", "right": "c5_0"}
    assert result["arm_bones"] == {"left": "c0_0", "right": "c1_0"}


def test_a_rig_whose_limbs_are_found_keeps_its_verdict() -> None:
    """A cape on the clavicles reaches farther than the arms and is not taken for them."""
    bones = humanoid(45.0)
    clavicles = [bone["name"] for bone in bones if abs(bone["rest_matrix"][0][3]) == 0.03]
    added = []
    for index, clavicle in enumerate(clavicles):
        side = 1 if index == 0 else -1
        added += [(f"cape{index}", clavicle, (0.05 * side, 0.1, 1.4)),
                  (f"hem{index}", f"cape{index}", (0.05 * side, 0.2, 0.3))]
    assert classify_rest_pose(with_bones(bones, *added)) == classify_rest_pose(bones)


def test_uneven_or_bent_arms_are_other() -> None:
    uneven = classify_rest_pose(humanoid(45.0, 0.0))
    assert uneven["label"] == "other" and "differ" in uneven["reasons"][0]
    bent = classify_rest_pose(humanoid(45.0, elbow_bend=50.0))
    assert bent["label"] == "other" and "elbow" in bent["reasons"][0]


def test_confidence_drops_near_a_boundary_and_without_wrists() -> None:
    assert classify_rest_pose(humanoid(45.0))["confidence"] == 1.0
    near = classify_rest_pose(humanoid(26.0))
    assert near["label"] == "a_pose" and near["confidence"] < 0.75
    slightly_uneven = classify_rest_pose(humanoid(45.0, 39.0))
    assert slightly_uneven["label"] == "a_pose" and slightly_uneven["confidence"] == 0.7
    no_wrists = classify_rest_pose(humanoid(45.0, wrists=False))
    assert no_wrists["label"] == "a_pose" and no_wrists["confidence"] == 0.7


@pytest.mark.parametrize(("bones", "reason"), [
    (humanoid(45.0)[:3], "Too few deform bones"),
    (humanoid(45.0, legs=False), "No mirrored pair of"),  # the arms may pass for legs
    ([{**bone, "rest_matrix": IDENTITY} for bone in humanoid(45.0)], "no vertical extent"),
])
def test_not_a_humanoid_is_unknown(bones: list[dict], reason: str) -> None:
    result = classify_rest_pose(bones)
    assert result["label"] == "unknown" and result["confidence"] == 0.0
    assert reason in result["reasons"][0]


def test_legs_without_arms_is_unknown() -> None:
    bones = [bone for bone in humanoid(45.0) if bone["name"] <= "b04"
             or bone["rest_matrix"][2][3] <= 1.0]
    assert "No mirrored pair of arms" in classify_rest_pose(bones)["reasons"][0]


def test_thresholds_are_parameters() -> None:
    assert classify_rest_pose(humanoid(20.0), {"a_pose_min_angle": 18.0,
                                               "t_pose_max_angle": 10.0})["label"] == "a_pose"


# -- pose profiles ---------------------------------------------------------------


def skeleton(angle: float = 45.0, **options) -> dict:
    bones = [{"name": bone["name"], "parent": bone["parent_name"], "use_deform": True,
              "matrix_local": bone["rest_matrix"]} for bone in humanoid(angle, **options)]
    return build_skeleton_profile("Rig", bones, IDENTITY, asset_id="asset-1", unit_scale=1.0)


def profile(rig_status: str = "rigged", skeletons: list[dict] | None = None, **options) -> dict:
    result = build_pose_profile(
        asset_id="asset-1", source_sha256="0" * 64, rig_status=rig_status,
        skeleton_profiles=[skeleton()] if skeletons is None else skeletons, **options,
    )
    schema = json.loads((SCHEMAS / "pose-profile.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(result)] == []
    return result


def test_a_pose_asset_passes_without_being_changed() -> None:
    result = profile()
    assert result["status"] == "passed" and result["review_required"] is False
    assert (result["source_pose"], result["target_pose"]) == ("a_pose", "a_pose")
    assert result["normalization_method"] == "none"
    assert result["derived_asset_id"] is None and result["bind_pose_baked"] is False
    assert result["output_skeleton_profile_id"] == result["source_skeleton_profile_id"]
    assert result["validation"]["deformation"] == "not_run"
    assert result["validation"]["distortion"] == "not_applicable"
    assert len(result["joint_landmarks"]) == 12
    assert part_pose(result) == {"pose_profile_id": result["pose_profile_id"],
                                 "label": "a_pose", "status": "passed"}


@pytest.mark.parametrize(("angle", "label", "reason"), [
    (0.0, "t_pose", "The asset was not converted to the target pose."),
    (20.0, "other", "The asset was not converted to the target pose."),
    (85.0, "other", "Conversion to the target pose is not implemented for this pose."),
])
def test_other_poses_need_review(angle: float, label: str, reason: str) -> None:
    result = profile(skeletons=[skeleton(angle)])
    assert result["status"] == "needs_review" and result["source_pose"] == label
    assert reason in result["validation"]["reasons"]
    assert part_pose(result)["status"] == "needs_review"


def test_low_confidence_a_pose_needs_review() -> None:
    result = profile(skeletons=[skeleton(26.0)])
    assert result["source_pose"] == "a_pose" and result["status"] == "needs_review"
    assert any("below the required" in reason for reason in result["validation"]["reasons"])


@pytest.mark.parametrize("rig_status", ["unrigged", "partial", "invalid", "unknown"])
def test_assets_without_a_full_rig_are_not_classified(rig_status: str) -> None:
    result = profile(rig_status=rig_status)
    assert result["status"] == "needs_review" and result["source_pose"] == "unknown"
    assert result["joint_landmarks"] == [] and result["overall_confidence"] is None
    assert rig_status in result["validation"]["reasons"][0]


def test_several_or_no_skeletons_need_review() -> None:
    assert profile(skeletons=[skeleton(), skeleton(0.0)])["status"] == "needs_review"
    assert profile(skeletons=[])["source_skeleton_profile_id"] is None


def test_profile_id_follows_asset_skeleton_and_parameters() -> None:
    assert profile()["pose_profile_id"] == profile()["pose_profile_id"]
    assert profile()["pose_profile_id"] != profile(skeletons=[skeleton(0.0)])["pose_profile_id"]
    assert profile()["pose_profile_id"] != profile(
        parameters={"min_confidence": 0.9})["pose_profile_id"]
    assert part_pose(None) is None


@pytest.mark.parametrize(("obj", "expected"), [
    ({"mesh": {"armature_modifiers": ["Rig"], "vertex_count": 8, "weighted_vertex_count": 8}},
     "rigged"),
    ({"mesh": {"armature_modifiers": ["Rig"], "vertex_count": 8, "weighted_vertex_count": 3}},
     "partial"),
    ({"mesh": {"armature_modifiers": ["Rig"], "vertex_count": 8, "weighted_vertex_count": 0}},
     "invalid"),
    ({"mesh": {"armature_modifiers": ["Rig"], "vertex_count": 8}}, "unknown"),
    ({"mesh": {"armature_modifiers": []}, "parent_bone": "Hand"}, "rigged"),
    ({"mesh": {"armature_modifiers": []}}, "unrigged"),
])
def test_mesh_rig_class(obj: dict, expected: str) -> None:
    assert mesh_rig_class(obj) == expected


def test_rig_class_from_report_ignores_non_meshes_and_empty_meshes() -> None:
    skinned = {"type": "MESH", "mesh": {"armature_modifiers": ["Rig"], "vertex_count": 8,
                                        "weighted_vertex_count": 8, "polygon_count": 6}}
    static = {"type": "MESH", "mesh": {"armature_modifiers": [], "polygon_count": 2}}
    empty = {"type": "MESH", "mesh": {"armature_modifiers": [], "polygon_count": 0}}
    rig = {"type": "ARMATURE"}
    assert rig_class_from_report({"objects": [skinned, empty, rig]}) == "rigged"
    assert rig_class_from_report({"objects": [skinned, static]}) == "partial"
    assert rig_class_from_report({"objects": [rig]}) == "unknown"


# -- conversion profiles ---------------------------------------------------------


NOT_CROSSED = {"pairs_before": 2, "pairs_after": 2, "added_pairs": 0, "touching_pairs": 0,
               "added_faces": 0, "added_area_share": 0.0, "added_at": []}


def conversion(**overrides) -> dict:
    result = {
        "preservation": {key: "preserved" for key in
                         ("uvs", "materials", "shape_keys", "weights", "topology")},
        "max_edge_stretch": 1.1, "meshes": [], "warnings": [],
    }
    result.update(overrides)
    return result


def converted(after_angle: float = 45.0, *, accept: bool = True, **overrides) -> dict:
    from modularcharacter.core.pose.profile import build_conversion_profile

    base = profile(skeletons=[skeleton(0.0)])
    result = build_conversion_profile(
        base, derived_sha256="1" * 64, derived_skeleton=skeleton(after_angle),
        conversion=conversion(**overrides), target_arm_angle=45.0, max_edge_stretch=1.5,
        accept_converted=accept,
    )
    schema = json.loads((SCHEMAS / "pose-profile.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(result)] == []
    assert result["pose_profile_id"] != base["pose_profile_id"]
    assert result["source_pose"] == "t_pose" and result["normalization_method"] == "bone_transform"
    return result


def test_conversion_passes_only_when_checks_pass_and_it_is_accepted() -> None:
    accepted = converted()
    assert accepted["status"] == "passed" and accepted["result_pose"] == "a_pose"
    assert accepted["derived_asset_id"].startswith("asset-") and accepted["bind_pose_baked"]
    assert part_pose(accepted)["label"] == "a_pose"

    held = converted(accept=False)
    assert held["status"] == "needs_review" and held["result_pose"] == "a_pose"
    assert held["validation"]["distortion"] == "passed"
    assert "accept_converted is off" in held["validation"]["reasons"][0]
    assert held["derived_asset_id"] == accepted["derived_asset_id"]


def test_conversion_that_misses_the_target_is_not_labelled_a_pose() -> None:
    missed = converted(after_angle=10.0)
    assert missed["status"] == "needs_review" and missed["result_pose"] == "unknown"
    assert "classifies as t_pose" in missed["validation"]["reasons"][0]
    assert part_pose(missed) == {"pose_profile_id": missed["pose_profile_id"],
                                 "label": "unknown", "status": "needs_review"}


def test_distortion_and_lost_attributes_need_review_even_when_accepted() -> None:
    folded = converted(max_edge_stretch=30.0)  # a short edge in the armpit
    assert folded["status"] == "passed" and folded["validation"]["distortion"] == "passed"
    tears = {"torn": True, "largest_change": 0.14, "long_changes": 3, "far_changes": 0,
             "far_edges": 0, "far_fraction": 0.0}
    stretched = converted(max_edge_stretch=2.4, meshes=[{
        "name": "Cape", "tears": tears, "self_crossings": NOT_CROSSED,
        "edge_changes": summarize_edge_changes([1.0], [2.4], limit=1.5)}])
    assert "Cape is torn: 3 edges" in stretched["validation"]["reasons"][0]
    assert stretched["status"] == "needs_review"
    assert stretched["validation"]["distortion"] == "needs_review"
    lossy = conversion()["preservation"] | {"weights": "changed", "uvs": "changed"}
    lost = converted(preservation=lossy)
    assert lost["status"] == "needs_review"
    assert lost["validation"]["weight_integrity"] == "needs_review"
    assert "Not preserved by the conversion: uvs, weights." in lost["validation"]["reasons"]


def test_crossings_the_conversion_added_need_review_even_when_accepted() -> None:
    whole = {"torn": False}
    coat = {"name": "Coat", "tears": whole, "self_crossings": NOT_CROSSED}
    sound = converted(meshes=[coat])    # what the asset had is not held against it
    assert sound["status"] == "passed"
    assert sound["validation"]["self_intersection"] == "passed"
    crossed = converted(meshes=[coat | {"self_crossings": NOT_CROSSED | {
        "pairs_after": 5, "added_pairs": 3, "added_faces": 4, "added_area_share": 0.012,
        "added_at": [{"bones": ["Arm", "Hip"], "pairs": 2}, {"bones": [None, None],
                                                             "pairs": 1}]}}])
    assert crossed["status"] == "needs_review"
    assert crossed["validation"]["self_intersection"] == "needs_review"
    assert crossed["validation"]["distortion"] == "passed"
    assert crossed["validation"]["reasons"] == [
        "Coat crosses itself where it did not before: 3 pairs of 4 triangles, 1.2% of its "
        "area, most at Arm with Hip (2), no bone (1); 2 pairs crossed before."]


# -- deformation edge distribution --------------------------------------------


def test_edge_change_summary_reports_normalized_edge_lengths_without_verdicts() -> None:
    summary = summarize_edge_changes(
        [0.01, 0.02, 0.05, 0.10],
        [0.01, 0.06, 0.05, 0.20],
        limit=1.5,
        reference_size=2.0,
        labels=["arm", "arm", "torso", "cape"],
    )
    assert summary["over_limit_count"] == 2
    assert summary["edge_length_distribution"] == {
        "unit": "fraction_of_reference_size",
        "reference_size": 2.0,
        "all": {"p50": 0.01, "p90": 0.05, "p99": 0.05, "p999": 0.05},
        "over_limit": {"p50": 0.01, "p90": 0.05, "p99": 0.05, "p999": 0.05},
    }
    assert summary["over_limit_by_label"] == [
        {"label": "arm", "count": 1}, {"label": "cape", "count": 1}
    ]


def test_edge_length_distribution_is_omitted_without_reference_size() -> None:
    summary = summarize_edge_changes([0.01, 0.02], [0.01, 0.04], limit=1.5)
    assert "edge_length_distribution" not in summary


@pytest.mark.parametrize("reference_size", [0.0, -1.0, float("nan"), float("inf")])
def test_edge_distribution_rejects_invalid_reference_size(reference_size: float) -> None:
    with pytest.raises(ValueError, match="reference_size"):
        summarize_edge_changes([0.01], [0.02], limit=1.5, reference_size=reference_size)


def test_edge_distribution_rejects_mismatched_context_and_nonfinite_lengths() -> None:
    with pytest.raises(ValueError, match="midpoints"):
        summarize_edge_changes([0.01, 0.02], [0.01, 0.02], limit=1.5,
                               midpoints=[(0.0, 0.0, 0.0)])
    with pytest.raises(ValueError, match="labels"):
        summarize_edge_changes([0.01], [0.01], limit=1.5, labels=["a", "b"])
    with pytest.raises(ValueError, match="finite"):
        summarize_edge_changes([float("nan")], [0.01], limit=1.5)
