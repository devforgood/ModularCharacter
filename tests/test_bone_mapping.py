"""Which bone answers to which between two skeletons; no Blender. See docs/CONVERSION.md."""
from __future__ import annotations

import copy

import pytest
from test_schemas import errors

from modularcharacter.core.conversion.mapping import (
    MappingError,
    contradictions,
    equal_names,
    limb_roles,
    parse_mapping,
    propose,
)
from modularcharacter.core.conversion.record import against_author, digest, findings, marks_of, place
from modularcharacter.core.pose.classify import classify_rest_pose
from modularcharacter.core.rigging.fingerprint import build_skeleton_profile

IDENTITY = [[float(row == column) for column in range(4)] for row in range(4)]
SCHEMA = "bone-mapping.schema.json"


def character(prefix: str, *, clavicles: bool = True, size: float = 1.0,
              extra: dict | None = None) -> tuple[dict, dict]:
    """A humanoid's skeleton profile, bones numbered behind `prefix` in the order given
    here, and what the pose classifier finds of it as a pose profile keeps it. `extra`:
    more bones, name to (parent, place), under the names used here."""
    bones = {"hips": (None, (0, 0, 1.0)), "spine": ("hips", (0, 0, 1.2)),
             "chest": ("spine", (0, 0, 1.4)), "neck": ("chest", (0, 0, 1.5)),
             "head": ("neck", (0, 0, 1.6))}
    for side, x in (("left", 1), ("right", -1)):
        if clavicles:
            bones[f"{side} clavicle"] = ("chest", (0.03 * x, 0, 1.45))
        bones |= {
            f"{side} arm": (f"{side} clavicle" if clavicles else "chest", (0.18 * x, 0, 1.45)),
            f"{side} forearm": (f"{side} arm", (0.38 * x, 0, 1.25)),
            f"{side} hand": (f"{side} forearm", (0.56 * x, 0, 1.07)),
            f"{side} thigh": ("hips", (0.1 * x, 0, 1.0)),
            f"{side} calf": (f"{side} thigh", (0.1 * x, 0, 0.55)),
            f"{side} foot": (f"{side} calf", (0.1 * x, 0, 0.1))}
    bones |= extra or {}
    names = {bone: f"{prefix}{number:02d}" for number, bone in enumerate(bones, 1)}
    profile = build_skeleton_profile("Rig", [
        {"name": names[bone], "parent": names.get(parent), "use_deform": True,
         "matrix_local": [[*IDENTITY[row][:3], size * at[row]] for row in range(3)] + [IDENTITY[3]]}
        for bone, (parent, at) in bones.items()], IDENTITY, asset_id="asset-t", unit_scale=1.0)
    found = classify_rest_pose(profile["bones"])
    assert found["label"] == "a_pose"
    pose = {"joint_landmarks": found["landmarks"],
            "parameters": {key: found[key] for key in ("arm_bones", "leg_bones")}}
    return {**profile, "names": names}, pose


SLEEVES = {"left sleeve": ("left forearm", (0.45, 0, 1.18)),
           "left cuff": ("left sleeve", (0.45, 0, 1.1))}


def draft(source, target) -> dict:
    placed = place(source[0], target[0], marks_of(source[1]), marks_of(target[1]))
    return propose(*source, *target, placed)


def guesses(source, target) -> dict[str, str | None]:
    """The draft by what the bones are, whatever they are called."""
    ours, theirs = ({name: bone for bone, name in side[0]["names"].items()}
                    for side in (source, target))
    return {ours[bone["source"]]: theirs.get(bone["target"])
            for bone in draft(source, target)["bones"]}


def test_a_draft_pairs_by_place_and_hierarchy_and_never_by_name() -> None:
    source, target = character("b", size=0.5, extra=SLEEVES), character("a")
    found = guesses(source, target)
    assert found == {bone: None if bone in SLEEVES else bone for bone in source[0]["names"]}
    # Names that say something else change nothing.
    swapped = character("a", clavicles=False)
    assert guesses(character("a", extra=SLEEVES), swapped) == {
        **found, "left clavicle": None, "right clavicle": None}

    document = draft(source, target)
    assert errors(SCHEMA, document) == []
    listed = {bone["source"]: bone for bone in document["bones"]}
    names = source[0]["names"]
    assert listed[names["left arm"]]["role"] == "left_upper_arm"
    assert listed[names["left arm"]]["distance"] < 1e-5
    assert not any(bone["names_equal"] for bone in document["bones"])
    assert listed[names["left cuff"]]["distance"] is None
    # Parents stand before what hangs on them.
    assert [bone["source"] for bone in document["bones"]][0] == names["hips"]


def test_a_draft_goes_on_past_another_spine_and_into_hands_held_otherwise() -> None:
    def hand(side: str, x: int, at: tuple, along: tuple, size: float) -> dict:
        """Three fingers beside each other across the way the arm points."""
        fingers = {}
        for number in (-1, 0, 1):
            start = [at[axis] + size * 0.08 * along[axis] for axis in range(3)]
            start[1] += size * 0.03 * number
            fingers[f"{side} finger {number}"] = (f"{side} hand", tuple(start))
            fingers[f"{side} tip {number}"] = (f"{side} finger {number}", tuple(
                start[axis] + size * 0.04 * along[axis] for axis in range(3)))
        return fingers

    sides = (("left", 1), ("right", -1))
    lower = {f"{side} forearm": (f"{side} arm", (0.33 * x, 0, 1.21)) for side, x in sides} | {
        f"{side} hand": (f"{side} forearm", (0.45 * x, 0, 0.99)) for side, x in sides}
    source = character("b", extra={
        bone: place for side, x in sides
        for bone, place in hand(side, x, (0.56 * x, 0, 1.07), (0.7071 * x, 0, -0.7071),
                                1.5).items()})
    target = character("a", extra=lower | {
        "upper spine": ("spine", (0, 0, 1.3)), "chest": ("upper spine", (0, 0, 1.4))} | {
        bone: place for side, x in sides
        for bone, place in hand(side, x, (0.45 * x, 0, 0.99), (0.479 * x, 0, -0.878),
                                1.0).items()})
    # Of a longer spine the first bones are taken; what hangs on its end is found all the same.
    same = {bone: bone for bone in source[0]["names"]}
    assert guesses(source, target) == {**same, "chest": "upper spine"}
    assert guesses(target, source) == {**same, "upper spine": "chest", "chest": None}

    # A twist bone of the upper arm does not take the hand beyond the forearm.
    twisted = character("b", extra={"left twist": ("left arm", (0.36, 0, 1.27))})
    found = guesses(twisted, character("a"))
    assert (found["left twist"], found["left hand"]) == (None, "left hand")


def test_the_limb_bones_are_told_from_twist_bones_at_the_same_joint() -> None:
    twist = {"left twist": ("left arm", (0.38, 0, 1.25)),
             "left roll": ("left forearm", (0.38, 0, 1.25))}
    profile, pose = character("b", extra=twist)
    bones = {name: bone for bone, name in profile["names"].items()}
    found = {role: bones[bone] for role, bone in limb_roles(profile, pose).items()}
    assert found == {f"{side}_{role}": f"{side} {bone}" for side in ("left", "right")
                     for role, bone in (("upper_arm", "arm"), ("forearm", "forearm"),
                                        ("thigh", "thigh"), ("calf", "calf"))}


def test_a_mapping_against_the_limbs_is_named() -> None:
    source, target = character("b"), character("a")
    ours, theirs = source[0]["names"], target[0]["names"]
    right = {ours[bone]: theirs[bone] for bone in ours}
    assert contradictions(right, *source, *target) == []
    assert contradictions(equal_names(source[0]), *source, *source) == []

    [said] = contradictions({**right, ours["left forearm"]: theirs["left hand"]},
                            *source, *target)
    assert "left forearm" in said and theirs["left hand"] in said
    [said] = contradictions({**right, ours["right thigh"]: None}, *source, *target)
    assert "right thigh" in said and "no bone" in said
    [said] = contradictions({**right, ours["left hand"]: theirs["right hand"]},
                            *source, *target)
    assert "left arm" in said and "right arm" in said
    # A limb's bone may go to the trunk: nothing measured says that it must not.
    assert contradictions({**right, ours["left hand"]: theirs["chest"]}, *source, *target) == []


def test_a_mapping_file_is_read_only_when_a_person_said_everything() -> None:
    source, target = character("b", extra=SLEEVES), character("a")
    document = draft(source, target)
    with pytest.raises(MappingError, match="reviewed_by is empty"):
        parse_mapping(document, source[0], target[0])
    document["reviewed_by"] = "Tester"
    with pytest.raises(MappingError, match="needs the policy 'drop'"):
        parse_mapping(document, source[0], target[0])
    for bone in document["bones"]:
        if bone["target"] is None:
            bone.update(policy="drop", note="hangs from the sleeve")
    assert errors(SCHEMA, document) == []
    found = parse_mapping(document, source[0], target[0])
    names = source[0]["names"]
    assert found[names["left cuff"]] == {"target": None, "policy": "drop",
                                         "note": "hangs from the sleeve"}
    assert found[names["hips"]]["target"] == target[0]["names"]["hips"]

    def refused(said: str, change) -> None:
        wrong = copy.deepcopy(document)
        change(wrong)
        with pytest.raises(MappingError, match=said):
            parse_mapping(wrong, source[0], target[0])

    refused("schema_version", lambda file: file.update(schema_version="2.0"))
    refused("unknown entries by", lambda file: file.update(by="me"))
    refused("source skeleton is skeleton-x",
            lambda file: file.update(source_skeleton_profile_id="skeleton-x"))
    refused("target skeleton is skeleton-x",
            lambda file: file.update(target_skeleton_profile_id="skeleton-x"))
    refused("lists no bones", lambda file: file.update(bones=[]))
    refused("more than once", lambda file: file["bones"].append(file["bones"][0]))
    refused("no deform bone zz", lambda file: file["bones"][0].update(source="zz"))
    refused("no deform bone zz", lambda file: file["bones"][0].update(target="zz"))
    refused("no target is given", lambda file: file["bones"][0].pop("target"))
    refused("takes no policy", lambda file: file["bones"][0].update(policy="drop"))
    refused("unknown entries weight", lambda file: file["bones"][0].update(weight=1))


def test_the_mapping_is_part_of_the_id_and_without_one_the_id_is_as_before() -> None:
    inputs = ("a", "b", "skeleton-1", {"method": "nearest_surface"}, None)
    assert digest(*inputs) == digest(*inputs, None) == "2326dc815374767b"
    assert len({digest(*inputs), digest(*inputs, "c"), digest(*inputs, "d")}) == 3


def test_bends_are_compared_through_the_mapping() -> None:
    def moved(mesh: str, torn: list[str]) -> dict:
        return {"bend": {"bones_tested": 3, "torn_poses": [
            {"bone": bone, "mesh": mesh, "largest_change": 2.0} for bone in torn]},
            "compound_poses": {"status": "measured", "poses": []}}

    trial = {**moved("part-c", ["Arm", "Neck"]),
             "author": {"mesh": "Shirt", **moved("Shirt", ["B1", "B2", "Ribbon"])}}
    bends = against_author(trial, "part-c", {"B1": "Arm", "B2": "Leg", "Ribbon": None})["bends"]
    assert bends["torn_only_transferred"] == ["Neck"]
    assert bends["torn_only_author"] == ["B2", "Ribbon"]


def test_a_dropped_bone_is_a_finding_with_its_vertices() -> None:
    nothing = {"count": 0, "share": 0.0}
    measured = {"transfer_distance": {"vertex_count": 8, "beyond": [nothing, nothing],
                                      "inside": nothing},
                "body_under_garment": {"on_rim_share": 0.0},
                "dropped_bones": [{"bone": "Ribbon", "vertices": 4, "weight": 2.0}]}
    [said] = findings(measured, {"factor": 1.0},
                      {"size_ratio_band": 1.1, "distance_marks": [0.02, 0.05]})
    assert said["code"] == "bone_dropped"
    assert "4 vertices" in said["text"] and "Ribbon" in said["text"]
