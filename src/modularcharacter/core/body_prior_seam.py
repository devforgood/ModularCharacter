"""Explicit, hash-bound seam construction for two equal boundary loops."""
from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json


class BodyPriorSeamError(ValueError):
    """A seam cannot be constructed safely."""


def _edges(faces: list[tuple[int, int, int]]) -> dict[tuple[int, int], list[tuple[int, int]]]:
    result: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for face in faces:
        for start, end in (
            (face[0], face[1]),
            (face[1], face[2]),
            (face[2], face[0]),
        ):
            result.setdefault(tuple(sorted((start, end))), []).append((start, end))
    return result


def _loop(
    value: Any,
    name: str,
    vertex_count: int,
    edges: dict[tuple[int, int], list[tuple[int, int]]],
) -> list[int]:
    if not isinstance(value, list) or len(value) < 3:
        raise BodyPriorSeamError(f"{name} must contain at least three indices")
    if any(type(index) is not int or index < 0 or index >= vertex_count for index in value):
        raise BodyPriorSeamError(f"{name} contains an invalid vertex index")
    if len(set(value)) != len(value):
        raise BodyPriorSeamError(f"{name} contains repeated vertices")

    directions = []
    for start, end in zip(value, value[1:] + value[:1], strict=True):
        uses = edges.get(tuple(sorted((start, end))), [])
        if len(uses) != 1:
            raise BodyPriorSeamError(
                f"{name} contains an edge that is not a manifold boundary edge"
            )
        directions.append(uses[0] == (start, end))

    if all(directions):
        return value
    if not any(directions):
        return list(reversed(value))
    raise BodyPriorSeamError(f"{name} does not follow a consistent boundary direction")


def _triangle_area_twice(
    vertices: list[tuple[float, float, float]],
    face: tuple[int, int, int],
) -> float:
    a, b, c = (vertices[index] for index in face)
    ab = tuple(b[axis] - a[axis] for axis in range(3))
    ac = tuple(c[axis] - a[axis] for axis in range(3))
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    return math.sqrt(sum(value * value for value in cross))


def _unit_normal(
    vertices: list[tuple[float, float, float]],
    face: tuple[int, int, int],
) -> tuple[float, float, float] | None:
    a, b, c = (vertices[index] for index in face)
    ab = tuple(b[axis] - a[axis] for axis in range(3))
    ac = tuple(c[axis] - a[axis] for axis in range(3))
    normal = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    length = math.sqrt(sum(value * value for value in normal))
    if length <= 1e-12:
        return None
    return tuple(value / length for value in normal)


def _normal_angle_degrees(
    left: tuple[float, float, float] | None,
    right: tuple[float, float, float] | None,
) -> float | None:
    if left is None or right is None:
        return None
    cosine = max(-1.0, min(1.0, sum(left[i] * right[i] for i in range(3))))
    return math.degrees(math.acos(cosine))


def stitch_body_prior_boundary_loops(
    *,
    mesh_path: Path,
    seam_spec_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    """Bridge two caller-supplied equal-sized boundary loops without modifying inputs."""
    mesh = Path(mesh_path).expanduser().resolve()
    spec_path = Path(seam_spec_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    manifest = output.with_suffix(output.suffix + ".seam.json")

    if not mesh.is_file() or not spec_path.is_file():
        raise BodyPriorSeamError("mesh and seam specification must exist")
    if (
        output in {mesh, spec_path}
        or manifest in {mesh, spec_path}
        or output.exists()
        or manifest.exists()
    ):
        raise BodyPriorSeamError("output mesh and manifest must be new paths")

    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BodyPriorSeamError(f"cannot read seam specification: {error}") from error

    if not isinstance(spec, dict) or spec.get("schema_version") != "1.0":
        raise BodyPriorSeamError("unsupported seam specification schema")
    if spec.get("mesh_sha256") != sha256_file(mesh):
        raise BodyPriorSeamError("seam specification is not bound to this exact mesh")

    max_gap = spec.get("max_gap")
    if (
        isinstance(max_gap, bool)
        or not isinstance(max_gap, (int, float))
        or not math.isfinite(max_gap)
        or max_gap <= 0
    ):
        raise BodyPriorSeamError("max_gap must be a finite positive number")

    vertices, faces = _read_ascii_ply(mesh)
    loops = spec.get("boundary_loops")
    if not isinstance(loops, dict):
        raise BodyPriorSeamError("boundary_loops must contain loop_a and loop_b")

    raw_loop_a = loops.get("loop_a")
    raw_loop_b = loops.get("loop_b")
    if not isinstance(raw_loop_a, list) or not isinstance(raw_loop_b, list):
        raise BodyPriorSeamError("boundary_loops must contain loop_a and loop_b arrays")
    if len(raw_loop_a) != len(raw_loop_b):
        raise BodyPriorSeamError("boundary loops must have equal vertex counts")
    edge_directions = _edges(faces)
    loop_a = _loop(raw_loop_a, "loop_a", len(vertices), edge_directions)
    loop_b = _loop(raw_loop_b, "loop_b", len(vertices), edge_directions)
    if set(loop_a) & set(loop_b):
        raise BodyPriorSeamError("boundary loops must not share vertices")

    reversed_b = list(reversed(loop_b))
    best: tuple[float, int, list[int], list[float]] | None = None
    for offset in range(len(loop_a)):
        paired = reversed_b[offset:] + reversed_b[:offset]
        gaps = [
            math.dist(vertices[left], vertices[right])
            for left, right in zip(loop_a, paired, strict=True)
        ]
        score = sum(distance * distance for distance in gaps)
        if best is None or score < best[0]:
            best = (score, offset, paired, gaps)

    assert best is not None
    _, offset, paired_b, gaps = best
    if any(not math.isfinite(distance) or distance > max_gap for distance in gaps):
        raise BodyPriorSeamError("a paired boundary vertex exceeds max_gap")

    seam_faces: list[tuple[int, int, int]] = []
    for index in range(len(loop_a)):
        next_index = (index + 1) % len(loop_a)
        a0, a1 = loop_a[index], loop_a[next_index]
        b0, b1 = paired_b[index], paired_b[next_index]
        seam_faces.extend(((a1, a0, b0), (a1, b0, b1)))

    edge_face_index = {
        tuple(sorted((start, end))): face_index
        for face_index, face in enumerate(faces)
        for start, end in (
            (face[0], face[1]),
            (face[1], face[2]),
            (face[2], face[0]),
        )
    }
    normal_angles = []
    for index in range(len(loop_a)):
        next_index = (index + 1) % len(loop_a)
        for loop, seam_face in (
            (loop_a, seam_faces[index * 2]),
            (paired_b, seam_faces[index * 2 + 1]),
        ):
            edge = tuple(sorted((loop[index], loop[next_index])))
            original_face_index = edge_face_index[edge]
            angle = _normal_angle_degrees(
                _unit_normal(vertices, faces[original_face_index]),
                _unit_normal(vertices, seam_face),
            )
            if angle is not None:
                normal_angles.append(angle)

    gap_mean = sum(gaps) / len(gaps)
    gap_variance = sum((distance - gap_mean) ** 2 for distance in gaps) / len(gaps)
    combined_faces = [*faces, *seam_faces]
    incidence: Counter[tuple[int, int]] = Counter(
        tuple(sorted((start, end)))
        for face in combined_faces
        for start, end in (
            (face[0], face[1]),
            (face[1], face[2]),
            (face[2], face[0]),
        )
    )
    if any(count > 2 for count in incidence.values()):
        raise BodyPriorSeamError("seam would introduce a non-manifold edge")
    for loop in (loop_a, paired_b):
        for start, end in zip(loop, loop[1:] + loop[:1], strict=True):
            if incidence[tuple(sorted((start, end)))] != 2:
                raise BodyPriorSeamError("seam failed to close a requested boundary edge")

    if len({tuple(sorted(face)) for face in combined_faces}) != len(combined_faces):
        raise BodyPriorSeamError("seam would introduce a duplicate triangle")
    if any(_triangle_area_twice(vertices, face) <= 1e-12 for face in seam_faces):
        raise BodyPriorSeamError("seam would introduce a zero-area triangle")

    with output.open("x", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(combined_faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for point in vertices:
            stream.write(f"{point[0]:.9g} {point[1]:.9g} {point[2]:.9g}\n")
        for face in combined_faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")

    report = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "explicit_equal_loop_cyclic_seam_v1",
        "source_mesh_sha256": sha256_file(mesh),
        "output_mesh_sha256": sha256_file(output),
        "output": output.name,
        "boundary_loop_vertex_count": len(loop_a),
        "seam_triangle_count": len(seam_faces),
        "seam_face_start_index": len(faces),
        "seam_face_end_index": len(combined_faces),
        "cyclic_offset": offset,
        "max_gap": max_gap,
        "max_observed_gap": max(gaps),
        "min_observed_gap": min(gaps),
        "mean_observed_gap": gap_mean,
        "gap_standard_deviation": math.sqrt(gap_variance),
        "seam_boundary_normal_angle_max_degrees": max(normal_angles) if normal_angles else None,
        "seam_boundary_normal_angle_mean_degrees": (
            sum(normal_angles) / len(normal_angles) if normal_angles else None
        ),
        "review_reasons": [
            "bridge is not surface fairing or anatomical reconstruction",
            "normal-angle and gap-variation metrics are diagnostic only and have no automatic pass threshold",
            "self-intersections must be checked separately with body-prior-validate",
            "UVs, materials, skin weights and anatomical coverage are not checked",
            "human review remains mandatory; no approval is granted",
        ],
    }
    write_json(manifest, report)
    return report
