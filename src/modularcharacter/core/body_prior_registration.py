"""Rigidly register an MHR candidate into source-mesh landmark space.

The aligned candidate remains a separate mesh. This module does not append faces,
transfer topology, infer missing-region masks, or modify the source mesh.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter.core.body_registration import register_template_landmarks
from modularcharacter.core.inspection.files import sha256_file


class BodyPriorRegistrationError(ValueError):
    """Candidate registration inputs or outputs are unsafe or inconsistent."""


def _point(value: Sequence[float], name: str) -> tuple[float, float, float]:
    if isinstance(value, (str, bytes)) or len(value) != 3:
        raise BodyPriorRegistrationError(f"{name} must contain three coordinates")
    point = tuple(float(component) for component in value)
    if not all(math.isfinite(component) for component in point):
        raise BodyPriorRegistrationError(f"{name} must contain finite coordinates")
    return point


def _inverse_rigid(transform: Sequence[Sequence[float]]) -> tuple[list[list[float]], list[float]]:
    if len(transform) != 4 or any(len(row) != 4 for row in transform):
        raise BodyPriorRegistrationError("registration transform must be 4x4")
    rotation = [[float(transform[row][col]) for col in range(3)] for row in range(3)]
    translation = [float(transform[row][3]) for row in range(3)]
    for row in range(3):
        for col in range(3):
            if not math.isfinite(rotation[row][col]):
                raise BodyPriorRegistrationError("registration transform must be finite")
    if any(not math.isfinite(value) for value in translation):
        raise BodyPriorRegistrationError("registration translation must be finite")
    for row in range(3):
        for col in range(3):
            dot = sum(rotation[k][row] * rotation[k][col] for k in range(3))
            if abs(dot - (1.0 if row == col else 0.0)) > 1e-5:
                raise BodyPriorRegistrationError("registration rotation must be orthonormal")
    determinant = (
        rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
        - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
        + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
    )
    if abs(determinant - 1.0) > 1e-5:
        raise BodyPriorRegistrationError("registration rotation must be proper (determinant +1)")
    inverse_translation = [
        -sum(rotation[row][col] * translation[row] for row in range(3))
        for col in range(3)
    ]
    return [[rotation[col][row] for col in range(3)] for row in range(3)], inverse_translation


def _apply_inverse(point: Sequence[float], inverse: tuple[list[list[float]], list[float]]) -> list[float]:
    rotation, translation = inverse
    return [
        sum(rotation[row][col] * point[col] for col in range(3)) + translation[row]
        for row in range(3)
    ]


def _topology_sha256(faces: Sequence[Sequence[int]]) -> str:
    digest = hashlib.sha256()
    for face in faces:
        digest.update(len(face).to_bytes(4, "little"))
        for index in face:
            digest.update(int(index).to_bytes(8, "little", signed=False))
    return digest.hexdigest()


def _write_ply(path: Path, vertices: Sequence[Sequence[float]],
               faces: Sequence[Sequence[int]]) -> None:
    with path.open("x", encoding="ascii", newline="\\n") as stream:
        stream.write("ply\\nformat ascii 1.0\\n")
        stream.write(f"element vertex {len(vertices)}\\n")
        stream.write("property float x\\nproperty float y\\nproperty float z\\n")
        stream.write(f"element face {len(faces)}\\n")
        stream.write("property list uchar int vertex_indices\\nend_header\\n")
        for vertex in vertices:
            stream.write(f"{vertex[0]:.9g} {vertex[1]:.9g} {vertex[2]:.9g}\\n")
        for face in faces:
            stream.write(f"{len(face)} " + " ".join(str(int(i)) for i in face) + "\\n")


def register_body_prior_candidate(
    *,
    source_mesh_path: Path,
    candidate_mesh_path: Path,
    source_landmarks: Sequence[Mapping[str, Any]],
    candidate_landmarks: Sequence[Mapping[str, Any]],
    output_path: Path,
    max_rms_error: float,
    min_confidence: float = 0.5,
) -> dict[str, Any]:
    """Align candidate points into source space using paired trusted landmarks.

    candidate_landmarks are the template-space points and source_landmarks are
    the corresponding source-space points. The existing registration routine
    computes source->candidate; its rigid inverse is applied to the full candidate.
    """
    source_mesh_path = Path(source_mesh_path).expanduser().resolve()
    candidate_mesh_path = Path(candidate_mesh_path).expanduser().resolve()
    output_path = Path(output_path).expanduser().resolve()
    if not source_mesh_path.is_file() or not candidate_mesh_path.is_file():
        raise BodyPriorRegistrationError("source and candidate mesh files must exist")
    if output_path in {source_mesh_path, candidate_mesh_path}:
        raise BodyPriorRegistrationError("aligned output must not overwrite source or candidate")
    if not math.isfinite(max_rms_error) or max_rms_error <= 0:
        raise BodyPriorRegistrationError("max_rms_error must be finite and positive")
    if not math.isfinite(min_confidence) or not 0 <= min_confidence <= 1:
        raise BodyPriorRegistrationError("min_confidence must be between zero and one")

    from modularcharacter.core.body_prior_candidate import _read_ascii_ply
    candidate_vertices, faces = _read_ascii_ply(candidate_mesh_path)
    registration = register_template_landmarks(
        candidate_landmarks, source_landmarks,
        min_confidence=min_confidence, max_rms_error=max_rms_error,
    )
    inverse = _inverse_rigid(registration["transform_source_to_template"])
    aligned = [_apply_inverse(vertex, inverse) for vertex in candidate_vertices]
    if registration["status"] != "registered":
        raise BodyPriorRegistrationError(
            f"landmark registration exceeds RMS limit: {registration['rms_error']:.6g}"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        raise FileExistsError(f"aligned candidate already exists: {output_path}")
    _write_ply(output_path, aligned, faces)
    report = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "inverse_weighted_rigid_landmark_registration_v1",
        "source": {"file": source_mesh_path.name, "sha256": sha256_file(source_mesh_path)},
        "candidate_input": {
            "file": candidate_mesh_path.name,
            "sha256": sha256_file(candidate_mesh_path),
        },
        "aligned_candidate": {
            "file": output_path.name,
            "sha256": sha256_file(output_path),
            "topology_sha256": _topology_sha256(faces),
            "vertex_count": len(aligned),
            "triangle_count": len(faces),
            "coordinate_system": "source_mesh_landmark_space",
            "unit": "source_landmark_unit",
        },
        "registration": registration,
        "review_reasons": [
            "rigid landmark alignment does not deform anatomy",
            "candidate topology remains different from source topology",
            "missing-region masks and reliable-region preservation are not evaluated",
            "surface intersections and seam continuity are not evaluated",
            "human review is required; this report is not an approval",
        ],
    }
    report_path = output_path.with_suffix(output_path.suffix + ".registration.json")
    if report_path.exists():
        output_path.unlink()
        raise FileExistsError(f"registration report already exists: {report_path}")
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\\n",
                           encoding="utf-8")
    return report
