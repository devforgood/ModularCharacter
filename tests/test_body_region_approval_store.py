from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.approval.body_reconstruction_store import (
    BODY_REGION_APPROVALS_NAME, body_region_export_blockers,
    record_body_region_approval, standing_body_region_approvals,
)
from modularcharacter.core.approval.records import ApprovalError

REPORT = {"schema_version": "1.1", "source": {"asset_id": "asset-123"},
          "regions": [{"region_id": "left_forearm", "geometry_validation": {
              "status": "needs_review", "review_reasons": ["triangle_flip"]}}]}


def artifacts(folder: Path):
    paths = {}
    for name, key in (("report.json", "report"), ("source.obj", "source_mesh"),
                      ("candidate.obj", "candidate_mesh"), ("topology.json", "topology")):
        path = folder / name
        path.write_text(name, encoding="utf-8")
        paths[key] = path
    return paths


def test_record_is_persisted_and_only_stands_for_exact_artifacts_and_findings(tmp_path):
    paths = artifacts(tmp_path)
    record = record_body_region_approval(tmp_path / "workspace", REPORT, "left_forearm",
        paths, "reviewer", "2026-12-26T12:00:00Z", "0.1.0")
    assert record["subject"] == "body_reconstruction"
    assert standing_body_region_approvals(tmp_path / "workspace", REPORT, paths)["left_forearm"] == record
    assert body_region_export_blockers(tmp_path / "workspace", REPORT, paths) == []
    paths["candidate_mesh"].write_text("changed", encoding="utf-8")
    assert standing_body_region_approvals(tmp_path / "workspace", REPORT, paths) == {}
    assert body_region_export_blockers(tmp_path / "workspace", REPORT, paths)


def test_failed_geometry_never_passes_export_even_if_approval_record_exists(tmp_path):
    paths = artifacts(tmp_path)
    failed = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "failed", "review_reasons": ["invalid_topology"]}}]}
    assert "cannot be approved" in body_region_export_blockers(tmp_path, failed, paths)[0]


def test_candidate_does_not_require_human_approval(tmp_path):
    paths = artifacts(tmp_path)
    candidate = {"schema_version": "1.1", "source": REPORT["source"], "regions": [
        {"region_id": "left_forearm", "geometry_validation": {
            "status": "candidate", "review_reasons": []}}]}
    assert body_region_export_blockers(tmp_path, candidate, paths) == []


def test_approval_file_is_schema_valid_and_replaces_old_region_approval(tmp_path):
    paths = artifacts(tmp_path)
    workspace = tmp_path / "workspace"
    first = record_body_region_approval(workspace, REPORT, "left_forearm", paths,
        "reviewer", "2026-12-26T12:00:00Z", "0.1.0")
    second = record_body_region_approval(workspace, REPORT, "left_forearm", paths,
        "reviewer-2", "2026-12-26T13:00:00Z", "0.1.0")
    document = json.loads((workspace / BODY_REGION_APPROVALS_NAME).read_text(encoding="utf-8"))
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "body-region-approvals.schema.json"
    errors = list(Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8"))).iter_errors(document))
    assert not errors
    assert document["approvals"] == [second]
    assert document["superseded"] == [first]


def test_missing_artifacts_refuse_approval(tmp_path):
    with pytest.raises(ApprovalError, match="missing"):
        record_body_region_approval(tmp_path, REPORT, "left_forearm",
            {"report": tmp_path / "missing"}, "reviewer", "now", "0.1.0")
