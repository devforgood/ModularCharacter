from __future__ import annotations

import hashlib
import json

import pytest

from modularcharacter.core.body_prior_candidate import (
    BodyPriorCandidateError,
    validate_body_prior_candidate,
)


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _topology_hash():
    digest = hashlib.sha256()
    digest.update((3).to_bytes(4, "little"))
    for index in (0, 1, 2):
        digest.update(index.to_bytes(8, "little", signed=False))
    return digest.hexdigest()


def _bundle(tmp_path):
    root = tmp_path / "artifacts"
    candidate_dir = root / "candidates"
    candidate_dir.mkdir(parents=True)
    candidate = candidate_dir / "body.ply"
    candidate.write_text(
        "ply\nformat ascii 1.0\nelement vertex 3\n"
        "property float x\nproperty float y\nproperty float z\n"
        "element face 1\nproperty list uchar int vertex_indices\nend_header\n"
        "0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n",
        encoding="ascii",
    )
    source = tmp_path / "source.obj"
    source.write_text("source mesh", encoding="ascii")
    template = tmp_path / "template.json"
    template.write_text('{"template":"test"}', encoding="utf-8")
    fit_result = tmp_path / "fit-result.json"
    fit_result.write_text(json.dumps({
        "schema_version": "1.0",
        "status": "needs_review",
        "source_sha256": _sha(source),
        "template_profile_sha256": _sha(template),
        "confidence": 0.8,
        "residual_rms": 0.01,
        "review_reasons": ["candidate needs a human check"],
        "model": {"model_id": "test"},
        "mesh_artifact": {
            "artifact_uri": "candidates/body.ply",
            "artifact_sha256": _sha(candidate),
            "topology_sha256": _topology_hash(),
            "coordinate_system": "blender_z_up_neg_y_forward",
            "unit": "meter",
            "vertex_count": 3,
            "triangle_count": 1,
            "format": "ply",
        },
    }), encoding="utf-8")
    return fit_result, source, template, root, candidate


def test_candidate_gate_verifies_hashes_and_emits_non_approval_report(tmp_path):
    fit_result, source, template, root, _ = _bundle(tmp_path)
    report = validate_body_prior_candidate(fit_result, source, template, root)
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["validation"]["candidate_topology_hash"] == "passed"
    assert "not an approval" in report["review_reasons"][-1]


def test_candidate_gate_rejects_changed_source_and_template(tmp_path):
    fit_result, source, template, root, _ = _bundle(tmp_path)
    source.write_text("changed source", encoding="ascii")
    with pytest.raises(BodyPriorCandidateError, match="source mesh hash"):
        validate_body_prior_candidate(fit_result, source, template, root)


def test_candidate_gate_rejects_modified_candidate_file(tmp_path):
    fit_result, source, template, root, candidate = _bundle(tmp_path)
    candidate.write_text(candidate.read_text(encoding="ascii") + "\\n", encoding="ascii")
    with pytest.raises(BodyPriorCandidateError, match="file SHA-256"):
        validate_body_prior_candidate(fit_result, source, template, root)


def test_candidate_gate_rejects_path_escape(tmp_path):
    fit_result, source, template, root, _ = _bundle(tmp_path)
    data = json.loads(fit_result.read_text(encoding="utf-8"))
    data["mesh_artifact"]["artifact_uri"] = "../outside.ply"
    fit_result.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorCandidateError, match="safe relative POSIX path"):
        validate_body_prior_candidate(fit_result, source, template, root)


def test_candidate_gate_rejects_invalid_topology_hash(tmp_path):
    fit_result, source, template, root, _ = _bundle(tmp_path)
    data = json.loads(fit_result.read_text(encoding="utf-8"))
    data["mesh_artifact"]["topology_sha256"] = "0" * 64
    fit_result.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorCandidateError, match="topology SHA-256"):
        validate_body_prior_candidate(fit_result, source, template, root)
