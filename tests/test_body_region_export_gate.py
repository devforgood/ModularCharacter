from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from modularcharacter.cli import UsageError, body_reconstruction_export_gate
from modularcharacter.core.approval.body_reconstruction_store import (
    current_artifact_hashes, record_body_region_approval,
)
from modularcharacter.core.body_reconstruction import assess_candidate_region


def fixture_files(root: Path):
    paths = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = root / name
        path.write_text(name, encoding="utf-8")
        paths[key] = path
    report = {"schema_version": "1.1",
              "source": {"asset_id": "asset-export-test",
                         "sha256": hashlib.sha256(paths["source_mesh"].read_bytes()).hexdigest()},
              "regions": [{"region_id": "left_hand", "status": "complete", "expected_area": 1.0,
                  "geometry_validation": {
                      "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    report["regions"][0]["candidate_assessment"] = assess_candidate_region(
        report["regions"][0], hashlib.sha256(paths["candidate_mesh"].read_bytes()).hexdigest(),
        observed_area=0.98, confidence=0.98,
        evidence=[{"kind": "surface_correspondence", "source": "candidate-fit-v1"}],
    )
    report_path = root / "body-report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    paths["report"] = report_path
    return report, paths


def plan_binding(root: Path, paths: dict[str, Path]):
    return {"body_reconstruction": {
        "workspace": str(root / "asset-workspace"),
        "asset_id": "asset-export-test",
        "report": str(paths["report"]),
        "artifacts": {key: str(value) for key, value in paths.items()},
        "hashes": current_artifact_hashes(paths),
    }, "parts": [{"source_asset_id": "asset-export-test"}]}


def test_export_gate_blocks_until_body_region_approval_stands(tmp_path):
    report, paths = fixture_files(tmp_path)
    plan = plan_binding(tmp_path, paths)
    plan_path = tmp_path / "assembly-plan.json"
    with pytest.raises(UsageError, match="needs a standing hash-bound"):
        body_reconstruction_export_gate(plan_path, plan)
    record_body_region_approval(tmp_path / "asset-workspace", report, "left_hand", paths,
                                "reviewer", "2026-12-26T12:00:00Z", "0.1.0")
    assert body_reconstruction_export_gate(plan_path, plan) == []
    paths["candidate_mesh"].write_text("changed", encoding="utf-8")
    with pytest.raises(UsageError, match="artifacts changed after this run was planned"):
        body_reconstruction_export_gate(plan_path, plan)


def test_export_gate_rejects_incomplete_plan_binding(tmp_path):
    with pytest.raises(UsageError, match="must name workspace and artifact paths"):
        body_reconstruction_export_gate(tmp_path / "plan.json",
                                        {"body_reconstruction": {"workspace": "asset"}})


def test_export_gate_is_inactive_when_plan_has_no_body_report(tmp_path):
    assert body_reconstruction_export_gate(tmp_path / "plan.json", {}) == []


def test_export_gate_allows_complete_candidate_to_recover_incomplete_source_region(tmp_path):
    report, paths = fixture_files(tmp_path)
    report["regions"][0]["status"] = "missing_geometry"
    paths["report"].write_text(json.dumps(report), encoding="utf-8")
    plan = plan_binding(tmp_path, paths)
    record_body_region_approval(tmp_path / "asset-workspace", report, "left_hand", paths,
                                "reviewer", "2026-12-26T12:00:00Z", "0.1.0")
    assert body_reconstruction_export_gate(tmp_path / "plan.json", plan) == []


def test_export_gate_blocks_incomplete_candidate_assessment_even_when_geometry_is_candidate(tmp_path):
    report, paths = fixture_files(tmp_path)
    report["regions"][0]["candidate_assessment"] = assess_candidate_region(
        report["regions"][0], hashlib.sha256(paths["candidate_mesh"].read_bytes()).hexdigest(),
        observed_area=0.7, confidence=0.98,
        evidence=[{"kind": "surface_correspondence", "source": "candidate-fit-v1"}],
    )
    paths["report"].write_text(json.dumps(report), encoding="utf-8")
    plan = plan_binding(tmp_path, paths)
    with pytest.raises(UsageError, match="reconstruction coverage is not complete"):
        body_reconstruction_export_gate(tmp_path / "plan.json", plan)


def test_export_gate_rejects_candidate_assessment_bound_to_another_mesh(tmp_path):
    report, paths = fixture_files(tmp_path)
    report["regions"][0]["candidate_assessment"]["candidate_mesh_sha256"] = "f" * 64
    paths["report"].write_text(json.dumps(report), encoding="utf-8")
    plan = plan_binding(tmp_path, paths)
    with pytest.raises(UsageError, match="hash-bound anatomical coverage assessment"):
        body_reconstruction_export_gate(tmp_path / "plan.json", plan)


def test_export_gate_rejects_candidate_mesh_with_incomplete_region_coverage(tmp_path):
    report, paths = fixture_files(tmp_path)
    report["regions"][0]["candidate_assessment"] = assess_candidate_region(
        report["regions"][0], hashlib.sha256(paths["candidate_mesh"].read_bytes()).hexdigest(),
        observed_area=0.7, confidence=0.98,
        evidence=[{"kind": "surface_correspondence", "source": "candidate-fit-v1"}],
    )
    paths["report"].write_text(json.dumps(report), encoding="utf-8")
    plan = plan_binding(tmp_path, paths)
    with pytest.raises(UsageError, match="reconstruction coverage is not complete"):
        body_reconstruction_export_gate(tmp_path / "plan.json", plan)


def test_export_gate_requires_candidate_assessment_for_every_region(tmp_path):
    report, paths = fixture_files(tmp_path)
    report["regions"][0].pop("candidate_assessment")
    paths["report"].write_text(json.dumps(report), encoding="utf-8")
    plan = plan_binding(tmp_path, paths)
    with pytest.raises(UsageError, match="hash-bound anatomical coverage assessment"):
        body_reconstruction_export_gate(tmp_path / "plan.json", plan)
