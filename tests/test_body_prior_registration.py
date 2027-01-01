from __future__ import annotations

from pathlib import Path

import pytest

from modularcharacter.core.body_prior_registration import (
    BodyPriorRegistrationError,
    register_body_prior_candidate,
)


def _write_ply(path: Path, vertices, faces):
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for point in vertices:
            stream.write(f"{point[0]} {point[1]} {point[2]}\n")
        for face in faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")


def test_register_candidate_aligns_full_candidate_into_source_space(tmp_path):
    source = tmp_path / "source.obj"
    source.write_text("immutable source", encoding="ascii")
    candidate = tmp_path / "candidate.ply"
    # Candidate = Rz(90 degrees) * source + (2, 3, 1).
    _write_ply(candidate, [(2, 3, 1), (2, 4, 1), (1, 3, 1), (2, 3, 2)],
               [(0, 1, 2), (0, 3, 1)])
    source_points = [
        {"landmark_id": "a", "position": [0, 0, 0], "confidence": 1.0},
        {"landmark_id": "b", "position": [1, 0, 0], "confidence": 1.0},
        {"landmark_id": "c", "position": [0, 1, 0], "confidence": 1.0},
        {"landmark_id": "d", "position": [0, 0, 1], "confidence": 1.0},
    ]
    candidate_points = [
        {"landmark_id": "a", "position": [2, 3, 1], "confidence": 1.0},
        {"landmark_id": "b", "position": [2, 4, 1], "confidence": 1.0},
        {"landmark_id": "c", "position": [1, 3, 1], "confidence": 1.0},
        {"landmark_id": "d", "position": [2, 3, 2], "confidence": 1.0},
    ]
    output = tmp_path / "aligned.ply"
    report = register_body_prior_candidate(
        source_mesh_path=source, candidate_mesh_path=candidate,
        source_landmarks=source_points, candidate_landmarks=candidate_points,
        output_path=output, max_rms_error=1e-5,
    )
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["registration"]["status"] == "registered"
    assert report["registration"]["rms_error"] < 1e-5
    content = output.read_text(encoding="ascii")
    vertex_lines = content.split("end_header\\n", 1)[1].splitlines()[:4]
    aligned_vertices = [tuple(float(value) for value in line.split()) for line in vertex_lines]
    expected_vertices = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
    for actual, expected in zip(aligned_vertices, expected_vertices, strict=True):
        assert actual == pytest.approx(expected, abs=1e-8)
    assert source.read_text(encoding="ascii") == "immutable source"


def test_register_candidate_rejects_bad_landmark_fit_without_output(tmp_path):
    source = tmp_path / "source.obj"
    source.write_text("source", encoding="ascii")
    candidate = tmp_path / "candidate.ply"
    _write_ply(candidate, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    source_points = [
        {"landmark_id": "a", "position": [0, 0, 0], "confidence": 1.0},
        {"landmark_id": "b", "position": [1, 0, 0], "confidence": 1.0},
        {"landmark_id": "c", "position": [0, 1, 0], "confidence": 1.0},
        {"landmark_id": "d", "position": [0, 0, 1], "confidence": 1.0},
    ]
    candidate_points = [
        {"landmark_id": "a", "position": [0, 0, 0], "confidence": 1.0},
        {"landmark_id": "b", "position": [1, 0, 0], "confidence": 1.0},
        {"landmark_id": "c", "position": [0, 1, 0], "confidence": 1.0},
        {"landmark_id": "d", "position": [5, 5, 5], "confidence": 1.0},
    ]
    output = tmp_path / "aligned.ply"
    with pytest.raises(BodyPriorRegistrationError, match="RMS limit"):
        register_body_prior_candidate(
            source_mesh_path=source, candidate_mesh_path=candidate,
            source_landmarks=source_points, candidate_landmarks=candidate_points,
            output_path=output, max_rms_error=1e-6,
        )
    assert not output.exists()


def test_register_candidate_refuses_to_overwrite_input(tmp_path):
    source = tmp_path / "source.obj"
    source.write_text("source", encoding="ascii")
    candidate = tmp_path / "candidate.ply"
    _write_ply(candidate, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    landmarks = [
        {"landmark_id": "a", "position": [0, 0, 0], "confidence": 1.0},
        {"landmark_id": "b", "position": [1, 0, 0], "confidence": 1.0},
        {"landmark_id": "c", "position": [0, 1, 0], "confidence": 1.0},
    ]
    with pytest.raises(BodyPriorRegistrationError, match="must not overwrite"):
        register_body_prior_candidate(
            source_mesh_path=source, candidate_mesh_path=candidate,
            source_landmarks=landmarks, candidate_landmarks=landmarks,
            output_path=candidate, max_rms_error=1e-5,
        )
