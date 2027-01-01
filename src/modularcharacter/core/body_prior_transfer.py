"""Build a conservative composite from explicitly region-labelled candidate faces.

Only faces assigned to partial or missing_geometry regions are appended. Original
source vertices and faces are copied unchanged. The result is an unstitched,
unapproved candidate: no boundary welding or intersection test is performed.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json

TRANSFERABLE_STATUSES = frozenset({"partial", "missing_geometry"})


class BodyPriorTransferError(ValueError):
    """Region transfer input is unsafe, incomplete or inconsistent."""


def _write_ply(path: Path, vertices: Sequence[Sequence[float]],
               faces: Sequence[Sequence[int]]) -> None:
    with path.open("x", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for vertex in vertices:
            if len(vertex) != 3 or any(not math.isfinite(float(v)) for v in vertex):
                raise BodyPriorTransferError("composite contains invalid vertex coordinates")
            stream.write(f"{vertex[0]:.9g} {vertex[1]:.9g} {vertex[2]:.9g}\n")
        for face in faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")


def build_region_transfer_candidate(
    *,
    source_mesh_path: Path,
    aligned_candidate_path: Path,
    region_mask_path: Path,
    output_path: Path,
) -> dict[str, Any]:
    """Append only explicitly labelled incomplete-region faces to a source PLY.

    The mask JSON schema is 1.0 and binds face labels to the exact aligned
    candidate SHA-256. It contains region_statuses and one face_region_ids entry
    per candidate triangle. No face is inferred or relabelled here.
    """
    source_mesh_path = Path(source_mesh_path).expanduser().resolve()
    aligned_candidate_path = Path(aligned_candidate_path).expanduser().resolve()
    region_mask_path = Path(region_mask_path).expanduser().resolve()
    output_path = Path(output_path).expanduser().resolve()
    if not source_mesh_path.is_file() or not aligned_candidate_path.is_file():
        raise BodyPriorTransferError("source and aligned candidate PLY files must exist")
    if source_mesh_path == aligned_candidate_path or output_path in {
        source_mesh_path, aligned_candidate_path, region_mask_path,
    }:
        raise BodyPriorTransferError("transfer output must not overwrite any input")
    try:
        mask = json.loads(region_mask_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise BodyPriorTransferError(f"region mask cannot be read: {error}") from error
    if not isinstance(mask, Mapping) or mask.get("schema_version") != "1.0":
        raise BodyPriorTransferError("unsupported region mask schema")
    candidate_hash = sha256_file(aligned_candidate_path)
    if mask.get("candidate_sha256") != candidate_hash:
        raise BodyPriorTransferError("region mask is not bound to this aligned candidate")
    source_hash = sha256_file(source_mesh_path)
    if mask.get("source_sha256") != source_hash:
        raise BodyPriorTransferError("region mask is not bound to this source mesh")
    statuses = mask.get("region_statuses")
    labels = mask.get("face_region_ids")
    if not isinstance(statuses, Mapping) or not statuses:
        raise BodyPriorTransferError("region_statuses must be a non-empty object")
    if any(not isinstance(key, str) or not key for key in statuses):
        raise BodyPriorTransferError("region IDs must be non-empty strings")
    if any(not isinstance(value, str) or value not in {
        "complete", "partial", "missing_geometry", "clothing_occluded",
        "intentionally_internal", "insufficient_evidence",
    } for value in statuses.values()):
        raise BodyPriorTransferError("region mask contains an unsupported region status")
    source_vertices, source_faces = _read_ascii_ply(source_mesh_path)
    candidate_vertices, candidate_faces = _read_ascii_ply(aligned_candidate_path)
    if not isinstance(labels, list) or len(labels) != len(candidate_faces):
        raise BodyPriorTransferError("face_region_ids must label every candidate triangle")
    if any(not isinstance(region_id, str) or region_id not in statuses for region_id in labels):
        raise BodyPriorTransferError("every candidate face must reference a known region ID")

    selected_faces = [
        (index, face) for index, (face, region_id) in enumerate(zip(
            candidate_faces, labels, strict=True
        )) if statuses[region_id] in TRANSFERABLE_STATUSES
    ]
    if not selected_faces:
        raise BodyPriorTransferError("region mask selects no partial or missing_geometry faces")
    used_candidate_vertices = sorted({
        vertex for _, face in selected_faces for vertex in face
    })
    remap = {
        old_index: len(source_vertices) + new_index
        for new_index, old_index in enumerate(used_candidate_vertices)
    }
    composite_vertices = [
        *source_vertices,
        *(candidate_vertices[index] for index in used_candidate_vertices),
    ]
    composite_faces = [
        *source_faces,
        *[
            tuple(remap[index] for index in face)
            for _, face in selected_faces
        ],
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path = output_path.with_suffix(output_path.suffix + ".transfer.json")
    protected_inputs = {source_mesh_path, aligned_candidate_path, region_mask_path}
    if output_path in protected_inputs or manifest_path in protected_inputs:
        raise BodyPriorTransferError("composite output and manifest must not overwrite inputs")
    if output_path.exists() or manifest_path.exists():
        raise FileExistsError("composite candidate or transfer manifest already exists")
    _write_ply(output_path, composite_vertices, composite_faces)
    appended_by_region: dict[str, int] = {}
    for face_index, _ in selected_faces:
        region_id = labels[face_index]
        appended_by_region[region_id] = appended_by_region.get(region_id, 0) + 1
    report = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "explicit_region_face_append_v1",
        "source": {
            "file": source_mesh_path.name,
            "sha256": source_hash,
            "vertex_count": len(source_vertices),
            "triangle_count": len(source_faces),
        },
        "aligned_candidate": {
            "file": aligned_candidate_path.name,
            "sha256": candidate_hash,
            "triangle_count": len(candidate_faces),
        },
        "region_mask": {
            "file": region_mask_path.name,
            "sha256": sha256_file(region_mask_path),
        },
        "composite_candidate": {
            "file": output_path.name,
            "sha256": sha256_file(output_path),
            "vertex_count": len(composite_vertices),
            "triangle_count": len(composite_faces),
            "source_vertex_count_preserved": len(source_vertices),
            "source_triangle_count_preserved": len(source_faces),
        },
        "transfer": {
            "selected_candidate_face_count": len(selected_faces),
            "appended_candidate_vertex_count": len(used_candidate_vertices),
            "appended_faces_by_region": appended_by_region,
            "excluded_region_statuses": sorted({
                status for status in statuses.values()
                if status not in TRANSFERABLE_STATUSES
            }),
        },
        "review_reasons": [
            "region labels are explicit caller-supplied evidence and were not inferred",
            "candidate faces are appended without boundary welding or seam stitching",
            "source/candidate surface intersections have not been checked",
            "anatomical coverage and source-region preservation require independent validation",
            "human review is required; this report is not an approval",
        ],
    }
    write_json(manifest_path, report)
    return report
