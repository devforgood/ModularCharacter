"""Where a garment goes when its limbs are fitted to another character; no Blender.
See docs/CONVERTIBLE.md section 8."""
from __future__ import annotations

import copy
import math

import pytest

from modularcharacter.config import ConversionConfig
from modularcharacter.core.conversion.fit import fit_limbs, moved, smallest_turn
from modularcharacter.core.conversion.record import ConversionError, digest, findings

# A skeleton as records hold one, seen from the front: name, parent, where it starts.
BONES = {
    "Hips": (None, (0, 0, 1.0)), "Spine": ("Hips", (0, 0, 1.2)), "Neck": ("Spine", (0, 0, 1.55)),
    "Head": ("Neck", (0, 0, 1.65)), "Skirt": ("Hips", (0, 0.1, 0.9)),
    **{f"{side}{name}": (above if above in ("Hips", "Spine") else f"{side}{above}",
                         (sign * x, 0, z))
       for side, sign in (("L", 1), ("R", -1)) for name, above, x, z in (
           ("Collar", "Spine", 0.05, 1.45), ("Arm", "Collar", 0.2, 1.5),
           ("Twist", "Arm", 0.3, 1.4), ("Fore", "Arm", 0.4, 1.3), ("Hand", "Fore", 0.6, 1.1),
           ("Finger", "Hand", 0.65, 1.05), ("Thigh", "Hips", 0.1, 0.95),
           ("Calf", "Thigh", 0.1, 0.5), ("Foot", "Calf", 0.1, 0.1))}}
POSE = {"parameters": {"arm_bones": {"left": "LArm", "right": "RArm"},
                       "leg_bones": {"left": "LThigh", "right": "RThigh"}}}
JOINTS = {"shoulder": "Arm", "elbow": "Fore", "wrist": "Hand", "hip": "Thigh", "knee": "Calf",
          "ankle": "Foot"}
PLACED = {"scale": {"factor": 2.0, "target_height": 3.0}, "offset": [0.0, 0.0, 0.5]}


def skeleton(bones: dict = BONES) -> dict:
    return {"bones": [{"name": name, "parent_name": parent, "use_deform": True, "rest_matrix": [
        [1, 0, 0, place[0]], [0, 1, 0, place[1]], [0, 0, 1, place[2]], [0, 0, 0, 1]]}
        for name, (parent, place) in bones.items()]}


def marks(change=lambda place: place) -> dict[str, list[float]]:
    return {f"{word}_{joint}": list(change(BONES[side + bone][1]))
            for side, word in (("L", "left"), ("R", "right")) for joint, bone in JOINTS.items()}


def put(place) -> list[float]:
    return [2 * place[0], 2 * place[1], 2 * place[2] + 0.5]


def other_build(place) -> list[float]:
    """Of a character that is wider, with long arms held lower and short legs."""
    x, y, z = put(place)
    return [1.3 * x, y + 0.05, z - 0.4 * abs(x) if z > 2.5 else 0.8 * z]


def fitted(theirs: dict, bones: dict = BONES) -> dict:
    return fit_limbs(skeleton(bones), POSE, marks(), theirs, PLACED)


def went(fit: dict, bone: str, place) -> list[float]:
    return moved(fit["segments"][fit["bones"][bone]]["matrix"], put(place))


def test_a_character_of_the_same_build_leaves_everything_in_place() -> None:
    fit = fitted(marks(put))
    assert set(fit["bones"]) == set(BONES)
    for name, (_, place) in BONES.items():
        assert went(fit, name, place) == pytest.approx(put(place), abs=1e-9)
    for said in fit["segments"].values():
        assert (said["length_factor"], said["turned_degrees"]) == (pytest.approx(1), 0)


def test_every_joint_comes_to_the_target_s_whichever_side_of_it_is_asked() -> None:
    theirs = marks(other_build)
    fit = fitted(theirs)
    for side, word in (("L", "left"), ("R", "right")):
        for joint, bones in {"shoulder": ("Collar", "Arm"), "elbow": ("Arm", "Twist", "Fore"),
                             "wrist": ("Fore", "Hand", "Finger"), "hip": ("Thigh",),
                             "knee": ("Thigh", "Calf"), "ankle": ("Calf", "Foot")}.items():
            place = BONES[side + JOINTS[joint]][1]
            for bone in bones:
                assert went(fit, side + bone, place) == pytest.approx(
                    theirs[f"{word}_{joint}"], abs=1e-9), (joint, bone)
    # Where one segment hands over to the next, both say the same.
    for first, second, place in (("Spine", "LCollar", BONES["LCollar"][1]),
                                 ("Spine", "Neck", BONES["Neck"][1])):
        assert went(fit, first, place) == pytest.approx(went(fit, second, place), abs=1e-9)


def test_width_hands_feet_and_head_keep_their_size() -> None:
    fit = fitted(marks(other_build))

    def size(bone: str, one, other) -> float:
        return math.dist(went(fit, bone, one), went(fit, bone, other)) / math.dist(
            put(one), put(other))

    # Across the forearm and out of the plane of it, and along it.
    assert size("LFore", (0.5, 0, 1.2), (0.52, 0, 1.22)) == pytest.approx(1)
    assert size("LFore", (0.5, 0, 1.2), (0.5, 0.1, 1.2)) == pytest.approx(1)
    assert size("LFore", (0.4, 0, 1.3), (0.6, 0, 1.1)) == pytest.approx(
        fit["segments"]["left_forearm"]["length_factor"], abs=1e-6)
    for bone in ("LHand", "LFinger", "LFoot", "Head"):
        for other in ((0.1, 0, 0), (0, 0.1, 0), (0, 0, 0.1)):
            assert size(bone, (0, 0, 0), other) == pytest.approx(1)
    assert fit["bones"]["Head"] == fit["bones"]["Neck"] == "above:Neck"
    # A skirt hangs beside the legs, not from the trunk.
    assert fit["bones"]["Skirt"] == "below_hips"
    assert fit["segments"]["below_hips"]["length_factor"] == pytest.approx(0.8, abs=1e-3)


def test_what_cannot_be_compared_is_refused() -> None:
    theirs = marks(put)
    missing = {name: place for name, place in theirs.items() if name != "left_knee"}
    with pytest.raises(ConversionError, match="joints of the target .* left knee"):
        fitted(missing)
    with pytest.raises(ConversionError, match="left forearm .* 90 degrees or more"):
        fitted({**theirs, "left_wrist": put((0.2, 0, 1.5))})
    with pytest.raises(ConversionError, match="left calf lie at one place"):
        fitted({**theirs, "left_ankle": theirs["left_knee"]})
    bones = copy.deepcopy(BONES)
    bones["LFore"] = ("LArm", (0.41, 0, 1.29))      # nothing starts where the elbow is
    with pytest.raises(ConversionError, match="starts at the left elbow"):
        fitted(theirs, bones)


def test_the_smallest_turn_turns_nothing_else() -> None:
    turn = smallest_turn([1, 0, 0], [0.6, 0, 0.8])
    assert [row[0] for row in turn] == pytest.approx([0.6, 0, 0.8])
    assert [row[1] for row in turn] == pytest.approx([0, 1, 0])
    assert smallest_turn([1, 0, 0], [0, 0, 1]) is None


def test_the_setting_changes_the_id_only_where_it_is_on() -> None:
    off, on = ConversionConfig().recorded(), ConversionConfig(fit_limbs=True).recorded()
    assert "fit_limbs" not in off and on == {**off, "fit_limbs": True}
    assert digest("a", "b", "skeleton-1", off, None) != digest("a", "b", "skeleton-1", on, None)


def test_a_reviewer_is_told_of_the_limbs_the_garment_is_on() -> None:
    measured = {"transfer_distance": {"vertex_count": 1, "median": 0.0, "largest": 0.0,
                                      "beyond": [{"count": 0}, {"count": 0}],
                                      "inside": {"count": 0}, "far_bones": {}},
                "body_under_garment": {"on_rim_share": 0.0},
                "author_bones": [{"bone": "Leg"}], "fit": {"largest_move": 0.02}}
    fit = {"bones": {"Leg": "left_calf", "Arm": "left_forearm"}, "segments": {
        "left_calf": {"length_factor": 0.8, "turned_degrees": 5.0},
        "left_forearm": {"length_factor": 3.0, "turned_degrees": 50.0}}}
    [said] = findings(measured, {"factor": 1.0}, ConversionConfig().recorded(), fit)
    assert said["code"] == "limbs_fitted"
    assert "left calf (0.8 times" in said["text"] and "forearm" not in said["text"]
