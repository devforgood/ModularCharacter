"""The ComfyUI nodes on what Core and Blender really do, still without ComfyUI.

The nodes' own functions are called as ComfyUI would call them, and they start
Core as real processes (`python -m modularcharacter inspect|run|resume|reviews|
decide`), which start Blender. This shows that the adapter and Core fit
together on a real run. It does not show that ComfyUI loads the nodes.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest
from test_blender_run import BAND, RULES
from test_comfyui_review_extension import REPO

from modularcharacter_review import nodes, pipeline, service
from modularcharacter_review.settings import Settings

pytestmark = pytest.mark.blender


def prepared(tmp_path: Path, blender: str, asset: Path, config: str) -> tuple[Settings, Path]:
    """Settings with one input root that holds the asset and a configuration
    file, and one output root."""
    inputs, out = (tmp_path / "characters").resolve(), (tmp_path / "out").resolve()
    inputs.mkdir()
    out.mkdir()
    shutil.copy(asset, inputs / asset.name)
    (inputs / "pipeline.yaml").write_text(config, encoding="utf-8")
    return Settings(output_roots=(out,), input_roots=(inputs,), python=sys.executable,
                    pythonpath=str(REPO / "src"), blender=blender), out


def test_load_info_run_and_export_info_on_a_sound_asset(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    settings, out = prepared(tmp_path, blender, assets / "humanoid_a.fbx", RULES)
    source = nodes.load_character("humanoid_a.fbx", settings)
    before = (settings.input_roots[0] / "humanoid_a.fbx").read_bytes()

    info = nodes.asset_info(source, 0, settings)
    assert info["inspected"] is True and Path(info["workspace"]).parent == out
    assert info["report"]["source"]["sha256"] == source["sha256"]
    assert info["summary"]["scene"]["mesh_count"] >= 1
    # Asked again, the report is read and Blender is not started.
    again = nodes.asset_info(source, 0, settings, lambda *_: pytest.fail("started again"))
    assert again["inspected"] is False and again["report_sha256"] == info["report_sha256"]

    run = nodes.prepare(source, 0, "Hero", config_file="pipeline.yaml", settings=settings)
    assert run["state"] == "completed" and run["run_status"] == "completed"
    assert run["inputs"] == [{"file_name": "humanoid_a.fbx", "sha256": source["sha256"]}]
    folder, passed = nodes.check_reference(run=run, settings=settings)
    assert passed == run and Path(folder).parent.parent == out
    same, started = nodes.go_on(run, settings, lambda *_: pytest.fail("resumed"))
    assert started is False and same == run

    export = nodes.export_info(run, settings)
    assert export["validated"] is True and export["summary"]["name"] == "Hero"
    assert export["summary"]["missing_files"] == [] and export["summary"]["parts"]
    assert Path(export["folder"]).is_dir() and out in Path(export["folder"]).parents
    # The original asset is what it was.
    assert (settings.input_roots[0] / "humanoid_a.fbx").read_bytes() == before


def test_a_run_stops_for_review_and_goes_on_only_after_a_person_approved(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    settings, out = prepared(tmp_path, blender, assets / "humanoid_t_band.fbx", BAND)
    source = nodes.load_character("humanoid_t_band.fbx", settings)
    run = nodes.prepare(source, 0, config_file="pipeline.yaml", settings=settings)
    # Not an error: a reference that says where the run stands.
    assert (run["state"], run["stopped_at"], run["waiting"]) == ("review_required", "plan", 1)
    with pytest.raises(nodes.ReviewGateClosed):
        nodes.check_reference(run=run, settings=settings)
    with pytest.raises(nodes.NodeError):
        nodes.go_on(run, settings)
    with pytest.raises(nodes.NodeError):
        nodes.export_info(run, settings)
    assert not list(out.rglob("approvals.json"))           # no node approved anything

    # A person approves the pose in the panel (here: the panel's own call to Core).
    run_dir = service.locate(settings, 0, run["run_id"])
    [pose] = service.reviews(settings, run_dir)["requests"]
    status, answer = service.decide(settings, run_dir, pose["request_id"], "approve", "Kim",
                                    "Looked at the converted pose in a test.")
    assert status == 200, json.dumps(answer)
    folder, approved = nodes.check_reference(run=run, settings=settings)
    assert approved["state"] == "approved" and not pipeline.changed_since(run, approved)

    # Continue Run gives the run again; it stops at the next review, which is no error.
    after, started = nodes.go_on(approved, settings)
    assert started is True and after["run_id"] == run["run_id"]
    assert (after["state"], after["stopped_at"]) == ("review_required", "validate")
    assert pipeline.changed_since(run, after)
    with pytest.raises(nodes.NodeError):
        nodes.export_info(after, settings)                 # nothing was exported
    assert not list(out.rglob("export.json"))
