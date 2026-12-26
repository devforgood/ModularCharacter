from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from jsonschema import Draft202012Validator

from modularcharacter.core.approval.records import ApprovalError
from modularcharacter.core.body_reconstruction import assess_candidate_region
from modularcharacter.core.approval.body_reconstruction_store import (
    BODY_REGION_DECISIONS_NAME, body_region_export_blockers,
    decide_body_region_review, list_body_region_reviews,
)


def fixture(root: Path):
    paths = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = root / name
        path.write_text(name, encoding="utf-8")
        paths[key] = path
    report = {"schema_version": "1.1",
              "source": {"asset_id": "asset-review-test",
                         "sha256": hashlib.sha256(paths["source_mesh"].read_bytes()).hexdigest()},
              "regions": [{"region_id": "left_hand", "expected_area": 1.0, "geometry_validation": {
                  "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    report["regions"][0]["candidate_assessment"] = assess_candidate_region(
        report["regions"][0], hashlib.sha256(paths["candidate_mesh"].read_bytes()).hexdigest(),
        observed_area=1.0, confidence=1.0,
        evidence=[{"kind": "surface_correspondence", "source": "synthetic-test"}],
    )
    report_path = root / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    paths["report"] = report_path
    return report, paths


def test_review_decisions_are_persisted_and_a_later_rejection_blocks_export(tmp_path):
    report, paths = fixture(tmp_path)
    workspace = tmp_path / "workspace"
    request = list_body_region_reviews(workspace, report, paths)[0]
    approved = decide_body_region_review(workspace, report, "left_hand", paths,
        request["request_id"], "approve", "reviewer", "2026-12-26T12:00:00Z", "0.1.0")
    assert approved["decision"] == "approved"
    assert body_region_export_blockers(workspace, report, paths) == []

    rejected = decide_body_region_review(workspace, report, "left_hand", paths,
        request["request_id"], "reject", "reviewer-2", "2026-12-26T13:00:00Z", "0.1.0",
        comment="The wrist boundary is still broken.")
    assert rejected["decision"] == "rejected"
    latest = list_body_region_reviews(workspace, report, paths)[0]
    assert latest["state"] == "rejected"
    assert latest["approval"] is None
    assert latest["history"][0]["standing"] is False
    assert body_region_export_blockers(workspace, report, paths)


def test_changes_requested_requires_a_comment_and_can_be_overridden_by_new_approval(tmp_path):
    report, paths = fixture(tmp_path)
    workspace = tmp_path / "workspace"
    request = list_body_region_reviews(workspace, report, paths)[0]
    with pytest.raises(ApprovalError, match="explain why"):
        decide_body_region_review(workspace, report, "left_hand", paths,
            request["request_id"], "request-changes", "reviewer", "now", "0.1.0")
    decide_body_region_review(workspace, report, "left_hand", paths,
        request["request_id"], "request-changes", "reviewer", "2026-12-26T12:00:00Z",
        "0.1.0", comment="Please inspect the seam again.")
    latest = list_body_region_reviews(workspace, report, paths)[0]
    assert latest["state"] == "changes_requested"
    decide_body_region_review(workspace, report, "left_hand", paths,
        latest["request_id"], "approve", "reviewer-2", "2026-12-26T13:00:00Z", "0.1.0")
    assert list_body_region_reviews(workspace, report, paths)[0]["state"] == "approved"


def test_decision_schema_and_stale_request_refusal(tmp_path):
    report, paths = fixture(tmp_path)
    workspace = tmp_path / "workspace"
    request = list_body_region_reviews(workspace, report, paths)[0]
    result = decide_body_region_review(workspace, report, "left_hand", paths,
        request["request_id"], "reject", "reviewer", "2026-12-26T12:00:00Z",
        "0.1.0", comment="Needs another look.")
    document = json.loads((workspace / BODY_REGION_DECISIONS_NAME).read_text(encoding="utf-8"))
    schema = Path(__file__).resolve().parents[1] / "schemas" / "body-region-decisions.schema.json"
    errors = list(Draft202012Validator(json.loads(schema.read_text(encoding="utf-8"))).iter_errors(document))
    assert not errors
    assert document["decisions"][0] == result["record"]
    paths["candidate_mesh"].write_text("changed", encoding="utf-8")
    with pytest.raises(ApprovalError, match="stale|binding"):
        decide_body_region_review(workspace, report, "left_hand", paths,
            request["request_id"], "approve", "reviewer", "2026-12-26T14:00:00Z", "0.1.0")
