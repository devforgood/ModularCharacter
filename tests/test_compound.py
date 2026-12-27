"""Compound test poses and left-right weight symmetry, without Blender."""
from __future__ import annotations

import math

import pytest

from modularcharacter.core.pose.classify import classify_rest_pose
from modularcharacter.core.validation.compound import (
    COMPOUND_POSES, compound_poses, limb_roles, mirrored_bone_pairs, pose_turns,
    weight_symmetry,
)
from test_pose import LEGS, humanoid, joints_only, with_bones


def head(bones: list[dict], name: str) -> tuple[float, ...]:
    [bone] = [bone for bone in bones if bone["name"] == name]
    return tuple(bone["rest_matrix"][row][3] for row in range(3))


def turned(direction, axis, degrees):
    """`direction` turned about `axis` (Rodrigues)."""
    angle = math.radians(degrees)
    cross = (axis[1] * direction[2] - axis[2] * direction[1],
             axis[2] * direction[0] - axis[0] * direction[2],
             axis[0] * direction[1] - axis[1] * direction[0])
    dot = sum(a * d for a, d in zip(axis, direction, strict=True))
    return tuple(d * math.cos(angle) + c * math.sin(angle) + a * dot * (1 - math.cos(angle))
                 for d, c, a in zip(direction, cross, axis, strict=True))


def test_the_limbs_are_found_without_reading_a_name() -> None:
    bones = humanoid(twist=True, fingers=True)
    found = limb_roles(bones, classify_rest_pose(bones))
    roles = found["roles"]
    assert found["missing"] == [] and found["reason"] is None
    for side, sign in (("left", 1), ("right", -1)):
        assert head(bones, roles["upper_arm"][side]) == pytest.approx((0.18 * sign, 0, 1.45))
        # The forearm starts at the elbow, not at the twist bone halfway down the arm.
        elbow = head(bones, roles["forearm"][side])
        assert math.dist(elbow, head(bones, roles["upper_arm"][side])) == pytest.approx(0.28)
        assert head(bones, roles["thigh"][side]) == pytest.approx((0.1 * sign, 0, 1.0))
        assert head(bones, roles["calf"][side]) == pytest.approx((0.1 * sign, 0, 0.55))
    # From above the hips to the bone the arms hang from, lowest first.
    assert [head(bones, name)[2] for name in roles["spine"]] == [1.2, 1.4]


def test_each_turn_takes_its_limb_where_the_pose_says() -> None:
    bones = humanoid()
    found = limb_roles(bones, classify_rest_pose(bones))
    by_name = {pose["name"]: pose_turns(pose, found) for pose in COMPOUND_POSES}
    raised = {turn["role"]: turn for turn in by_name["arms_raised_elbows_bent"]["turns"]}
    assert set(raised) == {f"{side}_{role}" for side in ("left", "right")
                           for role in ("upper_arm", "forearm")}
    for side in ("left", "right"):
        arm = found["joints"][raised[f"{side}_upper_arm"]["bone"]]["direction"]
        after = turned(arm, raised[f"{side}_upper_arm"]["axis"], 60.0)
        # 45 degrees below horizontal at rest, 15 above it when raised by 60.
        assert math.degrees(math.atan2(after[2], abs(after[0]))) == pytest.approx(15.0)
        fore = found["joints"][raised[f"{side}_forearm"]["bone"]]["direction"]
        bent = turned(fore, raised[f"{side}_forearm"]["axis"], 75.0)
        assert bent[1] < 0                                   # toward the front
    crouch = {turn["role"]: turn for turn in by_name["crouch"]["turns"]}
    thigh = turned((0, 0, -1), crouch["left_thigh"]["axis"], 70.0)
    calf = turned((0, 0, -1), crouch["left_calf"]["axis"], 100.0)
    assert thigh[1] < 0 < calf[1]                            # knee forward, shin back
    twist = by_name["spine_twist"]["turns"]
    assert [turn["axis"] for turn in twist] == [[0.0, 0.0, 1.0]] * 2
    assert sum(turn["degrees"] for turn in twist) == pytest.approx(40.0)
    # Parents come before their children in every pose.
    assert [turn["role"] for turn in by_name["crouch"]["turns"]] == [
        "left_thigh", "right_thigh", "left_calf", "right_calf"]
    assert all(pose["skipped"] == [] for pose in by_name.values())


def test_the_forearm_and_calf_turn_and_not_a_helper_at_the_same_joint() -> None:
    """Twist, knee and sleeve bones share the joint, and can come first by name. Turned in
    place of the calf, one left the foot behind and tore a sound character."""
    bones = humanoid(fingers=True)
    plain = limb_roles(bones, classify_rest_pose(bones))["roles"]
    added = []
    for side in ("left", "right"):
        thigh, calf = plain["thigh"][side], plain["calf"][side]
        upper, fore = plain["upper_arm"][side], plain["forearm"][side]
        knee, elbow = head(bones, calf), head(bones, fore)
        added += [(f"a{side}twist", calf, knee), (f"a{side}twist_end", f"a{side}twist",
                                                  (knee[0], 0, 0.4)),
                  (f"a{side}knee", thigh, knee), (f"a{side}sleeve", upper,
                                                  (elbow[0], 0.03, elbow[2]))]
    rigged = with_bones(bones, *added)
    found = limb_roles(rigged, classify_rest_pose(rigged))
    assert found["roles"] == plain
    for side, sign in (("left", 1), ("right", -1)):       # and it points along the limb
        assert found["joints"][plain["calf"][side]]["direction"] == pytest.approx([0, 0, -0.45])
        assert found["joints"][plain["forearm"][side]]["direction"][0] * sign > 0.1


def test_knees_bend_forward_on_a_character_that_faces_the_other_way() -> None:
    """Two of nine game rigs face +Y, as their toes show."""
    def knee_and_shin(toe: float) -> tuple[float, float]:
        legs = [[(side * 0.09, 0, 1.0), (side * 0.09, 0, 0.55), (side * 0.09, 0, 0.1),
                 (side * 0.09, toe, 0.03)] for side in (1, -1)]
        arms = [[(side * 0.18, 0, 1.45), (side * 0.38, 0, 1.25), (side * 0.56, 0, 1.07)]
                for side in (1, -1)]
        bones = joints_only(*arms, *legs)
        crouch = next(pose for pose in compound_poses(bones, classify_rest_pose(bones))["poses"]
                      if pose["name"] == "crouch")
        turns = {turn["role"]: turn for turn in crouch["turns"]}
        return tuple(turned((0, 0, -1), turns[role]["axis"], turns[role]["degrees"])[1]
                     for role in ("left_thigh", "left_calf"))
    knee, shin = knee_and_shin(-0.12)
    assert knee < 0 < shin
    assert knee_and_shin(0.12) == pytest.approx((-knee, -shin))
    assert knee_and_shin(0.0) == pytest.approx((knee, shin))        # no toes to go by


def test_a_spine_beside_the_pelvis_is_found() -> None:
    bones = humanoid()
    above = with_bones([dict(bone) for bone in bones], ("middle", None, (0, 0, 1.0)))
    spine = next(bone["name"] for bone in bones if head(bones, bone["name"]) == (0, 0, 1.2))
    for bone in above:
        if bone["name"] == spine or (bone["parent_name"] is None and bone["name"] != "middle"):
            bone["parent_name"] = "middle"
    found = limb_roles(above, classify_rest_pose(above))
    assert [head(above, name)[2] for name in found["roles"]["spine"]] == [1.2, 1.4]
    assert found["missing"] == []


def test_what_hangs_at_the_belt_is_not_posed_as_arms() -> None:
    """As on a rig whose arms were not found: the weapons at its hips were raised."""
    weapons = [[(side * 0.21, 0, 1.11), (side * 0.21, -0.1, 1.31), (side * 0.21, -0.2, 1.13)]
               for side in (1, -1)]
    bones = joints_only([], [], *weapons, *LEGS)
    assert classify_rest_pose(bones)["arm_bones"] == {"left": "c2_0", "right": "c3_0"}
    poses = compound_poses(bones, classify_rest_pose(bones))
    assert poses["status"] == "not_run" and poses["poses"] == []
    assert "hangs from hips, as the legs do" in poses["reason"]


def test_a_limb_that_is_not_there_is_named_not_passed_over() -> None:
    bones = humanoid(wrists=False)        # no wrist: where the forearm points is unknown
    poses = compound_poses(bones, classify_rest_pose(bones))
    assert poses["status"] == "measured"
    assert poses["missing"] == ["left_forearm", "right_forearm"]
    raised = next(pose for pose in poses["poses"] if pose["name"] == "arms_raised_elbows_bent")
    assert raised["skipped"] == ["left_forearm", "right_forearm"]
    assert {turn["role"] for turn in raised["turns"]} == {"left_upper_arm", "right_upper_arm"}

    legless = humanoid(legs=False)
    none = compound_poses(legless, classify_rest_pose(legless))
    assert none["status"] == "not_run" and none["poses"] == []
    assert none["reason"].startswith("No mirrored pair of")     # the classifier's reason


def test_mirrored_bones_are_paired_by_where_they_are() -> None:
    bones = humanoid()
    pairs = mirrored_bone_pairs(bones)
    # Three of each arm and three of each leg. The clavicles start too close to the
    # centre line to count as off it.
    assert len(pairs) == 6
    for left, right in pairs:
        one, other = head(bones, left), head(bones, right)
        assert one[0] > 0 and other == pytest.approx((-one[0], one[1], one[2]))
    # A bone without a mirror image has no partner.
    lopsided = [bone for bone in bones if bone["name"] != pairs[0][1]]
    assert pairs[0][0] not in {left for left, _ in mirrored_bone_pairs(lopsided)}


def test_weight_on_one_side_only_shows() -> None:
    pairs = [("a", "b"), ("c", "d"), ("e", "f")]
    even = weight_symmetry(pairs, {"a": 2.0, "b": 2.0, "c": 3.0, "d": 1.0})
    assert even["pairs_compared"] == 2 and even["max_difference"] == 0.5
    assert even["one_sided_pairs"] == 0
    assert even["worst"][0] == {"left": "c", "right": "d", "left_weight": 3.0,
                                "right_weight": 1.0, "difference": 0.5}
    sleeve = weight_symmetry(pairs, {"a": 4.0})
    assert sleeve["max_difference"] == 1.0 and sleeve["one_sided_pairs"] == 1
    assert weight_symmetry(pairs, {})["max_difference"] is None
