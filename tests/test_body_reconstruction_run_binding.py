from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from modularcharacter import cli
from modularcharacter.run_cli import (
    build_parser, load_body_reconstruction_binding, plan_stage, resume_arguments, run_id,
)


def make_binding(root: Path):
    workspace = root / "asset-workspace"
    workspace.mkdir()
    artifacts = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = workspace / name
        path.write_text(name, encoding="utf-8")
        artifacts[key] = path
    report = {"schema_version": "1.1",
              "source": {"asset_id": "asset-run-binding",
                         "sha256": hashlib.sha256(artifacts["source_mesh"].read_bytes()).hexdigest()},
              "regions": [{"region_id": "head", "geometry_validation": {
                  "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    report_path = workspace / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    artifacts["report"] = report_path
    binding = {"workspace": str(workspace), "report": str(report_path),
               "artifacts": {key: str(value) for key, value in artifacts.items()}}
    config_path = root / "body-binding.json"
    config_path.write_text(json.dumps(binding), encoding="utf-8")
    return config_path, binding, artifacts


def test_run_parser_accepts_body_reconstruction_binding(tmp_path):
    config_path, _, _ = make_binding(tmp_path)
    args = build_parser().parse_args(["input.obj", "--body-reconstruction", str(config_path)])
    assert args.body_reconstruction == config_path


def test_body_binding_is_resolved_and_changes_run_identity_with_artifact_hashes(tmp_path):
    config_path, binding, artifacts = make_binding(tmp_path)
    resolved, first = load_body_reconstruction_binding(config_path)
    assert resolved["workspace"] == binding["workspace"]
    assert resolved["artifacts"]["report"] == binding["report"]
    artifacts["candidate_mesh"].write_text("new candidate", encoding="utf-8")
    _, second = load_body_reconstruction_binding(config_path)
    assert first != second
    assert run_id(["input"], None, "objects", body_binding_fingerprint=first) != run_id(
        ["input"], None, "objects", body_binding_fingerprint=second)


def test_body_binding_refuses_source_mesh_changed_without_new_report_hash(tmp_path):
    config_path, _, artifacts = make_binding(tmp_path)
    artifacts["source_mesh"].write_text("changed source", encoding="utf-8")
    with pytest.raises(cli.UsageError, match="source mesh"):
        load_body_reconstruction_binding(config_path)


def test_plan_stage_persists_body_binding_before_report_hashing(tmp_path, monkeypatch):
    config_path, _, _ = make_binding(tmp_path)
    binding, _ = load_body_reconstruction_binding(config_path)
    plan_path = tmp_path / "run" / "assembly-plan.json"
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    plan = {"status": "planned", "assembly_id": "assembly-test",
            "policy": {"approvals_used": []},
            "summary": {"accepted": 1, "part_count": 1},
            "parts": [{"source_asset_id": binding["asset_id"]}]}

    def fake_plan(*args, **kwargs):
        cli.write_json(plan_path, plan)
        return dict(plan), plan_path

    monkeypatch.setattr(cli, "plan", fake_plan)
    state = {"workspaces": [workspace], "run_dir": tmp_path / "run",
             "parts": None, "anchors": None, "body_reconstruction": binding}
    plan_stage(None, state)
    stored = cli.read_json(plan_path)
    assert stored["body_reconstruction"] == binding


def test_body_binding_config_must_have_exact_artifact_keys(tmp_path):
    config_path, binding, _ = make_binding(tmp_path)
    binding["artifacts"].pop("topology")
    config_path.write_text(json.dumps(binding), encoding="utf-8")
    with pytest.raises(cli.UsageError, match="must name report"):
        load_body_reconstruction_binding(config_path)


def test_resume_arguments_rechecks_and_reuses_body_binding_file(tmp_path):
    config_path, _, _ = make_binding(tmp_path)
    root = tmp_path / "output"
    run_dir = root / "runs" / "run-test"
    run_dir.mkdir(parents=True)
    input_path = tmp_path / "input.obj"
    input_path.write_text("input", encoding="utf-8")
    report = {
        "run_id": "run-test", "inputs": [{"sha256": hashlib.sha256(b"input").hexdigest()}],
        "chosen_parts": [],
        "invocation": {
            "inputs": [str(input_path)], "output_root": str(root), "name": None,
            "mode": None, "segmentation": None, "refine_material": [], "anchors": None,
            "parts": [], "config": None, "blender": None,
            "body_reconstruction": {"path": str(config_path),
                                    "sha256": hashlib.sha256(config_path.read_bytes()).hexdigest()},
        },
    }
    arguments = resume_arguments(report, run_dir)
    assert f"--body-reconstruction={config_path}" in arguments
    config_path.write_text("{}", encoding="utf-8")
    with pytest.raises(cli.UsageError, match="Body reconstruction binding"):
        resume_arguments(report, run_dir)
