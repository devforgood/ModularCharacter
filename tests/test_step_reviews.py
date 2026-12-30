"""What Core says of a plan or an asset workspace that no run stands behind
(`reviews --plan`, `reviews --workspace`, `reviews --steps`, `decide --plan`,
`decide --workspace`), and what the single steps print with `--json`.

Everything here is Core's real code in this process on files built by hand.
No test here starts Blender: the steps are tried only where they end before
Blender would be started. What they do with Blender is in
`test_blender_comfyui_nodes.py`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from test_review_requests import (
    ASSEMBLY, ASSET, SEAMS, WARNINGS, errors, gate_run, said, validation_run, write,
)

from modularcharacter import cli
from modularcharacter.cli import main
from modularcharacter.core.approval.body_reconstruction_store import current_artifact_hashes
from modularcharacter.core.approval.validation import CHECKS as APPROVABLE_CHECKS
from modularcharacter.core.review.requests import REVIEWS_VERSION, step_state

OTHER = "asset-" + "c" * 16


def workspace(root: Path, asset: str = ASSET, *, pose: str | None = "needs_review",
              extraction: str | None = "completed", source: str = "5" * 64) -> Path:
    """An asset workspace as `extract` leaves it, as far as `reviews` reads it."""
    folder = root / asset
    stages = {} if extraction is None else {"extraction": {
        "status": extraction, "mode": "auto", "part_count": 2, "rig_status": "rigged"}}
    write(folder / "manifest.json", {"asset_id": asset, "stages": stages,
                                     "source": {"file_name": "hero.fbx", "sha256": source}})
    if pose is not None:
        write(folder / "pose-profile.json", {
            "pose_profile_id": "pose-1", "status": pose, "result_pose": "a_pose",
            "target_pose": "a_pose", "source_pose": "t_pose", "rig_status": "rigged",
            "normalization_method": "bone_transform",
            "warnings": WARNINGS if pose != "passed" else []})
    return folder


def pictures_beside(root: Path) -> Path:
    """The pictures `validate --review-pictures` draws beside a plan."""
    folder = root / "assemblies" / ASSEMBLY / "review" / "validation"
    folder.mkdir(parents=True)
    assembled = hashlib.sha256(b"assembled").hexdigest()
    for name in ("assembled.png", "seams.png", "pose_deformation.png"):
        (folder / name).write_bytes(name.encode())
    write(folder / "pictures.json", {
        name: assembled for name in ("assembled", "seams", "pose_deformation")})
    return folder


# --- the state of something that is not a run ----------------------------------------------

def test_one_word_for_where_a_step_stands() -> None:
    def states(*names: str) -> list[dict]:
        return [{"state": name} for name in names]

    assert step_state(False, []) == "clear"                   # nothing is asked of anybody
    assert step_state(False, states("review_required")) == "review_required"
    assert step_state(False, states("approved", "approved")) == "approved"
    assert step_state(False, states("approved", "rejected")) == "rejected"
    assert step_state(True, []) == "failed"
    assert step_state(True, states("approved")) == "failed"   # no approval answers it


# --- a workspace ---------------------------------------------------------------------------

def test_a_workspace_by_itself_asks_for_the_pose_that_did_not_pass(tmp_path: Path, capsys
                                                                   ) -> None:
    folder = workspace(tmp_path)
    assert main(["reviews", "--workspace", str(folder)]) == 1
    listing = said(capsys)
    assert listing["reviews_version"] == REVIEWS_VERSION == "1.5"
    assert listing["scope"] == "workspace" and listing["scope_id"] == ASSET
    assert listing["run_id"] is None and listing["report"] is None
    assert listing["resume_command"] is None and listing["running"] is None
    assert listing["state"] == "review_required"
    [request] = listing["requests"]
    assert request["subject"] == "pose" and request["scope_id"] == ASSET
    assert request["approvable"] and request["findings"] == WARNINGS
    found = listing["workspace"]
    assert Path(found["path"]) == folder.resolve() and found["asset_id"] == ASSET
    assert found["manifest_sha256"] == hashlib.sha256(
        (folder / "manifest.json").read_bytes()).hexdigest()
    assert found["extraction"] == {"status": "completed", "mode": "auto", "part_count": 2,
                                   "rig_status": "rigged", "error": None}
    assert found["pose"]["status"] == "needs_review" and found["pose"]["warnings"] == WARNINGS
    assert found["segmentation"] is None and found["derived_from"] is None
    assert found["source"]["sha256"] == "5" * 64

    # The decision is the record `approve` writes, in the workspace; no run is named.
    identity = request["request_id"]
    assert main(["decide", "--workspace", str(folder), identity, "--decision", "reject",
                 "--reviewer", "Lee"]) == 2                    # a "no" says why
    assert said(capsys)["reason"] == "bad_input"
    assert main(["decide", "--workspace", str(folder), identity, "--decision", "approve",
                 "--reviewer", "Kim", "--comment", "arms checked"]) == 0
    done = said(capsys)
    assert done["status"] == "recorded" and done["run_state"] == "approved"
    assert done["next"] == "Give the step again: nothing here starts it."
    document = json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
    assert errors("approvals.schema.json", document) == []
    assert document["approvals"] == [done["record"]] and done["record"]["kind"] == "human"
    assert main(["reviews", "--workspace", str(folder)]) == 0
    listing = said(capsys)
    assert listing["state"] == "approved" and listing["requests"][0]["state"] == "approved"

    # The profile changed: the approval is of another file, and the request is another.
    profile = folder / "pose-profile.json"
    profile.write_text(profile.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert main(["reviews", "--workspace", str(folder)]) == 1
    assert said(capsys)["requests"][0]["request_id"] != identity
    assert main(["decide", "--workspace", str(folder), identity, "--decision", "approve",
                 "--reviewer", "Kim"]) == 1
    assert said(capsys)["reason"] == "stale_request"


def test_a_workspace_that_asks_nothing_is_clear_and_one_that_failed_is_failed(
        tmp_path: Path, capsys) -> None:
    assert main(["reviews", "--workspace", str(workspace(tmp_path, pose="passed"))]) == 0
    listing = said(capsys)
    assert listing["state"] == "clear" and listing["requests"] == []
    # A pose that was only classified, with nothing extracted, is nobody's to approve yet.
    assert main(["reviews", "--workspace",
                 str(workspace(tmp_path, OTHER, extraction=None))]) == 0
    assert said(capsys)["state"] == "clear"
    failed = workspace(tmp_path, "asset-" + "d" * 16, extraction="failed")
    assert main(["reviews", "--workspace", str(failed)]) == 1
    assert said(capsys)["state"] == "failed"
    assert main(["reviews", "--workspace", str(tmp_path / "nowhere")]) == 2
    assert said(capsys)["reason"] == "bad_input"


def test_one_thing_is_named_a_run_a_plan_or_a_workspace(tmp_path: Path, capsys) -> None:
    run = gate_run(tmp_path)
    plan = tmp_path / "assemblies" / ASSEMBLY
    for arguments in (["reviews"], ["reviews", str(run), "--plan", str(plan)],
                      ["reviews", "--plan", str(plan), "--workspace", str(tmp_path / ASSET)],
                      ["reviews", str(run), "--steps", str(tmp_path)],
                      ["reviews", "--steps", str(tmp_path), "--plan", str(plan)],
                      ["reviews", "--steps", str(tmp_path / "nowhere")]):
        assert main(arguments) == 2, arguments
        assert said(capsys)["reason"] == "bad_input"
    # A run's listing says that it is one.
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["scope"] == "run" and listing["scope_id"] == run.name


# --- a plan --------------------------------------------------------------------------------

def test_a_plan_by_itself_asks_for_what_its_gate_turns_on(tmp_path: Path, capsys) -> None:
    gate_run(tmp_path)                                   # the plan of it; the run is not asked
    folder = tmp_path / "assemblies" / ASSEMBLY
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["scope"] == "plan" and listing["scope_id"] == ASSEMBLY
    assert listing["state"] == "review_required" and listing["validation"] is None
    [request] = listing["requests"]
    assert request["subject"] == "pose" and request["scope_id"] == ASSET
    # The pictures of a run are with the run: none are offered here.
    assert request["pictures"] == []
    found = listing["plan"]
    assert Path(found["path"]) == (folder / "assembly-plan.json").resolve()
    assert found["sha256"] == hashlib.sha256(
        (folder / "assembly-plan.json").read_bytes()).hexdigest()
    assert found["status"] == "rejected" and found["part_count"] == 1
    assert found["accepted"] == 0 and found["assets"] == [ASSET]
    assert found["rejected"] == [{"part_id": "part-1", "reason_codes": ["pose_not_validated"]}]
    assert found["export"] is None and found["policy"] is None
    # The plan file itself is taken as well as its folder.
    assert main(["reviews", "--plan", str(folder / "assembly-plan.json")]) == 1
    assert said(capsys)["requests"][0]["request_id"] == request["request_id"]

    assert main(["decide", "--plan", str(folder), request["request_id"], "--decision",
                 "approve", "--reviewer", "Kim", "--comment", "arms checked"]) == 0
    done = said(capsys)
    assert done["run_state"] == "approved" and done["next"].startswith("Give the step again")
    assert (tmp_path / ASSET / "approvals.json").is_file()    # the asset's record, as ever
    assert main(["reviews", "--plan", str(folder)]) == 0
    listing = said(capsys)
    # Approved, and still the rejected plan: it is to be planned again.
    assert listing["state"] == "approved" and listing["plan"]["status"] == "rejected"
    assert "give `plan` again" in listing["next_steps"][0]


def test_the_checks_of_a_plan_s_validation_are_decided_with_the_pictures_beside_it(
        tmp_path: Path, capsys) -> None:
    validation_run(tmp_path)
    folder = tmp_path / "assemblies" / ASSEMBLY
    pictures = pictures_beside(tmp_path)
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "review_required"
    assert listing["validation"]["result"] == "needs_review"
    assert listing["plan"]["status"] == "assembled" and listing["plan"]["output"]
    requests = {request["check"]: request for request in listing["requests"]}
    assert sorted(requests) == ["pose_deformation", "seams"]
    assert requests["seams"]["findings"] == SEAMS
    assert {Path(picture["path"]).parent for picture in requests["pose_deformation"]["pictures"]
            } == {pictures}
    tear = requests["pose_deformation"]["request_id"]
    # A tear is not approved unseen: Core's rule, the same as for a run.
    assert main(["decide", "--plan", str(folder), tear, "--decision", "approve",
                 "--reviewer", "Kim", "--comment", "looked"]) == 2
    assert said(capsys)["reason"] == "bad_input"
    assert main(["decide", "--plan", str(folder), tear, "--decision", "approve", "--reviewer",
                 "Kim", "--comment", "looked", "--reviewed",
                 str(pictures / "pose_deformation.png")]) == 0
    assert said(capsys)["run_state"] == "review_required"      # the seams still wait
    assert main(["decide", "--plan", str(folder), requests["seams"]["request_id"],
                 "--decision", "reject", "--reviewer", "Lee", "--comment", "open at the waist"
                 ]) == 0
    assert said(capsys)["run_state"] == "rejected"
    assert main(["reviews", "--plan", str(folder)]) == 1
    assert said(capsys)["state"] == "rejected"
    document = json.loads((folder / "validation-approvals.json").read_text(encoding="utf-8"))
    assert [approval["check"] for approval in document["approvals"]] == ["pose_deformation"]


def test_every_check_a_person_can_approve_is_asked_of_a_plan_by_itself(
        tmp_path: Path, capsys) -> None:
    """The checks validation gained since (`bone_influences`, `engine_import`,
    `garment_slots`) are listed and decided for a plan by itself as for a run: the same requests."""
    run = validation_run(tmp_path, bone_influences="needs_review", engine_import="needs_review",
                         intersections="needs_review", garment_slots="needs_review",
                         findings={"seams": SEAMS, "pose_deformation": ["A thigh tears part-a."],
                                   "garment_slots": ["2 garments are in the slot top."],
                                   "bone_influences": ["part-a has 9 influences on a vertex."],
                                   "engine_import": ["part-a is mirrored in the scene."],
                                   "intersections": ["part-a cuts into part-b."]})
    folder = tmp_path / "assemblies" / ASSEMBLY
    assert main(["reviews", "--plan", str(folder)]) == 1
    alone = said(capsys)
    assert sorted(request["check"] for request in alone["requests"]) == sorted(APPROVABLE_CHECKS)
    assert len(APPROVABLE_CHECKS) == 6 and all(request["approvable"]
                                               for request in alone["requests"])
    assert alone["validation"]["checks"]["engine_import"] == "needs_review"
    # The same requests, by the same IDs, as the run that stopped there lists.
    assert main(["reviews", str(run)]) == 1
    assert {request["request_id"] for request in said(capsys)["requests"]} == {
        request["request_id"] for request in alone["requests"]}
    engine = next(request for request in alone["requests"]
                  if request["check"] == "engine_import")
    assert main(["decide", "--plan", str(folder), engine["request_id"], "--decision",
                 "approve", "--reviewer", "Kim", "--comment", "the material is two-sided"]) == 0
    recorded = said(capsys)
    assert recorded["record"]["check"] == "engine_import"
    assert recorded["run_state"] == "review_required"


def body_plan(root: Path) -> tuple[Path, Path]:
    """A plan under an output root that a run bound a body reconstruction to: the
    plan's folder and the candidate mesh."""
    workspace = root / ASSET
    workspace.mkdir(parents=True)
    artifacts = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        (workspace / name).write_text(name, encoding="utf-8")
        artifacts[key] = workspace / name
    write(workspace / "body-report.json", {
        "schema_version": "1.1",
        "source": {"asset_id": ASSET,
                   "sha256": hashlib.sha256(artifacts["source_mesh"].read_bytes()).hexdigest()},
        "regions": [{"region_id": "left_hand", "expected_area": 1.0, "geometry_validation": {
            "status": "needs_review", "review_reasons": ["boundary_gap"]}}]})
    artifacts["report"] = workspace / "body-report.json"
    folder = root / "assemblies" / (ASSEMBLY + "-body-0123456789abcdef")
    write(folder / "assembly-plan.json", {
        "assembly_id": ASSEMBLY, "status": "planned", "validation": {},
        "parts": [{"part_id": "part-1", "source_asset_id": ASSET, "accepted": True,
                   "reason_codes": [], "approvals": []}],
        "body_reconstruction": {
            "workspace": str(workspace), "report": str(artifacts["report"]), "asset_id": ASSET,
            "artifacts": {key: str(value) for key, value in artifacts.items()},
            "hashes": current_artifact_hashes(artifacts)}})
    return folder, artifacts["candidate_mesh"]


def test_the_body_regions_a_plan_is_bound_to_are_asked_of_it_by_itself(
        tmp_path: Path, capsys) -> None:
    """A plan that carries a body reconstruction asks for its regions wherever it
    is read: listed by itself it is not `clear` while a region waits."""
    folder, candidate = body_plan(tmp_path)
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "review_required" and listing["scope"] == "plan"
    [request] = listing["requests"]
    assert (request["subject"], request["region_id"]) == ("body_reconstruction", "left_hand")
    assert request["approvable"]
    assert [Path(file).resolve() for file in request["review_files"]] == [candidate.resolve()]
    assert main(["reviews", "--steps", str(tmp_path)]) == 0
    [item] = [item for item in said(capsys)["items"] if item["kind"] == "plan"]
    assert (item["id"], item["state"], item["waiting"]) == (folder.name, "review_required", 1)
    assert main(["decide", "--plan", str(folder), request["request_id"], "--decision",
                 "approve", "--reviewer", "Kim", "--comment", "looked at the hand"]) == 0
    assert said(capsys)["run_state"] == "approved"
    assert (tmp_path / ASSET / "body-region-approvals.json").is_file()
    # Evidence that changed since the plan was bound: nothing is listed and nothing
    # decided, as for the run that made the plan.
    candidate.write_text("changed since", encoding="utf-8")
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "stale" and listing["requests"] == []
    assert "evidence is stale" in listing["stale"] and listing["validation"] is None
    assert main(["decide", "--plan", str(folder), request["request_id"], "--decision",
                 "reject", "--reviewer", "Kim", "--comment", "no"]) == 1
    assert said(capsys)["reason"] == "stale_request"
    assert main(["reviews", "--steps", str(tmp_path)]) == 0
    [item] = [item for item in said(capsys)["items"] if item["kind"] == "plan"]
    assert item["state"] == "stale"


def test_pictures_are_drawn_while_a_check_is_open_and_not_once_all_are_approved(
        tmp_path: Path, capsys, monkeypatch) -> None:
    """`validate --review-pictures` draws as `run` does: while a check waits. A
    stand-in for the validation and for the drawing; Blender is not started."""
    from modularcharacter import run_cli

    validation_run(tmp_path, pose_deformation="passed",
                   findings={"seams": SEAMS, "pose_deformation": []})
    folder = (tmp_path / "assemblies" / ASSEMBLY).resolve()
    plan = json.loads((folder / "assembly-plan.json").read_text(encoding="utf-8"))
    drawn: list[Path] = []

    def draw(state: dict, result: dict, config) -> list[Path]:
        drawn.append(state["run_dir"].resolve())
        return [state["run_dir"] / "review" / "validation" / "seams.png"]

    monkeypatch.setattr(cli, "validate", lambda path, config: plan)
    monkeypatch.setattr(run_cli, "validation_pictures", draw)
    common = [str(folder / "assembly-plan.json"), "--output-root", str(tmp_path), "--json"]
    assert main(["validate", *common]) == 1                       # not asked for: not drawn
    assert said(capsys)["pictures"] == [] and drawn == []
    assert main(["validate", *common, "--review-pictures"]) == 1
    result = said(capsys)
    assert (result["status"], result["result"]) == ("stopped", "needs_review")
    assert result["pictures"] == ["seams.png"] and drawn == [folder]   # beside the plan
    assert main(["reviews", "--plan", str(folder)]) == 1
    [request] = said(capsys)["requests"]
    assert main(["decide", "--plan", str(folder), request["request_id"], "--decision",
                 "approve", "--reviewer", "Kim", "--comment", "looked"]) == 0
    capsys.readouterr()
    assert main(["validate", *common, "--review-pictures"]) == 1
    assert said(capsys)["pictures"] == [] and drawn == [folder]   # approved: left as they are


def test_what_no_approval_can_answer_makes_a_plan_failed(tmp_path: Path, capsys) -> None:
    folder = tmp_path / "assemblies" / ASSEMBLY
    plan = {"assembly_id": ASSEMBLY, "status": "rejected", "validation": {}, "parts": [
        {"part_id": "part-1", "source_asset_id": ASSET, "accepted": False,
         "reason_codes": ["category_unknown"], "approvals": []}]}
    write(folder / "assembly-plan.json", plan)
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "failed" and listing["requests"] == []
    # A plan that is planned and whose parts are all accepted asks nothing.
    write(folder / "assembly-plan.json", {**plan, "status": "planned", "parts": [
        {**plan["parts"][0], "accepted": True, "reason_codes": []}],
        "policy": {"require_pose_profile": True, "experimental_override": False}})
    assert main(["reviews", "--plan", str(folder)]) == 0
    listing = said(capsys)
    assert listing["state"] == "clear" and listing["plan"]["accepted"] == 1
    assert listing["plan"]["policy"] == {"require_pose_profile": True,
                                         "experimental_override": False}
    # A validation that failed, and an assembly that failed.
    (folder / "assembly.blend").write_bytes(b"assembled")
    write(folder / "assembly-plan.json", {**plan, "status": "assembled", "parts": [],
                                          "output": {"path": "assembly.blend",
                                                     "sha256": hashlib.sha256(
                                                         b"assembled").hexdigest()},
                                          "validation": {"structure": "failed",
                                                         "findings": {"structure": ["None."]},
                                                         "result": "failed"}})
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "failed" and not listing["requests"][0]["approvable"]
    write(folder / "assembly-plan.json", {**plan, "status": "failed", "parts": [],
                                          "error": "Blender failed."})
    assert main(["reviews", "--plan", str(folder)]) == 1
    listing = said(capsys)
    assert listing["state"] == "failed" and listing["plan"]["error"] == "Blender failed."
    for broken in ({"parts": []}, {"assembly_id": ASSEMBLY}, []):
        write(folder / "assembly-plan.json", broken)
        assert main(["reviews", "--plan", str(folder)]) == 2
        assert said(capsys)["reason"] == "bad_input"
    assert main(["reviews", "--plan", str(tmp_path / "nowhere")]) == 2
    assert said(capsys)["reason"] == "bad_input"


# --- everything under an output root -------------------------------------------------------

def test_the_steps_of_an_output_root_are_listed_with_where_each_stands(
        tmp_path: Path, capsys) -> None:
    validation_run(tmp_path)
    workspace(tmp_path)
    workspace(tmp_path, OTHER, pose="passed")
    broken = tmp_path / "assemblies" / ("assembly-" + "e" * 16) / "assembly-plan.json"
    broken.parent.mkdir()
    broken.write_text("{not json", encoding="utf-8")
    assert main(["reviews", "--steps", str(tmp_path)]) == 0
    listing = said(capsys)
    assert listing["reviews_version"] == REVIEWS_VERSION and listing["scope"] == "steps"
    assert Path(listing["root"]) == tmp_path.resolve()
    items = {item["id"]: item for item in listing["items"]}
    assert set(items) == {ASSET, OTHER, ASSEMBLY, broken.parent.name}     # not `runs`
    assert items[ASSET] | {"modified": None} == {
        "kind": "workspace", "id": ASSET, "state": "review_required", "status": "completed",
        "requests": 1, "waiting": 1, "problem": None, "modified": None}
    assert items[OTHER]["state"] == "clear" and items[OTHER]["requests"] == 0
    assert items[ASSEMBLY]["kind"] == "plan" and items[ASSEMBLY]["status"] == "assembled"
    assert items[ASSEMBLY]["state"] == "review_required" and items[ASSEMBLY]["waiting"] == 2
    assert items[broken.parent.name]["state"] == "unreadable"
    assert items[broken.parent.name]["problem"]
    modified = [item["modified"] for item in listing["items"]]
    assert modified == sorted(modified, reverse=True)
    # Nothing was written by listing.
    assert not list(tmp_path.rglob("approvals.json"))
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["reviews", "--steps", str(empty)]) == 0
    assert said(capsys)["items"] == []


# --- what a single step prints with --json -------------------------------------------------

def printed(capsys) -> tuple[dict, str]:
    captured = capsys.readouterr()
    return json.loads(captured.out), captured.err


def test_a_step_that_cannot_be_carried_out_says_so_as_one_object(tmp_path: Path, capsys
                                                                 ) -> None:
    nowhere = str(tmp_path / "nowhere")
    for arguments, command in (
            (["plan", nowhere, "--target", nowhere, "--json"], "plan"),
            (["assemble", nowhere, "--json"], "assemble"),
            (["validate", nowhere, "--json"], "validate"),
            (["export", nowhere, "--json"], "export"),
            (["extract", nowhere + ".fbx", "--json"], "extract"),
            (["inspect", nowhere + ".fbx", "--json"], "inspect"),
            (["pose", nowhere + ".fbx", "--json"], "pose")):
        assert main([*arguments, "--output-root", str(tmp_path / "out")]) == 2, arguments
        result, sentences = printed(capsys)
        assert set(result) == {"step_version", "command", "status", "reason", "message",
                               *cli.STEP_FACTS}, command
        assert result["step_version"] == cli.STEP_VERSION == "1.0"
        assert result["command"] == command and result["status"] == "error"
        assert result["reason"] in ("bad_input", "blender_not_found"), result
        assert result["message"] and result["message"] in sentences
        assert all(result[name] is None for name in cli.STEP_FACTS), result
    # Without `--json` nothing changes: sentences, and no object.
    assert main(["assemble", nowhere]) == 2
    assert capsys.readouterr().out == ""


def test_how_a_step_ended_is_one_of_four_words() -> None:
    assert cli.step_result("plan", 0, {"result": "planned"})["status"] == "completed"
    stopped = cli.step_result("plan", 1, {"result": "rejected", "plan": "p"})
    assert stopped["status"] == "stopped" and stopped["reason"] is None
    assert stopped["result"] == "rejected" and stopped["plan"] == "p"
    failed = cli.step_result("assemble", 1, {"failure": ("blender_failed", "It crashed.")})
    assert (failed["status"], failed["reason"], failed["message"]) == (
        "failed", "blender_failed", "It crashed.")
    assert cli.step_result("export", 2, {"failure": ("bad_input", "No.")})["status"] == "error"
    assert "failure" not in failed


def test_the_options_that_strengthen_a_gate_hold_against_a_configuration(
        tmp_path: Path, capsys) -> None:
    """`export --require-validated` refuses a plan whose checks wait, whatever a
    configuration file says; and neither it nor `plan --require-pose-profile`
    goes together with the option that relaxes the same rule."""
    validation_run(tmp_path)
    plan = tmp_path / "assemblies" / ASSEMBLY / "assembly-plan.json"
    relaxed = tmp_path / "relaxed.yaml"
    relaxed.write_text("export:\n  require_validated: false\n"
                       "compatibility:\n  require_pose_profile: false\n", encoding="utf-8")
    common = ["--config", str(relaxed), "--output-root", str(tmp_path), "--json"]
    assert main(["export", str(plan), "--require-validated", *common]) == 2
    result, _ = printed(capsys)
    assert result["status"] == "error" and result["reason"] == "bad_input"
    assert "is not validated" in result["message"] and "seams" in result["message"]
    assert not (plan.parent / "export").exists()
    assert main(["export", str(plan), "--require-validated", "--allow-unvalidated",
                 *common]) == 2
    assert "contradict" in printed(capsys)[0]["message"]
    assert main(["plan", str(tmp_path / ASSET), "--target", str(tmp_path / ASSET),
                 "--require-pose-profile", "--allow-unknown-pose", *common]) == 2
    assert "contradict" in printed(capsys)[0]["message"]


def test_keeping_what_stands_is_asked_for_and_never_the_default() -> None:
    parser = cli.build_parser()
    for command, option in (("extract", "--keep-unchanged"), ("plan", "--keep-assembled"),
                            ("assemble", "--keep-assembled"), ("validate", "--review-pictures"),
                            ("plan", "--require-pose-profile"),
                            ("export", "--require-validated")):
        sub = next(action for action in parser._actions
                   if getattr(action, "choices", None) and command in action.choices
                   ).choices[command]
        action = sub._option_string_actions[option]
        assert action.default is False and action.const is True, (command, option)
        assert "--json" in sub._option_string_actions, command


@pytest.mark.parametrize("command", ["plan", "assemble"])
def test_a_plan_that_was_not_assembled_is_not_kept(tmp_path: Path, command: str) -> None:
    from modularcharacter.config import load_config

    config = load_config(None)
    folder = tmp_path / "assemblies" / ASSEMBLY
    (folder).mkdir(parents=True)
    (folder / "assembly.blend").write_bytes(b"assembled")
    made = {"path": "assembly.blend", "sha256": hashlib.sha256(b"assembled").hexdigest(),
            "format": config.assembly.export_format}
    plan = folder / "assembly-plan.json"
    assert cli.assembled_already(plan, config) is None            # no plan
    write(plan, {"assembly_id": ASSEMBLY, "status": "planned", "parts": [], "output": made})
    assert cli.assembled_already(plan, config) is None            # not assembled
    write(plan, {"assembly_id": ASSEMBLY, "status": "assembled", "parts": [], "output": made})
    kept, file = cli.assembled_already(plan, config)
    assert kept["status"] == "assembled" and file == (folder / "assembly.blend").resolve()
    (folder / "assembly.blend").write_bytes(b"changed")
    assert cli.assembled_already(plan, config) is None            # not the file it describes
    plan.write_text("{not json", encoding="utf-8")
    assert cli.assembled_already(plan, config) is None
