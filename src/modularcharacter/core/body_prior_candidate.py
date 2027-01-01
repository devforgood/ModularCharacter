"""Validate a generated body-prior mesh before it enters human review.

This gate verifies provenance and file integrity only. It does not claim anatomical
coverage, transfer geometry to the source topology, or grant approval.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from modularcharacter.core.inspection.files import sha256_file


class BodyPriorCandidateError(ValueError):
    """A candidate bundle is not safe or internally consistent."""


def _topology_sha256(faces: list[tuple[int, int, int]]) -> str:
    digest = hashlib.sha256()
    for face in faces:
        digest.update((3).to_bytes(4, "little"))
        for index in face:
            digest.update(index.to_bytes(8, "little", signed=False))
    return digest.hexdigest()


def _read_ascii_ply(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    try:
        with path.open("r", encoding="ascii") as stream:
            if stream.readline().strip() != "ply":
                raise BodyPriorCandidateError("candidate is not a PLY file")
            if stream.readline().strip() != "format ascii 1.0":
                raise BodyPriorCandidateError("candidate must use ASCII PLY 1.0")
            vertex_count = face_count = None
            vertex_properties: list[str] = []
            current_element = None
            while True:
                line = stream.readline()
                if not line:
                    raise BodyPriorCandidateError("candidate PLY header is incomplete")
                parts = line.strip().split()
                if not parts:
                    continue
                if parts[0] == "element" and len(parts) == 3:
                    current_element = parts[1]
                    count = int(parts[2])
                    if count < 0:
                        raise BodyPriorCandidateError("candidate PLY counts cannot be negative")
                    if current_element == "vertex":
                        vertex_count = count
                    elif current_element == "face":
                        face_count = count
                elif parts[0] == "property" and current_element == "vertex":
                    if len(parts) == 3:
                        vertex_properties.append(parts[2])
                elif parts[0] == "end_header":
                    break
            if vertex_count is None or face_count is None:
                raise BodyPriorCandidateError("candidate PLY needs vertex and face elements")
            if not {"x", "y", "z"}.issubset(vertex_properties):
                raise BodyPriorCandidateError("candidate PLY needs x, y and z vertex properties")
            vertices = []
            for _ in range(vertex_count):
                values = stream.readline().split()
                if len(values) != len(vertex_properties):
                    raise BodyPriorCandidateError("candidate PLY vertex row has wrong field count")
                row = dict(zip(vertex_properties, values, strict=True))
                point = tuple(float(row[axis]) for axis in ("x", "y", "z"))
                if any(not math.isfinite(value) for value in point):
                    raise BodyPriorCandidateError("candidate PLY has non-finite vertices")
                vertices.append(point)
            faces = []
            for _ in range(face_count):
                values = [int(value) for value in stream.readline().split()]
                if len(values) != 4 or values[0] != 3:
                    raise BodyPriorCandidateError("candidate PLY must contain triangle faces")
                face = tuple(values[1:])
                if any(index < 0 or index >= vertex_count for index in face):
                    raise BodyPriorCandidateError("candidate PLY face index is outside the vertex array")
                if len(set(face)) != 3:
                    raise BodyPriorCandidateError("candidate PLY contains a degenerate face")
                faces.append(face)
    except (OSError, UnicodeError, ValueError, OverflowError) as error:
        if isinstance(error, BodyPriorCandidateError):
            raise
        raise BodyPriorCandidateError(f"candidate PLY cannot be parsed: {error}") from error
    if not vertices or not faces:
        raise BodyPriorCandidateError("candidate PLY must contain vertices and triangles")
    return vertices, faces


def validate_body_prior_candidate(
    fit_result_path: Path,
    source_mesh_path: Path,
    template_profile_path: Path,
    artifact_root: Path,
) -> dict[str, Any]:
    """Validate sidecar, source/profile bindings, candidate hash and PLY topology.

    The returned report is always needs_review and explicitly not approval-ready.
    """
    fit_result_path = Path(fit_result_path).expanduser().resolve()
    source_mesh_path = Path(source_mesh_path).expanduser().resolve()
    template_profile_path = Path(template_profile_path).expanduser().resolve()
    artifact_root = Path(artifact_root).expanduser().resolve()
    try:
        fit_result = json.loads(fit_result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise BodyPriorCandidateError(f"fit-result sidecar cannot be read: {error}") from error
    if not isinstance(fit_result, Mapping) or fit_result.get("schema_version") != "1.0":
        raise BodyPriorCandidateError("unsupported body-prior fit-result schema")
    if fit_result.get("status") != "needs_review":
        raise BodyPriorCandidateError("only needs_review body-prior results can enter this gate")
    source_hash = sha256_file(source_mesh_path)
    template_hash = sha256_file(template_profile_path)
    if source_hash != fit_result.get("source_sha256"):
        raise BodyPriorCandidateError("source mesh hash does not match the fit result")
    if template_hash != fit_result.get("template_profile_sha256"):
        raise BodyPriorCandidateError("template profile hash does not match the fit result")
    artifact = fit_result.get("mesh_artifact")
    if not isinstance(artifact, Mapping):
        raise BodyPriorCandidateError("fit result has no mesh_artifact")
    uri = artifact.get("artifact_uri")
    if not isinstance(uri, str) or not uri:
        raise BodyPriorCandidateError("candidate artifact_uri is missing")
    relative = PurePosixPath(uri)
    if (relative.is_absolute() or not relative.parts
            or any(part in (".", "..") for part in relative.parts)
            or "\\\\" in uri or ":" in uri):
        raise BodyPriorCandidateError("candidate artifact_uri must be a safe relative POSIX path")
    candidate_path = (artifact_root / Path(*relative.parts)).resolve()
    if not candidate_path.is_relative_to(artifact_root) or not candidate_path.is_file():
        raise BodyPriorCandidateError("candidate artifact is missing or escapes its artifact root")
    candidate_hash = sha256_file(candidate_path)
    if candidate_hash != artifact.get("artifact_sha256"):
        raise BodyPriorCandidateError("candidate file SHA-256 does not match the fit result")
    vertices, faces = _read_ascii_ply(candidate_path)
    if len(vertices) != artifact.get("vertex_count"):
        raise BodyPriorCandidateError("candidate vertex count does not match the fit result")
    if len(faces) != artifact.get("triangle_count"):
        raise BodyPriorCandidateError("candidate triangle count does not match the fit result")
    topology_hash = _topology_sha256(faces)
    if topology_hash != artifact.get("topology_sha256"):
        raise BodyPriorCandidateError("candidate topology SHA-256 does not match the fit result")
    if artifact.get("format") != "ply" or artifact.get("unit") != "meter":
        raise BodyPriorCandidateError("candidate must be a metre-unit PLY artifact")
    if artifact.get("coordinate_system") != "blender_z_up_neg_y_forward":
        raise BodyPriorCandidateError("candidate coordinate system is unsupported")
    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "source": {"file": source_mesh_path.name, "sha256": source_hash},
        "template_profile": {"file": template_profile_path.name, "sha256": template_hash},
        "candidate": {
            "file": candidate_path.relative_to(artifact_root).as_posix(),
            "sha256": candidate_hash,
            "topology_sha256": topology_hash,
            "vertex_count": len(vertices),
            "triangle_count": len(faces),
            "coordinate_system": artifact["coordinate_system"],
            "unit": artifact["unit"],
        },
        "fit": {
            "model": fit_result.get("model"),
            "confidence": fit_result.get("confidence"),
            "residual_rms": fit_result.get("residual_rms"),
            "review_reasons": fit_result.get("review_reasons", []),
        },
        "validation": {
            "source_binding": "passed",
            "template_binding": "passed",
            "candidate_file_hash": "passed",
            "candidate_topology_hash": "passed",
            "candidate_ply_structure": "passed",
        },
        "review_reasons": [
            "candidate has not been transferred onto the source mesh topology",
            "source-region preservation and anatomical coverage have not been validated",
            "candidate has not passed Blender geometry and intersection checks",
            "human review is required; this report is not an approval",
        ],
    }
