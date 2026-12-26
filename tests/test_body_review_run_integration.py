from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from modularcharacter.cli import UsageError, read_json\nfrom modularcharacter.core.body_reconstruction import assess_candidate_region
from modularcharacter.core.approval.body_reconstruction_store import current_artifact_hashes
from modularcharacter.review_cli import decide, list_reviews


def make_run(root: Path):
    output = root / "output"
    run = output / "runs" / "run-body-review"
    run.mkdir(parents=True)
    workspace = output / "asset-workspace"
    workspace.mkdir()
    artifacts = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = workspace / name
        path.write_text(name, encoding="utf-8")
        artifacts[key] = path
    body_report = {"schema_version": "1.1",
                   "source": {"asset_id": "asset-run-review",
                              "sha256": hashlib.sha256(artifacts["source_mesh"].read_bytes()).hexdigest()},
                   "regions": [{"region_id": "left_hand", "expected_area": 1.0, "geometry_validation": {
                       "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    body_report_path = workspace / "body-report.json"
    body_report_path.write_text(json.dumps(body_report), encoding="utf-8")
    artifacts["report"] = body_report_path
    plan = {"status": "assembled", "assembly_id": "assembly-run-review",
            "body_reconstruction": {
                "workspace": str(workspace), "report": str(body_report_path),
                "asset_id": "asset-run-review",
                "artifacts": {key: str(value) for key, value in artifacts.items()},
                "hashes": current_artifact_hashes(artifacts)},
            "parts": [{"source_asset_id": "asset-run-review"}]}
    plan_path = output / "assembly-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    plan_hash = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    report = {"run_id": "run-body-review", "status": "needs_review",
              "plan": str(plan_path), "stages": [{"stage": "plan", "outputs": [
                  {"path": str(plan_path), "sha256": plan_hash}]}], "next_steps": []}
    (run / "run-report.json").write_text(json.dumps(report), encoding="utf-8")
    return run


def test_run_reviews_and_decide_include_body_region_requests(tmp_path):
    run = make_run(tmp_path)
    listing = list_reviews(run)
    assert listing["state"] == "review_required"
    assert len(listing["requests"]) == 1
    request = listing["requests"][0]
    assert request["subject"] == "body_reconstruction"
    assert request["region_id"] == "left_hand"
    assert request["approvable"] is True
    assert request["review_files"]

    result = decide(run, request["request_id"], "approve", "reviewer",
                    "Checked the candidate mesh.", "human")
    assert result["status"] == "recorded"
    assert result["run_state"] == "approved"
    assert list_reviews(run)["requests"][0]["state"] == "approved"


def test_run_decide_records_body_region_rejection(tmp_path):
    run = make_run(tmp_path)
    request = list_reviews(run)["requests"][0]
    result = decide(run, request["request_id"], "reject", "reviewer",
                    "The wrist boundary is still broken.", "human")
    assert result["decision"] == "rejected"
    assert result["run_state"] == "rejected"
    assert list_reviews(run)["requests"][0]["state"] == "rejected"


def test_run_review_list_refuses_artifacts_changed_after_run(tmp_path):
    run = make_run(tmp_path)
    report = read_json(run / "run-report.json")
    plan = read_json(Path(report["plan"]))
    candidate = Path(plan["body_reconstruction"]["artifacts"]["candidate_mesh"])
    candidate.write_text("changed after run", encoding="utf-8")
    with pytest.raises(UsageError, match="evidence is stale"):
        list_reviews(run)
