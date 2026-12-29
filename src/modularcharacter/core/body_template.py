"""Make a body template and its profile from the MakeHuman base mesh.

The base mesh marks joints with small helper cubes inside the body. A landmark has to lie on
the surface, where somebody can find it on another character too, so rays go from the joint
to the front, the back and the sides, and the landmark is where they leave the body. The regions
come from the weights of a rig. Standard library only; no MakeHuman code is used.
"""
from __future__ import annotations

import gzip
import json
import math
import zlib
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple

from modularcharacter.core.formats import COORDINATE_SYSTEM

UNITS = 0.1      # The base mesh is in decimetres; a template is in metres.
CENTRAL = {"Hips": "torso", "Spine": "torso", "Spine1": "torso", "Spine2": "torso",
           "Neck": "head", "Head": "head"}
SIDED = {"Shoulder": "torso", "Arm": "upper_arm", "ForeArm": "forearm", "Hand": "hand",
         "UpLeg": "thigh", "Leg": "shin", "Foot": "foot", "ToeBase": "foot"}
LIMBS = (("torso", "upper_arm"), ("upper_arm", "forearm"), ("forearm", "hand"),
         ("torso", "thigh"), ("thigh", "shin"), ("shin", "foot"))
RING = ("front", "back", "outer", "inner")

Vector = tuple[float, float, float]


class BodyTemplateError(ValueError):
    """The files are not what a template can be made from."""


class BaseMesh(NamedTuple):
    points: list[Vector]            # as the file has them: Y up, facing +Z, decimetres
    faces: list[tuple[int, ...]]    # of the body, without helpers
    joints: dict[str, list[int]]    # vertices of the cube that marks each joint


def _sub(a: Vector, b: Vector) -> Vector:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Vector, b: Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vector, b: Vector) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _across(vector: Vector, *axes: Vector) -> Vector:
    """The unit vector left of `vector` when its part along each unit axis is taken away."""
    for axis in axes:
        along = _dot(vector, axis)
        vector = _sub(vector, (axis[0] * along, axis[1] * along, axis[2] * along))
    length = math.sqrt(_dot(vector, vector))
    if length < 1e-6:
        raise BodyTemplateError("a limb of the mesh points to the front or the side")
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def _middle(points: Sequence[Vector]) -> Vector:
    return tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))


def read_base_mesh(path: Path) -> BaseMesh:
    """The body and the joint marks of MakeHuman's base.obj."""
    points: list[Vector] = []
    groups: dict[str, list[tuple[int, ...]]] = {}
    group = ""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            kind, _, rest = line.partition(" ")
            if kind == "v":
                x, y, z = (float(value) for value in rest.split()[:3])
                points.append((x, y, z))
            elif kind == "g":
                group = rest.strip()
            elif kind == "f":
                groups.setdefault(group, []).append(
                    tuple(int(corner.split("/")[0]) - 1 for corner in rest.split()))
    except (UnicodeDecodeError, ValueError) as error:
        raise BodyTemplateError(f"{path.name} is not a mesh that can be read: {error}") from error
    faces = groups.get("body")
    if not faces:
        raise BodyTemplateError(f"{path.name} has no group `body`; it is not MakeHuman's base mesh")
    if any(not 0 <= index < len(points) for found in groups.values()
           for face in found for index in face):
        raise BodyTemplateError(f"{path.name} has a face with a vertex it does not have")
    joints = {name.removeprefix("joint-"): sorted({index for face in found for index in face})
              for name, found in groups.items() if name.startswith("joint-")}
    used = {index for face in faces for index in face}
    if used != set(range(len(used))):
        raise BodyTemplateError(f"the body of {path.name} is not its first vertices")
    return BaseMesh(points, faces, joints)


def apply_target(points: list[Vector], path: Path, weight: float) -> list[Vector]:
    """The points moved by one MakeHuman target file, plain or gzipped."""
    moved = list(points)
    try:
        data = path.read_bytes()
        text = (gzip.decompress(data) if path.suffix == ".gz" else data).decode("utf-8")
        for line in text.splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            index, *offset = line.split()
            x, y, z = (float(value) * weight for value in offset)
            if int(index) < 0:
                raise ValueError("negative vertex index")
            was = moved[int(index)]
            moved[int(index)] = (was[0] + x, was[1] + y, was[2] + z)
    except (EOFError, OSError, ValueError, IndexError, zlib.error) as error:
        raise BodyTemplateError(f"{path.name} is not a target of this mesh: {error}") from error
    return moved


def region_of_bone(bone: str) -> str | None:
    name = bone.rpartition(":")[2]
    if name in CENTRAL:
        return CENTRAL[name]
    for word, side in (("Left", "l"), ("Right", "r")):
        if name.startswith(word):
            rest = name.removeprefix(word)
            region = "hand" if rest.startswith("Hand") else SIDED.get(rest)
            return region if region in (None, "torso") else f"{region}_{side}"
    return None


def region_weights(path: Path, count: int) -> list[dict[str, float]]:
    """How much each of the first `count` vertices belongs to each region."""
    found: list[dict[str, float]] = [{} for _ in range(count)]
    try:
        weights = json.loads(path.read_text(encoding="utf-8"))["weights"]
        for bone, entries in weights.items():
            region = region_of_bone(bone)
            if region is None:
                raise BodyTemplateError(
                    f"{path.name} has the bone {bone}; the weights of the Mixamo rig are needed")
            for index, weight in entries:
                if index < count:
                    found[index][region] = found[index].get(region, 0.0) + float(weight)
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise BodyTemplateError(f"{path.name} is not a weights file of MakeHuman") from error
    bare = sum(not entry or max(entry.values()) <= 0 for entry in found)
    if bare:
        raise BodyTemplateError(f"{path.name} leaves {bare} vertices of the body without weight")
    return found


def _strongest(entries: Sequence[Mapping[str, float]]) -> str:
    total: dict[str, float] = {}
    for entry in entries:
        for region, weight in entry.items():
            total[region] = total.get(region, 0.0) + weight
    return max(sorted(total), key=total.get)


class _Surface:
    """The body as triangles, to find where a ray leaves it."""

    def __init__(self, points: Sequence[Vector], faces: Sequence[Sequence[int]]) -> None:
        self.triangles = []
        for number, face in enumerate(faces):
            for i in range(1, len(face) - 1):
                a, b, c = points[face[0]], points[face[i]], points[face[i + 1]]
                self.triangles.append((number, a, _sub(b, a), _sub(c, a)))

    def hit(self, start: Vector, way: Vector, last: bool) -> tuple[Vector, int] | None:
        """Place and face where a ray first meets the surface, or meets it last."""
        best = None
        for number, a, u, v in self.triangles:
            p = _cross(way, v)
            scale = _dot(u, p)
            if abs(scale) < 1e-15:
                continue
            t = _sub(start, a)
            x = _dot(t, p) / scale
            if not -1e-9 <= x <= 1.0 + 1e-9:
                continue
            q = _cross(t, u)
            y = _dot(way, q) / scale
            if y < -1e-9 or x + y > 1.0 + 1e-9:
                continue
            far = _dot(v, q) / scale
            if far > 1e-9 and (best is None or (far > best[0] if last else far < best[0])):
                best = (far, number)
        if best is None:
            return None
        return tuple(start[i] + way[i] * best[0] for i in range(3)), best[1]


def _rays(joint: Callable[[str], Vector]) -> list[tuple[str, str, Vector, Vector, list[str], bool]]:
    """Name, description, start, direction and regions of every landmark, and whether the last
    place the ray meets counts."""
    found = []
    ahead, up, left = (0.0, -1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)

    def opposite(way: Vector) -> Vector:
        return (-way[0], -way[1], -way[2])

    for name, places, regions, text in (
            ("chest", ("spine-1", "spine-2"), ["torso"], "chest, below the armpits"),
            ("waist", ("spine-3",), ["torso"], "waist"),
            ("pelvis", ("spine-4",), ["torso"], "pelvis, above the hip joints"),
            ("neck", ("neck",), ["head", "torso"], "base of the neck")):
        for side, way in (("front", ahead), ("back", opposite(ahead)), ("left", left),
                          ("right", opposite(left))):
            found.append((f"{name}_{side}", f"{text}, {side}", _middle([*map(joint, places)]), way,
                          regions, False))
    found.append(("head_top", "top of the head", joint("head"), up, ["head"], True))
    found.append(("head_back", "back of the head", joint("head"), opposite(ahead), ["head"], True))
    skull = _middle((joint("head"), joint("head-2")))
    for name, text, start, way in (
            ("head_front", "forehead", skull, ahead),
            ("head_left", "side of the skull, left", skull, left),
            ("head_right", "side of the skull, right", skull, opposite(left)),
            ("nose_bridge", "between the eyes", _middle((joint("l-eye"), joint("r-eye"))), ahead)):
        found.append((name, text, start, way, ["head"], True))

    for side, word, out in (("l", "left", left), ("r", "right", opposite(left))):
        for bones, regions, names in (
                (("shoulder", "elbow", "hand"), ("torso", "upper_arm", "forearm", "hand"),
                 ("shoulder", "elbow", "wrist")),
                (("upper-leg", "knee", "ankle"), ("torso", "thigh", "shin", "foot"),
                 ("hip", "knee", "ankle"))):
            a, b, c = (joint(f"{side}-{bone}") for bone in bones)
            own = [region if region == "torso" else f"{region}_{side}" for region in regions]

            def ring(name: str, text: str, place: Vector, along: Vector, belongs: list[str],
                     ways: Sequence[str], side: str = side, word: str = word,
                     out: Vector = out) -> None:
                front = _across(ahead, along)
                outer = _across(out, along, front)
                for way in ways:
                    direction = {"front": front, "back": opposite(front), "outer": outer,
                                 "inner": opposite(outer)}[way]
                    found.append((f"{name}_{side}_{way}", f"{word} {text}, {way}", place, direction,
                                  belongs, False))

            upper, whole, lower = (_across(_sub(q, p)) for p, q in ((a, b), (a, c), (b, c)))
            # Inwards from the first joint lies the trunk, not the limb.
            ring(names[0], names[0], a, upper, own[0:2], RING[:3])
            ring(regions[1], f"{regions[1].replace('_', ' ')}, halfway", _middle((a, b)), upper,
                 [own[1]], RING)
            ring(names[1], names[1], b, whole, own[1:3], RING)
            ring(regions[2], f"{regions[2]}, halfway", _middle((b, c)), lower, [own[2]], RING)
            ring(names[2], names[2], c, lower, own[2:4], RING)

        # Hand and foot need landmarks of their own: those of the wrist and the ankle move with
        # the forearm and the shin as well.
        wrist, knuckle = joint(f"{side}-hand"), joint(f"{side}-finger-3-1")
        ring("hand", "hand, halfway to the middle knuckle", _middle((wrist, knuckle)),
             _across(_sub(knuckle, wrist)), [f"hand_{side}"], RING)
        # The last mark of a finger is not always inside it.
        last = joint(f"{side}-finger-3-3")
        found.append((f"hand_{side}_tip", f"{word} middle finger, tip", last,
                      _across(_sub(joint(f"{side}-finger-3-4"), last)), [f"hand_{side}"], False))
        arch = _middle((joint(f"{side}-ankle"), joint(f"{side}-foot-1")))
        for name, text, start, way in (
                ("top", "top", arch, up), ("sole", "sole", arch, opposite(up)),
                ("outer", "outer", arch, out), ("inner", "inner", arch, opposite(out)),
                ("heel", "heel", arch, opposite(ahead)),
                ("tip", "tip of the second toe", joint(f"{side}-toe-2-3"), ahead)):
            found.append((f"foot_{side}_{name}", f"{word} foot, {text}", start, way,
                          [f"foot_{side}"], False))
    return found


def region_adjacency() -> list[list[str]]:
    pairs = [["head", "torso"]]
    for side in ("l", "r"):
        pairs += [[one if one == "torso" else f"{one}_{side}", f"{other}_{side}"]
                  for one, other in LIMBS]
    return pairs


def build_template(mesh: BaseMesh, points: Sequence[Vector],
                   weights: Sequence[Mapping[str, float]]) -> dict:
    """Vertices, faces, regions and landmarks of the body, in metres in Blender's frame,
    standing on the ground."""
    count = len(weights)
    ground = min(point[1] for point in points[:count])

    def placed(point: Vector) -> Vector:
        return (point[0] * UNITS, -point[2] * UNITS, (point[1] - ground) * UNITS)

    def joint(name: str) -> Vector:
        if name not in mesh.joints:
            raise BodyTemplateError(f"the base mesh does not mark the joint {name}")
        return _middle([placed(points[index]) for index in mesh.joints[name]])

    body = [placed(point) for point in points[:count]]
    face_regions = [_strongest([weights[index] for index in face]) for face in mesh.faces]
    vertex_regions = [_strongest([entry]) for entry in weights]
    regions = {region: {"region_id": region, "surface_area": 0.0, "face_indices": [],
                        "vertex_indices": []} for region in sorted(set(face_regions))}
    for number, (face, region) in enumerate(zip(mesh.faces, face_regions, strict=True)):
        regions[region]["face_indices"].append(number)
        for i in range(1, len(face) - 1):
            a, b, c = body[face[0]], body[face[i]], body[face[i + 1]]
            normal = _cross(_sub(b, a), _sub(c, a))
            regions[region]["surface_area"] += 0.5 * math.sqrt(_dot(normal, normal))
    for index, region in enumerate(vertex_regions):
        if region in regions:
            regions[region]["vertex_indices"].append(index)

    surface = _Surface(body, mesh.faces)
    landmarks = []
    for name, text, start, way, belongs, last in _rays(joint):
        met = surface.hit(start, way, last)
        if met is None:
            raise BodyTemplateError(f"no surface lies in the direction of the landmark {name}")
        if face_regions[met[1]] not in belongs:
            raise BodyTemplateError(f"the landmark {name} falls on the region "
                                    f"{face_regions[met[1]]}, not on {' or '.join(belongs)}")
        landmarks.append({
            "landmark_id": name, "name": text, "position": [round(value, 6) for value in met[0]],
            "confidence": 1.0, "region_ids": list(belongs),
            "evidence": "where a ray from the joint mark leaves the body"})
    return {"points": body, "faces": mesh.faces, "regions": list(regions.values()),
            "landmarks": landmarks}


def profile_of(template: Mapping, *, template_id: str, asset_id: str, asset_sha256: str,
               created_by: str, source_reference: str) -> dict:
    """The template profile. A mesh with another hash is another version."""
    return {
        "schema_version": "1.0", "template_id": template_id, "template_version": asset_sha256[:12],
        "asset": {"asset_id": asset_id, "sha256": asset_sha256, "media_type": "model/obj"},
        "coordinate_system": COORDINATE_SYSTEM, "unit_scale": 1.0,
        "canonical_orientation": {"up_axis": "Z", "forward_axis": "-Y", "handedness": "right"},
        "regions": template["regions"], "landmarks": template["landmarks"],
        "provenance": {"created_by": created_by, "source_reference": source_reference}}


def request_draft(template: Mapping) -> dict:
    """A `body-fit` request to complete: `body-fit` refuses it while a null is left."""
    return {
        "schema_version": "1.0",
        "landmarks": {entry["landmark_id"]: {"vertex_index": None, "confidence": None}
                      for entry in template["landmarks"]},
        "region_adjacency": region_adjacency(), "protected_vertex_indices": [],
        "limits": dict.fromkeys(
            ("falloff_radius", "max_displacement", "max_residual_spread", "max_rms_error"))}


def _obj_vertex(point: Vector) -> str:
    # OBJ has Y up; Blender reads (x, y, z) as (x, -z, y).
    return f"v {point[0]:.6f} {point[2]:.6f} {-point[1]:.6f}\n"


def body_obj(template: Mapping) -> str:
    return "o template_body\n" + "".join(map(_obj_vertex, template["points"])) + "".join(
        "f " + " ".join(str(index + 1) for index in face) + "\n" for face in template["faces"])


def landmarks_obj(landmarks: Sequence[Mapping], size: float = 0.008) -> str:
    """A small octahedron named after each landmark, to look at beside the body."""
    corners = [tuple(sign * size if axis == i else 0.0 for i in range(3))
               for axis in range(3) for sign in (1, -1)]
    lines = []
    for number, entry in enumerate(landmarks):
        x, y, z = entry["position"]
        lines.append(f"o {entry['landmark_id']}\n")
        lines += [_obj_vertex((x + a, y + b, z + c)) for a, b, c in corners]
        lines += [f"f {6 * number + a} {6 * number + b} {6 * number + c}\n"
                  for a, b, c in ((1, 3, 5), (3, 2, 5), (2, 4, 5), (4, 1, 5),
                                  (3, 1, 6), (2, 3, 6), (4, 2, 6), (1, 4, 6))]
    return "".join(lines)
