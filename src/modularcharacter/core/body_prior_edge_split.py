"""Split boundary edges at explicit correspondence samples without changing the source surface."""
from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json


class BodyPriorEdgeSplitError(ValueError):
    """A boundary edge split cannot be performed safely."""


def _edge_uses(faces: list[tuple[int, int, int]]) -> dict[tuple[int, int], list[tuple[int, int, int]]]:
    uses: dict[tuple[int, int], list[tuple[int, int, int]]] = defaultdict(list)
    for face_index, face in enumerate(faces):
        for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            uses[tuple(sorted((start, end)))].append((face_index, start, end))
    return uses


def split_body_prior_boundary_edges(
    *, mesh_path: Path, split_spec_path: Path, output_path: Path
) -> dict[str, Any]:
    """Split hash-bound boundary edges and return remapped ordered loop sample indices.

    The split specification contains:
      {"schema_version":"1.0", "mesh_sha256":"...", "boundary_loops":{"loop_a":[...]},
       "split_locations":{"loop_a":[{"edge_index":0,"edge_fraction":0.25}, ...]}}

    Each loop must follow the incident face's directed boundary winding. Faces touched
    by one or more split edges are retriangulated as a centroid fan; because the centroid
    lies in the original triangle plane, the original piecewise-planar surface is kept.
    Inputs are immutable and the output remains unapproved.
    """
    mesh = Path(mesh_path).expanduser().resolve()
    spec_path = Path(split_spec_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    manifest = output.with_suffix(output.suffix + ".split.json")
    if not mesh.is_file() or not spec_path.is_file():
        raise BodyPriorEdgeSplitError("mesh and split specification must exist")
    if output in {mesh, spec_path} or manifest in {mesh, spec_path} or output.exists() or manifest.exists():
        raise BodyPriorEdgeSplitError("output mesh and manifest must be new paths")
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BodyPriorEdgeSplitError(f"cannot read split specification: {error}") from error
    if not isinstance(spec, dict) or spec.get("schema_version") != "1.0":
        raise BodyPriorEdgeSplitError("unsupported edge-split specification schema")
    source_hash = sha256_file(mesh)
    if spec.get("mesh_sha256") != source_hash:
        raise BodyPriorEdgeSplitError("split specification is not bound to this exact mesh")
    try:
        vertices, faces = _read_ascii_ply(mesh)
    except (OSError, ValueError) as error:
        raise BodyPriorEdgeSplitError(f"cannot read source mesh: {error}") from error

    loops = spec.get("boundary_loops")
    locations = spec.get("split_locations")
    if not isinstance(loops, dict) or not isinstance(locations, dict) or set(loops) != set(locations):
        raise BodyPriorEdgeSplitError("boundary_loops and split_locations must have matching names")
    uses = _edge_uses(faces)
    normalized: dict[str, list[int]] = {}
    sample_vertices: dict[str, list[int]] = {}
    grouped: dict[tuple[int, int], list[tuple[float, str, int]]] = defaultdict(list)
    sample_count = 0
    for name in sorted(loops):
        loop = loops[name]
        samples = locations[name]
        if not isinstance(name, str) or not name or not isinstance(loop, list) or len(loop) < 3:
            raise BodyPriorEdgeSplitError("each boundary loop must be a named array of at least three indices")
        if len(set(loop)) != len(loop) or any(type(index) is not int or index < 0 or index >= len(vertices) for index in loop):
            raise BodyPriorEdgeSplitError(f"{name} contains invalid or repeated vertex indices")
        if not isinstance(samples, list) or len(samples) < 3:
            raise BodyPriorEdgeSplitError(f"{name} must contain at least three split locations")
        for start, end in zip(loop, loop[1:] + loop[:1], strict=True):
            edge_uses = uses.get(tuple(sorted((start, end))), [])
            if len(edge_uses) != 1 or edge_uses[0][1:] != (start, end):
                raise BodyPriorEdgeSplitError(f"{name} must follow directed manifold boundary edges")
        normalized[name] = loop
        sample_vertices[name] = [-1] * len(samples)
        for sample_index, item in enumerate(samples):
            if not isinstance(item, dict):
                raise BodyPriorEdgeSplitError(f"{name} split locations must be objects")
            edge_index = item.get("edge_index")
            fraction = item.get("edge_fraction")
            if type(edge_index) is not int or not 0 <= edge_index < len(loop):
                raise BodyPriorEdgeSplitError(f"{name} has an invalid edge_index")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction) or not 0.0 <= fraction < 1.0:
                raise BodyPriorEdgeSplitError(f"{name} edge_fraction must be finite and in the range [0, 1)")
            start, end = loop[edge_index], loop[(edge_index + 1) % len(loop)]
            if float(fraction) <= 1e-12:
                sample_vertices[name][sample_index] = start
            else:
                grouped[tuple(sorted((start, end)))].append((float(fraction), name, sample_index))
            sample_count += 1

    if sample_count > 100_000:
        raise BodyPriorEdgeSplitError("at most 100000 boundary samples may be split")
    for edge, entries in grouped.items():
        entries.sort(key=lambda entry: entry[0])
        if any(entries[index][0] - entries[index - 1][0] <= 1e-10 for index in range(1, len(entries))):
            raise BodyPriorEdgeSplitError(f"duplicate split fractions on edge {edge}")

    new_vertices = list(vertices)
    # Samples exactly at an edge start reuse that original vertex; no zero-length split is created.
    edge_split_indices: dict[tuple[int, int], list[tuple[float, int]]] = {}
    for edge, entries in grouped.items():
        start, end = edge
        # Fractions are stored in the direction of the sorted endpoint pair.
        directed_entries: list[tuple[float, str, int]] = []
        for fraction, name, sample_index in entries:
            loop = normalized[name]
            edge_index = locations[name][sample_index]["edge_index"]
            loop_start, loop_end = loop[edge_index], loop[(edge_index + 1) % len(loop)]
            directed_fraction = fraction if (loop_start, loop_end) == (start, end) else 1.0 - fraction
            directed_entries.append((directed_fraction, name, sample_index))
        directed_entries.sort(key=lambda entry: entry[0])
        edge_points: list[tuple[float, int]] = []
        for fraction, name, sample_index in directed_entries:
            left, right = vertices[start], vertices[end]
            point = tuple(left[axis] + (right[axis] - left[axis]) * fraction for axis in range(3))
            vertex_index = len(new_vertices)
            new_vertices.append(point)
            sample_vertices[name][sample_index] = vertex_index
            edge_points.append((fraction, vertex_index))
        edge_split_indices[edge] = edge_points

    output_faces: list[tuple[int, int, int]] = []
    split_face_count = 0
    for face in faces:
        polygon: list[int] = []
        touched = False
        for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0])):
            polygon.append(start)
            edge = tuple(sorted((start, end)))
            edge_points = edge_split_indices.get(edge, [])
            if edge_points:
                touched = True
                if (start, end) == edge:
                    polygon.extend(index for _, index in edge_points)
                else:
                    polygon.extend(index for _, index in reversed(edge_points))
        if not touched:
            output_faces.append(face)
            continue
        split_face_count += 1
        a, b, c = (vertices[index] for index in face)
        center = tuple((a[axis] + b[axis] + c[axis]) / 3.0 for axis in range(3))
        center_index = len(new_vertices)
        new_vertices.append(center)
        for index in range(len(polygon)):
            triangle = (center_index, polygon[index], polygon[(index + 1) % len(polygon)])
            if len(set(triangle)) != 3:
                raise BodyPriorEdgeSplitError("edge split generated a degenerate triangle")
            output_faces.append(triangle)

    if any(index < 0 for indices in sample_vertices.values() for index in indices):
        raise BodyPriorEdgeSplitError("not every correspondence sample was mapped to a split vertex")
    split_boundary_loops: dict[str, list[int]] = {}
    for name, loop in normalized.items():
        ring: list[int] = []
        for edge_index, start in enumerate(loop):
            end = loop[(edge_index + 1) % len(loop)]
            ring.append(start)
            edge = tuple(sorted((start, end)))
            edge_points = edge_split_indices.get(edge, [])
            ordered_points = edge_points if (start, end) == edge else list(reversed(edge_points))
            ring.extend(vertex_index for _, vertex_index in ordered_points)
        split_boundary_loops[name] = ring
    incidence = Counter(
        tuple(sorted((start, end)))
        for face in output_faces
        for start, end in ((face[0], face[1]), (face[1], face[2]), (face[2], face[0]))
    )
    if any(count > 2 for count in incidence.values()):
        raise BodyPriorEdgeSplitError("edge splitting would introduce non-manifold edges")

    with output.open("x", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(new_vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(output_faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for point in new_vertices:
            stream.write(f"{point[0]:.9g} {point[1]:.9g} {point[2]:.9g}\n")
        for face in output_faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")

    report = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "boundary_edge_split_planar_centroid_fan_v1",
        "source_mesh_sha256": source_hash,
        "output_mesh_sha256": sha256_file(output),
        "output": output.name,
        "source_vertex_count": len(vertices),
        "output_vertex_count": len(new_vertices),
        "source_triangle_count": len(faces),
        "output_triangle_count": len(output_faces),
        "split_face_count": split_face_count,
        "boundary_loops": normalized,
        "split_boundary_loops": split_boundary_loops,
        "sample_vertex_indices": sample_vertices,
        "sample_edge_locations": locations,
        "review_reasons": [
            "the original piecewise-planar surface is subdivided without intentional deformation",
            "seam faces have not yet been generated",
            "self-intersection, normal continuity, UVs, materials and skin weights require separate validation",
            "human review remains mandatory; no approval is granted",
        ],
    }
    write_json(manifest, report)
    return report
