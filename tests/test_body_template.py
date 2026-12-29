"""`body-template` on a made-up base mesh in the form of MakeHuman's, without Blender."""
from __future__ import annotations

import gzip
import json
import math
import os
from pathlib import Path

import body_fit_cases
import pytest
from jsonschema import Draft202012Validator

from modularcharacter import cli
from modularcharacter.core.body_fit import BodyFitError, read_inputs
from modularcharacter.core.body_template import region_of_bone
from modularcharacter.core.inspection.files import sha256_file

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
OUTPUTS = ("template-body.obj", "template-profile.json", "template-landmarks.obj",
           "fit-request-draft.json")
TRUNK = {"spine-1": 1.4, "spine-2": 1.3, "spine-3": 1.1, "spine-4": 1.0, "neck": 1.5, "head": 1.65,
         "head-2": 1.75}
LIMBS = {"arm": (("shoulder", "elbow", "hand"), (0.25, 0.0, 1.45), (0.55, 0.0, 1.05), 0.04,
                 ("Arm", "ForeArm", "Hand")),
         "leg": (("upper-leg", "knee", "ankle"), (0.1, 0.0, 0.85), (0.14, 0.0, 0.1), 0.06,
                 ("UpLeg", "Leg", "Foot"))}


def figure() -> tuple[list, list, dict, dict]:
    """Points and faces in Blender's frame in metres, joints, and vertices per bone: a square
    tube for the trunk with the head, one for each limb, and a box for each foot."""
    points, faces, joints, bones = [], [], {}, {}

    def tube(rings: list[tuple[str, tuple]], half: float, across: tuple) -> None:
        for number, (bone, centre) in enumerate(rings):
            first = len(points)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                points.append((centre[0] + a * half * across[0], centre[1] + b * half,
                               centre[2] + a * half * across[2]))
                bones.setdefault(bone, []).append(len(points) - 1)
            if number:
                faces.extend((first - 4 + i, first - 4 + (i + 1) % 4, first + (i + 1) % 4, first + i)
                             for i in range(4))

    tube([("Hips" if z < 1.05 else "Spine1" if z < 1.5 else "Head", (0.0, 0.0, z))
          for z in (0.92, 1.03, 1.2, 1.35, 1.47, 1.55, 1.8)], 0.15, (1.0, 0.0, 0.0))
    faces.append(tuple(range(len(points) - 4, len(points))))
    joints.update({name: (0.0, 0.0, z) for name, z in TRUNK.items()})
    for word, side, sign in (("Left", "l", 1), ("Right", "r", -1)):
        joints[f"{side}-eye"] = (sign * 0.03, 0.0, 1.68)
        for names, start, end, half, parts in LIMBS.values():
            start, end = ((sign * x, y, z) for x, y, z in (start, end))

            def at(t: float, start: tuple = start, end: tuple = end) -> tuple:
                return tuple(p + (q - p) * t for p, q in zip(start, end, strict=True))

            for name, t in zip(names, (0.0, 0.5, 1.0), strict=True):
                joints[f"{side}-{name}"] = at(t)
            length = math.dist(start, end)
            across = ((start[2] - end[2]) / length, 0.0, (end[0] - start[0]) / length)
            tube([(word + parts[0 if t < 0.5 else 1 if t < 1.0 else 2], at(t))
                  for t in (0.1 * i - 0.05 for i in range(13 if parts[2] == "Hand" else 12))],
                 half, across)
            if parts[2] == "Hand":
                faces.append(tuple(range(len(points) - 4, len(points))))
                joints.update({f"{side}-finger-3-{number}": at(t)
                               for number, t in ((1, 1.2), (3, 1.1), (4, 1.12))})
        joints[f"{side}-foot-1"] = (sign * 0.14, -0.12, 0.0)
        joints[f"{side}-toe-2-3"] = (sign * 0.14, -0.15, 0.02)
        first = len(points)
        points += [(sign * 0.14 + x, y, z) for x in (-.06, .06) for y in (-.2, .05)
                   for z in (-.02, .058)]
        bones[word + "Foot"] = [*bones.get(word + "Foot", ()), *range(first, first + 8)]
        faces.extend(tuple(first + index for index in face) for face in (
            (0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)))
    return points, faces, joints, bones


def write_base(folder: Path) -> tuple[Path, Path]:
    points, faces, joints, bones = figure()
    # As in the real file: the body first, then a cube at each joint, Y up, in decimetres.
    lines, groups, count = [], ["g body"], len(points)
    groups += ["f " + " ".join(f"{index + 1}/1" for index in face) for face in faces]
    for name, (x, y, z) in joints.items():
        groups.append(f"g joint-{name}")
        first = len(points) + 1
        points += [(x + a, y + b, z + c) for a in (-.01, .01) for b in (-.01, .01)
                   for c in (-.01, .01)]
        groups += [f"f {first + a} {first + b} {first + c} {first + d}"
                   for a, b, c, d in ((0, 1, 3, 2), (4, 5, 7, 6))]
    lines = [f"v {x * 10:.6f} {z * 10:.6f} {-y * 10:.6f}" for x, y, z in points]
    folder.mkdir(parents=True, exist_ok=True)
    base, weights = folder / "base.obj", folder / "weights.mixamo.json"
    base.write_text("\n".join(lines + groups) + "\n", encoding="utf-8")
    weights.write_text(json.dumps({"weights": {
        f"mixamorig:{bone}": [[index, 1.0] for index in found] + [[count, 1.0]]
        for bone, found in bones.items()}}), encoding="utf-8")
    return base, weights


def make(folder: Path, base: Path, weights: Path, *more: str) -> int:
    return cli.main(["body-template", str(base), "--weights", str(weights), "--output-root",
                     str(folder / "out"), "--id", "doll", *more])


def profile_in(folder: Path) -> dict:
    return json.loads((folder / "out/doll/template-profile.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def doll(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("doll")
    assert make(folder, *write_base(folder / "in")) == 0
    return folder


def test_the_profile_follows_the_schema_and_names_its_mesh(doll: Path) -> None:
    profile = profile_in(doll)
    schema = json.loads((SCHEMAS / "body-template-profile.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(profile)] == []
    folder = doll / "out/doll"
    assert sorted(path.name for path in folder.iterdir()) == sorted(OUTPUTS)
    digest = sha256_file(folder / "template-body.obj")
    assert profile["asset"]["sha256"] == digest
    assert profile["template_version"] == digest[:12]
    assert "CC0" in profile["provenance"]["source_reference"]


def test_the_regions_share_out_the_body(doll: Path) -> None:
    points, faces, _, _ = figure()
    regions = {region["region_id"]: region for region in profile_in(doll)["regions"]}
    assert sorted(regions) == sorted(["head", "torso"] + [
        f"{part}_{side}" for side in "lr"
        for part in ("upper_arm", "forearm", "hand", "thigh", "shin", "foot")])
    for key, count in (("face_indices", len(faces)), ("vertex_indices", len(points))):
        assert sorted(index for region in regions.values() for index in region[key]) == list(
            range(count))
    # Left is +X in Blender's frame for a body that faces -Y.
    assert all(points[index][0] > 0 for index in regions["hand_l"]["vertex_indices"])
    assert regions["thigh_l"]["surface_area"] == pytest.approx(regions["thigh_r"]["surface_area"])


def test_landmarks_lie_on_the_surface_where_their_names_say(doll: Path) -> None:
    ground = min(point[2] for point in figure()[0])
    marks = {entry["landmark_id"]: entry for entry in profile_in(doll)["landmarks"]}
    assert len(marks) == 120
    for name, place in {"waist_front": (0, -.15, 1.1), "waist_left": (.15, 0, 1.1),
                        "waist_right": (-.15, 0, 1.1), "chest_back": (0, .15, 1.35),
                        "head_top": (0, 0, 1.8), "elbow_l_front": (.4, -.04, 1.25),
                        "elbow_r_back": (-.4, .04, 1.25),
                        # Outer is square to the limb: the arm runs along (0.6, -0.8).
                        "elbow_l_outer": (.4 + .032, 0, 1.25 + .024),
                        "elbow_l_inner": (.4 - .032, 0, 1.25 - .024),
                        "elbow_r_outer": (-.4 - .032, 0, 1.25 + .024),
                        "head_left": (.15, 0, 1.7), "nose_bridge": (0, -.15, 1.68),
                        "hand_l_tip": (.25 + .3 * 1.15, 0, 1.45 - .4 * 1.15),
                        "foot_l_sole": (.14, -.06, -.02), "foot_l_heel": (.14, .05, .05),
                        "foot_r_tip": (-.14, -.2, .02), "foot_r_outer": (-.2, -.06, .05)}.items():
        assert marks[name]["position"] == pytest.approx(
            (place[0], place[1], place[2] - ground), abs=1e-5), name
    assert marks["elbow_l_front"]["region_ids"] == ["upper_arm_l", "forearm_l"]
    assert "shoulder_l_inner" not in marks


def test_the_meshes_are_written_as_blender_reads_them(doll: Path) -> None:
    def vertices(name: str) -> list[tuple[float, ...]]:
        lines = (doll / "out/doll" / name).read_text(encoding="utf-8").splitlines()
        # Blender takes Y up and turns (x, y, z) into (x, -z, y).
        return [(x, -z, y) for x, y, z in (
            map(float, line.split()[1:]) for line in lines if line.startswith("v "))]

    points = figure()[0]
    ground = min(point[2] for point in points)
    for written, (x, y, z) in zip(vertices("template-body.obj"), points, strict=True):
        assert written == pytest.approx((x, y, z - ground), abs=2e-6)
    marks, corners = profile_in(doll)["landmarks"], vertices("template-landmarks.obj")
    assert len(corners) == 6 * len(marks)
    for number, mark in enumerate(marks):
        own = corners[6 * number:6 * number + 6]
        assert [sum(axis) / 6 for axis in zip(*own, strict=True)] == pytest.approx(
            mark["position"], abs=2e-6)


def test_targets_shape_the_body_by_their_weight(tmp_path: Path) -> None:
    base, weights = write_base(tmp_path / "in")
    # The top of the head up by 1 dm.
    top = [index for index, point in enumerate(figure()[0]) if point[2] == 1.8]
    text = "# a comment\n" + "".join(f"{index} 0 1 0\n" for index in top)
    plain, packed = tmp_path / "in/tall.target", tmp_path / "in/tall.target.gz"
    plain.write_text(text, encoding="utf-8")
    packed.write_bytes(gzip.compress(text.encode()))

    def head(*more: str) -> float:
        assert make(tmp_path, base, weights, *more) == 0
        return next(entry["position"][2] for entry in profile_in(tmp_path)["landmarks"]
                    if entry["landmark_id"] == "head_top")

    was = head()
    version = profile_in(tmp_path)["template_version"]
    assert head("--target", str(plain)) == pytest.approx(was + 0.1)
    assert profile_in(tmp_path)["template_version"] != version
    assert "tall.target x 1 sha256" in profile_in(tmp_path)["provenance"]["source_reference"]
    assert head("--target", f"{packed}=0.5", "--target", f"{plain}=-0.2") == pytest.approx(
        was + 0.03)


def test_body_fit_takes_the_draft_once_a_person_has_completed_it(doll: Path) -> None:
    profile = profile_in(doll)
    draft = json.loads((doll / "out/doll/fit-request-draft.json").read_text(encoding="utf-8"))
    assert set(draft["landmarks"]) == {entry["landmark_id"] for entry in profile["landmarks"]}
    source = "a" * 64
    assessment = body_fit_cases.assessment(source)
    assessment["reference"]["sha256"] = profile["asset"]["sha256"]
    assessment["regions"] = [{"region_id": region["region_id"], "status": "complete"}
                             for region in profile["regions"]]
    with pytest.raises(BodyFitError, match="needs a vertex_index"):
        read_inputs(draft, profile, assessment, source)
    for number, entry in enumerate(draft["landmarks"].values()):
        entry.update(vertex_index=number, confidence=1.0)
    with pytest.raises(BodyFitError, match="limits"):
        read_inputs(draft, profile, assessment, source)
    draft["limits"] = dict.fromkeys(draft["limits"], 0.1)
    schema = json.loads((SCHEMAS / "body-fit-request.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(draft)] == []
    given = read_inputs(draft, profile, assessment, source)
    assert given["unused_template_landmarks"] == []
    # Three landmarks are the least for a region, and shared ones do not show how it moved.
    for region in profile["regions"]:
        own = [entry for entry in profile["landmarks"]
               if entry["region_ids"] == [region["region_id"]]]
        assert len(own) >= 4, region["region_id"]
    assert given["region_adjacency"]["torso"] == [
        "head", "upper_arm_l", "thigh_l", "upper_arm_r", "thigh_r"]


@pytest.mark.parametrize("bone, region", [
    ("mixamorig:LeftShoulder", "torso"), ("mixamorig:LeftHandIndex2", "hand_l"),
    ("RightToeBase", "foot_r"), ("Neck", "head"), ("LeftWing", None), ("tail", None)])
def test_bones_belong_to_regions(bone: str, region: str | None) -> None:
    assert region_of_bone(bone) == region


def test_files_that_do_not_fit_are_refused(tmp_path: Path, capsys) -> None:
    base, weights = write_base(tmp_path / "in")
    mesh, given = base.read_text(encoding="utf-8"), json.loads(weights.read_text(encoding="utf-8"))
    broken = tmp_path / "in/broken"
    broken.mkdir()

    def refused(says: str, *more: str, base_text: str = mesh, bones: dict | None = None) -> None:
        (broken / "base.obj").write_text(base_text, encoding="utf-8")
        (broken / "w.json").write_text(json.dumps(bones or given), encoding="utf-8")
        assert make(tmp_path, broken / "base.obj", broken / "w.json", *more) == 2
        assert says in capsys.readouterr().err
        assert not (tmp_path / "out").exists()

    refused("no group `body`", base_text=mesh.replace("g body", "g skin"))
    refused("does not mark the joint l-elbow", base_text=mesh.replace("joint-l-elbow", "joint-x"))
    refused("not a mesh", base_text=mesh.replace("v ", "v one ", 1))
    refused("a vertex it does not have", base_text=mesh + "f 1 2 9999\n")
    refused("not its first vertices", base_text="\n".join(
        line for line in mesh.splitlines() if " 1/1 " not in f"{line} "))
    refused("not a weights file", bones={"rig": {}})
    refused("has the bone tail", bones={"weights": {"tail": [[0, 1.0]]}})
    refused("without weight", bones={"weights": {"Head": [[0, 1.0]]}})
    # The arms' weights changed over: the landmarks of the left arm lie on the right one.
    swapped = {bone.replace("Left", "?").replace("Right", "Left").replace("?", "Right"): entry
               for bone, entry in given["weights"].items()}
    refused("falls on the region", bones={"weights": swapped})
    refused("cannot name a folder", "--id", "../doll")
    target = broken / "bad.target.gz"
    for data in (b"no gzip", gzip.compress(b"99999 0 1 0\n"), gzip.compress(b"0 0 1\n"),
                 gzip.compress(b"0 0 1 0\n" * 9)[:-12]):
        target.write_bytes(data)
        refused("not a target of this mesh", "--target", str(target))
    refused("missing.target", "--target", str(broken / "missing.target"))
    with pytest.raises(SystemExit, match="2"):
        make(tmp_path, base, weights, "--target", f"{target}=much")


@pytest.mark.skipif(not os.environ.get("MAKEHUMAN_BASE_DIR"),
                    reason="MAKEHUMAN_BASE_DIR does not name the downloaded files")
def test_the_real_base_mesh(tmp_path: Path) -> None:
    data = Path(os.environ["MAKEHUMAN_BASE_DIR"])
    assert make(tmp_path, data / "base.obj", data / "weights.mixamo.json") == 0
    profile = profile_in(tmp_path)
    assert (len(profile["regions"]), len(profile["landmarks"])) == (14, 120)
    assert sum(len(region["vertex_indices"]) for region in profile["regions"]) == 13380
