"""Decisions about a garment conversion: its ID, where the garment goes, what is said of
the measurements, and what the gate reads back (docs/CONVERTIBLE.md).

A conversion replaces the author's skinning of a garment by weights taken from the
surface of a reference body on another skeleton. It never passes by itself: its status
is `needs_review` or `failed`. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import (
    deform_parents,
    profile_bones,
    profile_rest_matrices,
)
from modularcharacter.core.rigging.stray import limb_bones
from modularcharacter.core.validation.deformation import body_bones, skeleton_size

ALGORITHM_VERSION = "weight-transfer-v1"
# 1.1: the author's skinning in the same tests; pictures. 1.2: bones by a mapping file.
# 1.3: limbs fitted to the target's joints.
RECORD_SCHEMA_VERSION = "1.3"
RECORD_NAME = "conversion.json"
STATUSES = ("needs_review", "failed")
TRUNK = "trunk"
# The share of a garment's vertices whose nearest body point lies on the rim of the body,
# from which on it is said that the body ends under the garment. Uncalibrated.
BODY_ENDS_SHARE = 0.05
REPLACED = ("The author's skin weights were replaced by weights taken from the reference "
            "body. No measurement says whether that looks right; a person has to.")


class ConversionError(ValueError):
    """The garment cannot be converted as asked."""


def digest(garment_sha256: str, body_sha256: str, target_profile_id: str,
           settings: Mapping[str, Any], given_scale: float | None,
           mapping_sha256: str | None = None) -> str:
    """Sixteen hex digits that are the same for the same inputs only. They cannot come
    from the output: a .blend does not hash the same twice."""
    key = json.dumps([ALGORITHM_VERSION, garment_sha256, body_sha256, target_profile_id,
                      mapping_sha256, dict(settings), given_scale], sort_keys=True)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _body_origins(profile: Mapping[str, Any]) -> list[Sequence[float]]:
    """Where the deform bones of a skeleton profile rest, without those far from the body."""
    origins = {name: [row[3] for row in matrix]
               for name, matrix in profile_rest_matrices(profile).items()}
    return [origins[name]
            for name in sorted(body_bones(deform_parents(profile_bones(profile)), origins))]


def _hip_middle(marks: Mapping[str, Sequence[float]], whose: str) -> list[float]:
    if "left_hip" not in marks or "right_hip" not in marks:
        raise ConversionError(f"The hip joints of the {whose} were not found, so there is "
                              "nothing to place the garment by.")
    return [(marks["left_hip"][axis] + marks["right_hip"][axis]) / 2 for axis in range(3)]


def marks_of(pose_profile: Mapping[str, Any]) -> dict[str, list[float]]:
    return {mark["name"]: list(mark["position"])
            for mark in pose_profile.get("joint_landmarks") or []}


def place(source: Mapping[str, Any], target: Mapping[str, Any],
          source_marks: Mapping[str, Sequence[float]],
          target_marks: Mapping[str, Sequence[float]],
          given: float | None = None) -> dict[str, Any]:
    """The one uniform scale and the translation that bring a garment to another
    character: a point of the garment p goes to `scale` * p + `offset`.

    The scale is the target skeleton's height over the source's, or `given`. The scaled
    skeleton stands on the target's ground, the middle between its hip joints over the
    target's. Also how far the limb joints then lie apart, in shares of the height."""
    ours, theirs = _body_origins(source), _body_origins(target)
    height, target_height = skeleton_size(ours), skeleton_size(theirs)
    if min(height, target_height) <= 0:
        raise ConversionError("One of the skeletons has no size.")
    if given is not None and not (math.isfinite(given) and given > 0):
        raise ConversionError("The scale has to be a number above 0.")
    scale = given if given is not None else target_height / height
    middle, wanted = _hip_middle(source_marks, "garment"), _hip_middle(target_marks, "target")
    offset = [wanted[axis] - scale * middle[axis] for axis in range(2)]
    offset.append(min(point[2] for point in theirs) - scale * min(point[2] for point in ours))
    apart = {name: round(math.dist(
        [scale * source_marks[name][axis] + offset[axis] for axis in range(3)],
        target_marks[name]) / target_height, 6)
        for name in sorted(set(source_marks) & set(target_marks))}
    return {"scale": {"factor": scale,
                      "from": "given" if given is not None else "skeleton_height",
                      "source_height": round(height, 6),
                      "target_height": round(target_height, 6)},
            "offset": offset, "joint_distances": apart}


def limbs_by_bone(profile: Mapping[str, Any], pose_profile: Mapping[str, Any]
                  ) -> dict[str, str]:
    """For every deform bone the limb it belongs to: `left_arm`, `right_leg`, ... or
    `trunk`. An arm starts at the upper arm, a leg at the thigh, as the pose profile
    found them."""
    parents = deform_parents(profile_bones(profile))
    found = dict.fromkeys(parents, TRUNK)
    for kind in ("arm", "leg"):
        starts = (pose_profile.get("parameters") or {}).get(f"{kind}_bones") or {}
        for side, start in starts.items():
            if start in parents:
                found.update(dict.fromkeys(limb_bones(start, parents), f"{side}_{kind}"))
    return found


def limb_change(before: str, after: str) -> str | None:
    """What kind of change it is when a vertex moves with another limb than before."""
    if before == after:
        return None
    if TRUNK in (before, after):
        return "limb_against_trunk"
    return ("opposite_side" if before.split("_")[0] != after.split("_")[0]
            else "arm_against_leg")


def _percent(share: float) -> str:
    return f"{share:.1%}"


def findings(measured: Mapping[str, Any], scale: Mapping[str, Any],
             settings: Mapping[str, Any], fit: Mapping[str, Any] | None = None
             ) -> list[dict[str, str]]:
    """What a reviewer is told, as code and sentence. None of it decides anything."""
    found: list[dict[str, str]] = []

    def say(code: str, text: str) -> None:
        found.append({"code": code, "text": text})

    band, factor = settings["size_ratio_band"], scale["factor"]
    if not 1 / band < factor < band:
        say("scale_large", f"The garment was scaled {factor:.4g} times.")
    if fit:
        # Of the limbs this garment is on.
        worn = {name: fit["segments"][name] for name in sorted(
            {fit["bones"][bone["bone"]] for bone in measured["author_bones"]})}
        long, turned = ((name.replace("_", " "), worn[name][key]) for name, key in (
            (max(worn, key=lambda name: abs(math.log(worn[name]["length_factor"]))),
             "length_factor"),
            (max(worn, key=lambda name: worn[name]["turned_degrees"]), "turned_degrees")))
        say("limbs_fitted",
            "The garment's shape was changed: between the joints it was turned and made longer "
            f"or shorter to those of the target, most of all the {long[0]} ({long[1]:.3g} times "
            f"as long) and the {turned[0]} (turned by {turned[1]:.3g} degrees). A vertex moved "
            f"by up to {measured['fit']['largest_move']:.3g} of the height. How wide the garment "
            "is was not fitted.")
    near, far = settings["distance_marks"]
    distance = measured["transfer_distance"]
    beyond = distance["beyond"]
    if beyond[1]["count"]:
        bones = ", ".join(f"{name} ({count})" for name, count
                          in list(distance["far_bones"].items())[:6])
        say("far_vertices",
            f"{beyond[1]['count']} of {distance['vertex_count']} vertices "
            f"({_percent(beyond[1]['share'])}) lie farther than {far:g} of the height from the "
            f"body, up to {distance['largest']:.3g}; they were given to {bones}.")
    if beyond[0]["count"]:
        say("off_the_body",
            f"{_percent(beyond[0]['share'])} of the vertices lie farther than {near:g} of the "
            f"height from the body; half of all lie within {distance['median']:.3g}.")
    if distance["inside"]["count"]:
        say("inside_the_body",
            f"{distance['inside']['count']} vertices ({_percent(distance['inside']['share'])}) "
            "lie inside the body.")
    under = measured["body_under_garment"]
    if under["on_rim_share"] > BODY_ENDS_SHARE:
        say("body_ends_under_garment",
            f"For {_percent(under['on_rim_share'])} of the vertices the nearest point of the "
            "body is on its rim: the body ends under the garment there, and they were given "
            "the weights of the rim.")
    if measured.get("limb_agreement"):
        texts = {"opposite_side": "changed sides (left against right)",
                 "arm_against_leg": "went from an arm to a leg or back",
                 "limb_against_trunk": "went from a limb to the trunk or back"}
        for kind, text in texts.items():
            count = measured["limb_agreement"]["changed"][kind]
            if count:
                say(kind, f"{count} vertices {text}, by the limb with the most weight.")
    if measured.get("rigid_pieces", {}).get("bending"):
        pieces = measured["rigid_pieces"]
        say("rigid_pieces_bend",
            f"{pieces['bending']} of {pieces['count']} connected pieces that followed one bone "
            "alone, as buckles and plates do, now bend.")
    for bone in measured.get("dropped_bones") or []:
        say("bone_dropped",
            f"{bone['vertices']} vertices were weighted to {bone['bone']}, a bone the target "
            "does not have; they now follow the body.")
    for name in measured.get("other_modifiers") or []:
        say("modifier_kept", f"The modifier {name} was kept as it is; a length in it was not "
                             "scaled.")
    return found


def against_author(trial: Mapping[str, Any], part_id: str,
                   mapping: Mapping[str, str | None] | None = None) -> dict[str, Any]:
    """The figures of the converted garment beside those of the garment as its author made
    it, on its own skeleton in the same bends and poses. Bones have the same names on both,
    or `mapping` gives the target's bone for one of the garment's. Each list names the
    bones of the skeleton it is about.

    A reference that rests on no limit nobody has calibrated; it decides nothing."""
    author, mesh = trial["author"], trial["author"]["mesh"]
    torn = {whose: sorted({pose["bone"] for pose in bend["torn_poses"]})
            for whose, bend in (("author", author["bend"]), ("transferred", trial["bend"]))}
    answers = {bone: bone if mapping is None else mapping.get(bone) for bone in torn["author"]}
    compared: dict[str, Any] = {
        "bends": {
            "bones_tested": {"author": author["bend"]["bones_tested"],
                             "transferred": trial["bend"]["bones_tested"]},
            "torn": torn,
            "torn_only_transferred": sorted(set(torn["transferred"]) - set(answers.values())),
            "torn_only_author": sorted(
                bone for bone, other in answers.items() if other not in torn["transferred"])},
        "poses": []}

    def figures(pose: Mapping[str, Any], name: str) -> dict[str, Any]:
        entry = pose["meshes"][name]
        return {"torn": entry["tears"]["torn"], "long_changes": entry["tears"]["long_changes"],
                "largest_change": entry["tears"]["largest_change"],
                "max_edge_stretch": entry["max_edge_stretch"]}

    theirs = {pose["name"]: pose for pose in author["compound_poses"].get("poses") or []}
    for pose in trial["compound_poses"].get("poses") or []:
        compared["poses"].append({
            "name": pose["name"],
            "author": (figures(theirs[pose["name"]], mesh) if pose["name"] in theirs else None),
            "transferred": figures(pose, part_id)})
    return compared


def comparison_findings(compared: Mapping[str, Any]) -> list[dict[str, str]]:
    """What the comparison comes to, for the reviewer."""
    bends = compared["bends"]
    torn = {whose: len(bones) for whose, bones in bends["torn"].items()}
    found = []
    if torn["transferred"] or torn["author"]:
        only = bends["torn_only_transferred"]
        found.append({
            "code": "bends_against_author",
            "text": f"Turning single bones tears the garment at {torn['transferred']} bones; "
                    f"with its author's weights, on its own skeleton, at {torn['author']}."
                    + (f" Only with the transferred weights: {', '.join(only)}." if only else "")})
    worse = [pose for pose in compared["poses"] if pose["author"]
             and pose["transferred"]["long_changes"] > pose["author"]["long_changes"]]
    if worse:
        found.append({
            "code": "poses_against_author",
            "text": "More edges change their length by too much than with the author's weights: "
                    + ", ".join(f"{pose['name']} ({pose['transferred']['long_changes']} against "
                                f"{pose['author']['long_changes']})" for pose in worse) + "."})
    return found


def worst_bend(trial: Mapping[str, Any]) -> str | None:
    """The bone, or row of bones, whose turn tears the converted garment most."""
    torn = trial["bend"]["torn_poses"]
    return max(torn, key=lambda pose: pose["largest_change"])["bone"] if torn else None


def trial_findings(trial: Mapping[str, Any], part_id: str) -> list[dict[str, str]]:
    """The same for what moving the converted garment on the target skeleton showed."""
    found = []
    compound = trial["compound_poses"]
    if compound["status"] != "measured":
        found.append({"code": "poses_not_measured",
                      "text": f"The compound poses were not tried: {compound['reason']}"})
    elif torn := [pose["name"] for pose in compound["poses"] if part_id in pose["torn_meshes"]]:
        found.append({"code": "tears_in_poses",
                      "text": f"The garment tears in these poses: {', '.join(torn)}."})
    for pair in trial["intersections"]:
        if pair["face_pairs"]:
            found.append({"code": "crosses_the_body",
                          "text": f"Garment and body cross at rest in {pair['face_pairs']} "
                                  "pairs of triangles. Approving the conversion accepts "
                                  "this crossing in every assembly of these two files."})
    return found


def failures(output: Mapping[str, Any], trial: Mapping[str, Any] | None, part_id: str,
             *, weight_sum_tolerance: float, follow_tolerance: float) -> list[str]:
    """Why the converted garment, as read again from its file, is no usable part."""
    said = [f"The file does not hold the garment as it was: {problem}."
            for problem in output["preservation"]["problems"]]
    said += [f"The skeleton in the file is not the target's: {problem}."
             for problem in output["skeleton_problems"]]
    weights = output["weights"]
    if weights["unweighted_vertices"]:
        said.append(f"{weights['unweighted_vertices']} vertices have no weight.")
    if not weights["max_sum_error"] <= weight_sum_tolerance:
        said.append(f"The weights of a vertex miss a sum of 1 by {weights['max_sum_error']:g}.")
    if weights["on_other_bones"]:
        said.append("Weight lies on bones the target does not deform with: "
                    + ", ".join(weights["on_other_bones"]) + ".")
    if not weights["max_difference"] <= weight_sum_tolerance:
        said.append(f"The weights in the file differ by up to {weights['max_difference']:g} "
                    "from the ones that were written.")
    if trial is None:       # not on the target skeleton, so there was nothing to move it on
        return said
    lag = trial["bend"]["follow_error"].get(part_id)
    if lag is None or not lag <= follow_tolerance:
        said.append(f"A vertex does not follow the skeleton; it lags by {lag}.")
    if not trial["bend"]["finite"]:
        said.append("A vertex is at no finite position in a test pose.")
    return said


def check_conversion(record: Mapping[str, Any]) -> list[str]:
    """What is accepted when a conversion is approved. ValueError when it cannot be."""
    if record.get("status") != "needs_review":
        raise ConversionError(f"A conversion with status {record.get('status')!r} cannot be "
                              "approved; only one that needs review can.")
    return [str(reason) for reason in record.get("reasons") or []]


def record_problem(part: Mapping[str, Any], record: Mapping[str, Any] | None) -> str | None:
    """The gate's reason code when a converted part's conversion record cannot speak for
    it, or None: gone, of a version not read here, of another file, or of a failure."""
    said = (part.get("rig") or {}).get("conversion") or {}
    if not isinstance(record, Mapping):
        return "conversion_record_missing"
    if (str(record.get("schema_version")).split(".")[0] != RECORD_SCHEMA_VERSION.split(".")[0]
            or record.get("status") not in STATUSES):
        return "conversion_record_unsupported"
    if record["status"] == "failed":
        return "conversion_failed"
    output = record.get("output") or {}
    target = record.get("target") or {}
    file_hash = (part.get("file") or {}).get("sha256")
    if (not file_hash or not record.get("conversion_id")
            or record["conversion_id"] != said.get("conversion_id")
            or output.get("part_id") != part.get("part_id")
            or output.get("file_sha256") != file_hash
            or target.get("skeleton_profile_id") != (part.get("rig") or {}).get(
                "skeleton_profile_id")):
        return "conversion_record_mismatch"
    return None


def crossing_at_rest(record: Mapping[str, Any], files: Mapping[str, str],
                     target_skeleton_profile_id: str | None) -> dict[str, Any] | None:
    """How the converted garment and its reference body cross at rest, as the conversion
    measured it: `{"a", "b", "face_pairs", ...}`, 0 face pairs when they do not. None
    unless the record is of these two part files (`files`: part ID to SHA-256) on this
    skeleton. Whether a person approved the record is for the caller to know."""
    output = record.get("output") or {}
    target = record.get("target") or {}
    body, trial = target.get("body") or {}, record.get("trial") or {}
    garment, worn_on = output.get("part_id"), body.get("part_id")
    if (record.get("status") != "needs_review" or not garment or not worn_on
            or set(files) != {garment, worn_on}
            or files[garment] != output.get("file_sha256")
            or files[worn_on] != body.get("file_sha256")
            or not target_skeleton_profile_id
            or target.get("skeleton_profile_id") != target_skeleton_profile_id):
        return None
    for pair in trial.get("intersections") or []:
        if {pair["a"], pair["b"]} == {garment, worn_on}:
            return dict(pair)
    return None


def summary(record: Mapping[str, Any]) -> dict[str, Any]:
    """What a plan and an export say of a conversion."""
    source, body = record["source"], record["target"]["body"]
    return {
        "conversion_id": record["conversion_id"],
        "algorithm_version": record["algorithm_version"],
        "tool_version": record["tool_version"],
        "method": record["method"],
        "scale": record["scale"]["factor"],
        "source": {key: source[key] for key in ("asset_id", "part_id", "file_sha256")},
        "body": {key: body[key] for key in ("asset_id", "part_id", "file_sha256")},
        "mapping_sha256": (record.get("mapping") or {}).get("sha256"),
    }


def transferred_sentence(part_id: str, conversion: Mapping[str, Any]) -> str:
    return (f"Skin weights of part {part_id} are not its author's: they were taken from body "
            f"{conversion['body']['part_id']} by method {conversion['method']} "
            f"({conversion['conversion_id']}).")
