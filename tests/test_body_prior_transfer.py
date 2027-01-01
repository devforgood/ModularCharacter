from __future__ import annotations

import hashlib
import json

import pytest

from modularcharacter.core.body_prior_candidate import _read_ascii_ply
from modularcharacter.core.body_prior_transfer import (
    BodyPriorTransferError,
    build_region_transfer_candidate,
)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_ply(path, vertices, faces):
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


def _bundle(tmp_path):
    source = tmp_path / "source.ply"
    _write_ply(source, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    candidate = tmp_path / "aligned.ply"
    _write_ply(
        candidate,
        [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)],
        [(0, 1, 2), (3, 4, 5)],
    )
    mask = tmp_path / "region-mask.json"
    mask.write_text(json.dumps({
        "schema_version": "1.0",
        "candidate_sha256": _sha(candidate),
        "source_sha256": _sha(source),
        "region_statuses": {
            "torso": "partial",
            "head": "complete",
        },
        "face_region_ids": ["torso", "head"],
    }), encoding="utf-8")
    return source, candidate, mask


def test_transfer_appends_only_faces_from_incomplete_regions(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    output = tmp_path / "composite.ply"
    source_before = source.read_bytes()
    report = build_region_transfer_candidate(
        source_mesh_path=source, aligned_candidate_path=candidate,
        region_mask_path=mask, output_path=output,
    )
    vertices, faces = _read_ascii_ply(output)
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert len(vertices) == 6
    assert len(faces) == 2
    assert faces[0] == (0, 1, 2)
    assert faces[1] == (3, 4, 5)
    assert report["transfer"]["appended_faces_by_region"] == {"torso": 1}
    assert source.read_bytes() == source_before


def test_transfer_rejects_stale_candidate_mask(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    candidate.write_bytes(candidate.read_bytes() + b" ")
    with pytest.raises(BodyPriorTransferError, match="not bound"):
        build_region_transfer_candidate(
            source_mesh_path=source, aligned_candidate_path=candidate,
            region_mask_path=mask, output_path=tmp_path / "composite.ply",
        )


def test_transfer_rejects_unknown_or_missing_face_labels(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    data = json.loads(mask.read_text(encoding="utf-8"))
    data["face_region_ids"] = ["torso"]
    mask.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorTransferError, match="label every"):
        build_region_transfer_candidate(
            source_mesh_path=source, aligned_candidate_path=candidate,
            region_mask_path=mask, output_path=tmp_path / "composite.ply",
        )


def test_transfer_rejects_complete_only_mask(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    data = json.loads(mask.read_text(encoding="utf-8"))
    data["region_statuses"] = {"torso": "complete", "head": "complete"}
    mask.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorTransferError, match="selects no"):
        build_region_transfer_candidate(
            source_mesh_path=source, aligned_candidate_path=candidate,
            region_mask_path=mask, output_path=tmp_path / "composite.ply",
        )



def test_transfer_rejects_mask_bound_to_another_source(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    data = json.loads(mask.read_text(encoding="utf-8"))
    data["source_sha256"] = "0" * 64
    mask.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorTransferError, match="not bound to this source"):
        build_region_transfer_candidate(
            source_mesh_path=source, aligned_candidate_path=candidate,
            region_mask_path=mask, output_path=tmp_path / "composite.ply",
        )


def test_transfer_manifest_cannot_overwrite_region_mask(tmp_path):
    source, candidate, mask = _bundle(tmp_path)
    output = tmp_path / "composite.ply"
    manifest_path = output.with_suffix(output.suffix + ".transfer.json")
    mask.rename(manifest_path)
    with pytest.raises(BodyPriorTransferError, match="must not overwrite inputs"):
        build_region_transfer_candidate(
            source_mesh_path=source, aligned_candidate_path=candidate,
            region_mask_path=manifest_path, output_path=output,
        )
