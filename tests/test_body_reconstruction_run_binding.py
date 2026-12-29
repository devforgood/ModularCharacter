from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from body_region_cases import geometry
from jsonschema import Draft202012Validator

from modularcharacter import cli, review_cli, run_cli
from modularcharacter.config import PipelineConfig
from modularcharacter.core.body_reconstruction import assess_candidate_region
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
              "regions": [{"region_id": "head", "expected_area": 1.0,
                           "geometry_validation": geometry("needs_review", "boundary_gap")}]}
    report["regions"][0]["candidate_assessment"] = assess_candidate_region(
        report["regions"][0], hashlib.sha256(artifacts["candidate_mesh"].read_bytes()).hexdigest(),
        observed_area=1.0, confidence=1.0,
        evidence=[{"kind": "surface_correspondence", "source": "synthetic-test"}])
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
    schema = cli.read_json(Path(__file__).resolve().parents[1] / "schemas"
                           / "assembly-plan.schema.json")["properties"]["body_reconstruction"]
    assert list(Draft202012Validator(schema).iter_errors(resolved)) == []
    assert resolved["artifacts"]["report"] == binding["report"]
    artifacts["topology"].write_text("new topology", encoding="utf-8")
    _, second = load_body_reconstruction_binding(config_path)
    assert first != second
    assert run_id(["input"], None, "objects", body_binding_fingerprint=first) != run_id(
        ["input"], None, "objects", body_binding_fingerprint=second)


def test_the_same_files_in_a_folder_that_was_moved_are_the_same_run(tmp_path):
    (tmp_path / "before").mkdir()
    config_path, binding, _ = make_binding(tmp_path / "before")
    _, first = load_body_reconstruction_binding(config_path)
    before, after = str(tmp_path / "before"), str(tmp_path / "after")
    moved = json.loads(json.dumps(binding).replace(json.dumps(before)[1:-1],
                                                   json.dumps(after)[1:-1]))
    (tmp_path / "before").rename(tmp_path / "after")
    config_path = tmp_path / "after" / config_path.name
    config_path.write_text(json.dumps(moved), encoding="utf-8")
    resolved, second = load_body_reconstruction_binding(config_path)
    assert resolved["workspace"].startswith(after) and second == first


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


def test_a_binding_no_approval_can_release_is_refused_before_the_run(tmp_path):
    config_path, _, artifacts = make_binding(tmp_path)
    report = cli.read_json(artifacts["report"])
    report["regions"][0]["geometry_validation"] = geometry("failed", "face_flip")
    cli.write_json(artifacts["report"], report)
    with pytest.raises(cli.UsageError, match="no approval can release it.*head"):
        load_body_reconstruction_binding(config_path)


def planned(monkeypatch, binding, output):
    """The stages before the export stood in for; `cli.plan` finds its plan where it is."""
    folders = []

    def plan(*args, variant=None, **kwargs):
        path = output / "assemblies" / ("assembly-1" + (f"-{variant}" if variant else "")) / (
            "assembly-plan.json")
        folders.append(path.parent.name)
        if not path.is_file():
            cli.write_json(path, {
                "status": "validated", "assembly_id": "assembly-1", "policy": {},
                "summary": {"accepted": 1, "part_count": 1},
                "validation": {"result": "passed"}, "output": {"path": "a.blend", "sha256": "0"},
                "parts": [{"source_asset_id": binding["asset_id"], "accepted": True}]})
        return cli.read_json(path), path

    def extract(sources, config, state):
        state.update(workspaces=[output], given=list(sources), files=list(sources))
        return {"findings": [], "outputs": []}

    monkeypatch.setattr(cli, "plan", plan)
    monkeypatch.setattr(run_cli, "extract_stage", extract)
    for stage in ("assemble_stage", "validate_stage"):
        monkeypatch.setattr(run_cli, stage, lambda config, state: {
            "findings": [], "outputs": [state["plan"]]})
    return folders


def test_a_run_waits_for_the_review_of_a_body_region_and_goes_on_when_approved(
        tmp_path, monkeypatch):
    config_path, _, artifacts = make_binding(tmp_path)
    binding, fingerprint = load_body_reconstruction_binding(config_path)
    output = tmp_path / "output"
    folders = planned(monkeypatch, binding, output)
    source = tmp_path / "input.obj"
    source.write_text("input", encoding="utf-8")
    exported = []

    def export(plan_path, config, name):
        cli.body_reconstruction_export_gate(plan_path, cli.read_json(plan_path))
        exported.append(plan_path)
        raise cli.UsageError("far enough")

    monkeypatch.setattr(cli, "export", export)
    config = PipelineConfig(output_root=output)
    given = {"body_reconstruction": binding, "body_binding_fingerprint": fingerprint}

    report, path = run_cli.run([source], config, None, **given)
    assert (report["status"], report["stopped_at"]) == ("needs_review", "export")
    assert "head: needs a standing" in report["stages"][-1]["findings"][0]
    assert "decide" in report["next_steps"][0] and exported == []
    listing = review_cli.list_reviews(path.parent)
    assert listing["state"] == "review_required"
    [request] = listing["requests"]
    done = review_cli.decide(path.parent, request["request_id"], "approve", "reviewer")
    assert done["run_state"] == "approved"

    run_cli.run([source], config, None, **given)
    assert len(exported) == 1

    # The same parts without the evidence: another plan, neither gated nor given it.
    run_cli.run([source], config, None)
    assert len(exported) == 2 and "body_reconstruction" not in cli.read_json(exported[1])
    assert folders[0] == folders[1] != folders[2] == "assembly-1"
    assert "body_reconstruction" in cli.read_json(exported[0])

    # Evidence that changed makes the listing stale, not unreadable.
    artifacts["candidate_mesh"].write_text("changed", encoding="utf-8")
    first = review_cli.list_reviews(path.parent)
    assert "evidence is stale" in first["stale"] and first["requests"] == []
