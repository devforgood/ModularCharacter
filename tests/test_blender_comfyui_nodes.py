"""The ComfyUI nodes on what Core and Blender really do, still without ComfyUI.

The nodes' own functions are called as ComfyUI would call them, and they start
Core as real processes (`python -m modularcharacter inspect|run|resume|reviews|
decide`, and the single steps `extract|plan|assemble|validate|export`), which
start Blender. This shows that the adapter and Core fit
together on a real run. It does not show that ComfyUI loads the nodes.
"""
from __future__ import annotations

import json
import shutil
import sys
import warnings
from pathlib import Path

import pytest
from test_blender_run import BAND, RULES
from test_comfyui_review_extension import REPO

from modularcharacter_review import nodes, pipeline, service, step_nodes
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


def test_the_nodes_that_only_show_read_a_real_run_and_change_nothing(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """View Report and Validation Result on what a real run leaves when it stops
    at validation, through real processes of `reviews`."""
    import hashlib

    settings, out = prepared(tmp_path, blender, assets / "humanoid_t_band.fbx", BAND)
    source = nodes.load_character("humanoid_t_band.fbx", settings)
    run = nodes.prepare(source, 0, config_file="pipeline.yaml", settings=settings)
    run_dir = service.locate(settings, 0, run["run_id"])
    [pose] = service.reviews(settings, run_dir)["requests"]
    assert service.decide(settings, run_dir, pose["request_id"], "approve", "Kim",
                          "Looked at the converted pose in a test.")[0] == 200
    after, _ = nodes.go_on(nodes.check_reference(run=run, settings=settings)[1], settings)
    assert (after["state"], after["stopped_at"]) == ("review_required", "validate")

    def tree() -> dict[str, str]:
        return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(out.rglob("*")) if path.is_file()}

    before = tree()
    said, found = nodes.view_report(after, settings)
    view = found["view"]
    assert [stage["stage"] for stage in view["stages"]] == list(pipeline.STAGES)
    by_stage = {stage["stage"]: stage for stage in view["stages"]}
    assert by_stage["assemble"]["status"] == "passed" and by_stage["assemble"]["seconds"] >= 0
    assert by_stage["validate"]["status"] == "needs_review"
    assert by_stage["export"]["status"] == "not_run"
    assert "- validate [검토 필요]" in said and "- export [실행 안 됨]" in said
    assert view["next_steps"] and all(f"- {step}" in said for step in view["next_steps"])

    said, found = nodes.validation_result(after, settings)
    checks = {check["check"]: check for check in found["view"]["checks"]}
    assert found["view"]["result"] == "needs_review" and "structure" in checks
    assert any(check["result"] == "passed" and check["findings"] == []
               for check in checks.values())
    waiting = [check for check in checks.values() if check["result"] == "needs_review"]
    assert waiting and all(check["findings"] and check["approval"] is None for check in waiting)
    for check in waiting:
        assert f"- {check['check']} [검토 필요]" in said
        # Pictures are named when this Blender could draw them, and only by name.
        assert all(name.endswith(".png") and "/" not in name and "\\" not in name
                   for name in check["pictures"])
    assert tree() == before                                # nothing was written


# --- the single steps ----------------------------------------------------------------------

def test_the_step_nodes_take_a_sound_asset_from_load_to_export(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """Load → Extract → (gate) → Plan → Assemble → Validate → (gate) → Export through
    the nodes' own functions, each starting Core's real command as a process."""
    settings, out = prepared(tmp_path, blender, assets / "humanoid_a.fbx", RULES)
    source = nodes.load_character("humanoid_a.fbx", settings)
    before = (settings.input_roots[0] / "humanoid_a.fbx").read_bytes()

    workspace, said = step_nodes.extract_parts(source, 0, config_file="pipeline.yaml",
                                               settings=settings)
    assert workspace["state"] == "clear" and workspace["pose"] == "passed"
    assert workspace["part_count"] >= 1 and workspace["parts_from"] == "extraction"
    assert (out / workspace["asset_id"] / "manifest.json").is_file()
    assert step_nodes.check_step(workspace, settings) == workspace

    plan, said = step_nodes.make_plan([workspace], settings=settings)
    assert (plan["status"], plan["state"]) == ("planned", "clear"), said
    assert plan["assets"] == [workspace["asset_id"]]
    with pytest.raises(nodes.NodeError):
        step_nodes.export(plan, "Hero", settings=settings)        # not assembled yet
    assembled, said = step_nodes.assemble(plan, "pipeline.yaml", settings=settings)
    assert assembled["status"] == "assembled" and "다시 조립하지 않았습니다" not in said
    with pytest.raises(nodes.NodeError):
        step_nodes.assemble(plan, settings=settings)              # the old reference is stale
    # Core's own gate: assembled and not validated is not exported.
    with pytest.raises(nodes.NodeError) as refused:
        step_nodes.export(assembled, "Hero", settings=settings)
    assert "is not validated" in str(refused.value) and not list(out.rglob("export.json"))

    validated, said, view = step_nodes.validate(assembled, "pipeline.yaml", settings=settings)
    assert (validated["status"], validated["state"]) == ("validated", "clear"), said
    assert view["result"] == "passed" and view["pictures"] == []
    assert step_nodes.check_step(validated, settings) == validated

    info = step_nodes.export(validated, "Hero", "pipeline.yaml", settings=settings)
    assert info["validated"] is True and info["summary"]["name"] == "Hero"
    assert info["summary"]["missing_files"] == [] and info["summary"]["parts"]
    assert Path(info["folder"]).parent == out / "assemblies" / plan["assembly_id"]
    assert info["reference"]["exported"] is True

    # Queued again from the top, nothing that stands is done again.
    again, said = step_nodes.extract_parts(source, 0, config_file="pipeline.yaml",
                                           settings=settings)
    assert again == workspace and "다시 추출하지 않았습니다" in said
    kept, said = step_nodes.make_plan([again], settings=settings)
    assert kept == info["reference"] and "그대로 두었습니다" in said
    kept, said = step_nodes.assemble(kept, "pipeline.yaml", settings=settings)
    assert kept == info["reference"] and "다시 조립하지 않았습니다" in said
    # The panel's list names both, and neither asks anything of a person.
    listed = {item["id"]: item for item in service.list_steps(settings, out)["items"]}
    assert listed[workspace["asset_id"]]["state"] == "clear"
    assert listed[plan["assembly_id"]]["status"] == "validated"
    assert not list(out.rglob("approvals.json")) and not list(out.rglob("runs"))
    assert (settings.input_roots[0] / "humanoid_a.fbx").read_bytes() == before


def test_the_step_nodes_stop_for_review_and_go_on_only_after_a_person_approved(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """The asset whose pose is converted and whose band then crosses the body:
    its pose waits for a person at the plan, and two checks at the validation."""
    settings, out = prepared(tmp_path, blender, assets / "humanoid_t_band.fbx", BAND)
    source = nodes.load_character("humanoid_t_band.fbx", settings)
    workspace, said = step_nodes.extract_parts(source, 0, config_file="pipeline.yaml",
                                               settings=settings)
    # Not an error: a reference that says a person is needed.
    assert (workspace["state"], workspace["waiting"]) == ("review_required", 1), said
    assert workspace["derived_from"] and workspace["source_sha256"] != source["sha256"]
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(workspace, settings)
    # Planned all the same, Core's gate rejects the parts; that is no error either,
    # and nothing is assembled from it.
    rejected, said = step_nodes.make_plan([workspace], settings=settings)
    assert (rejected["status"], rejected["state"]) == ("rejected", "review_required"), said
    with pytest.raises(nodes.NodeError):
        step_nodes.assemble(rejected, settings=settings)
    assert not list(out.rglob("approvals.json"))               # no node approved anything

    # A person approves the pose in the panel (here: the panel's own call to Core).
    folder = service.locate_item(settings, 0, workspace["asset_id"], "workspace")
    [pose] = service.reviews(settings, folder, kind="workspace")["requests"]
    status, answer = service.decide(settings, folder, pose["request_id"], "approve", "Kim",
                                    "Looked at the converted pose in a test.",
                                    kind="workspace")
    assert status == 200 and answer["run_state"] == "approved", json.dumps(answer)
    approved = step_nodes.check_step(workspace, settings)
    assert approved["state"] == "approved"
    again, said = step_nodes.extract_parts(source, 0, config_file="pipeline.yaml",
                                           settings=settings)
    assert again == approved and "다시 추출하지 않았습니다" in said    # the approval stands

    plan, said = step_nodes.make_plan([approved], settings=settings)
    assert (plan["status"], plan["state"]) == ("planned", "approved"), said
    assert step_nodes.check_step(plan, settings) == plan
    assembled, _ = step_nodes.assemble(plan, "pipeline.yaml", settings=settings)
    waiting, said, view = step_nodes.validate(assembled, "pipeline.yaml", settings=settings)
    assert (waiting["status"], waiting["state"]) == ("assembled", "review_required"), said
    asked = {check["check"] for check in view["checks"] if check["result"] == "needs_review"}
    assert asked == {"intersections", "pose_deformation"}
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(waiting, settings)
    with pytest.raises(nodes.NodeError) as refused:
        step_nodes.export(waiting, settings=settings)
    assert "is not validated" in str(refused.value) and not list(out.rglob("export.json"))

    if not view["pictures"]:
        # This Blender cannot draw here: a tear cannot be approved unseen, and the
        # plan stays where it is. That the export goes on after approvals is then
        # not shown by this test, and the run says so.
        warnings.warn("No review pictures could be drawn: the export after approvals "
                      "was not tried.", stacklevel=1)
        return
    plan_folder = service.locate_item(settings, 0, plan["assembly_id"], "plan")
    for request in service.reviews(settings, plan_folder, kind="plan")["requests"]:
        if request["state"] != "review_required":
            continue                                           # the pose, approved above
        status, answer = service.decide(
            settings, plan_folder, request["request_id"], "approve", "Kim",
            "Looked at the pictures in a test.",
            [picture["name"] for picture in request["pictures"]], kind="plan")
        assert status == 200, json.dumps(answer)
    passed = step_nodes.check_step(waiting, settings)
    assert (passed["status"], passed["state"]) == ("assembled", "approved")
    info = step_nodes.export(passed, settings=settings)
    assert info["validated"] is False                          # it rests on approvals
    assert {approval["check"] for approval in info["summary"]["validation_approvals"]} == asked
    assert info["summary"]["missing_files"] == []
