"""Review requests: what waits for a person in a run, and what they decided."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import STEP_VERSION, main
from modularcharacter.core import jsonfile
from modularcharacter.core.approval.records import make_approval, with_approval, without_approval
from modularcharacter.core.approval.validation import (
    make_validation_approval, standing_validation_approvals, with_validation_approval,
)
from modularcharacter.core.review.requests import (
    DecisionError, gate_reviews, history, make_decision, make_request, request_id, run_state,
    validation_reviews, with_decision,
)

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
ASSET = "asset-" + "a" * 16
ASSEMBLY = "assembly-" + "b" * 16
POSE_FILES = {"pose-profile.json": "1" * 64}
WARNINGS = ["Converted assets need review before assembly."]
FILES = {"assembly.blend": "a" * 64, "seam-baseline.json": "b" * 64}
SEAMS = ["part-a has 8 open boundary edges."]


def errors(schema: str, record: dict) -> list[str]:
    return [error.message for error in Draft202012Validator(
        json.loads((SCHEMAS / schema).read_text(encoding="utf-8"))).iter_errors(record)]


def pose_request(**changes) -> dict:
    return make_request(**{"subject": "pose", "scope_id": ASSET, "result": "needs_review",
                           "findings": WARNINGS, "files": POSE_FILES, **changes})


def pose_approval(when: str = "2026-12-24T02:00:00+00:00", **changes) -> dict:
    return make_approval("pose", **{
        "reviewer": "Kim", "note": "arms checked", "accepted": WARNINGS, "files": POSE_FILES,
        "approved_at": when, "tool_version": "0.1.0", **changes})


def rejection(request: dict, when: str = "2026-12-24T01:00:00+00:00", **changes) -> dict:
    return make_decision(request, **{
        "decision": "rejected", "reviewer": "Lee", "comment": "the left sleeve is torn",
        "decided_at": when, "tool_version": "0.1.0", **changes})


# --- the request ---------------------------------------------------------------------------

def test_the_id_of_a_request_is_what_it_is_about() -> None:
    first = request_id("pose", ASSET, None, POSE_FILES, WARNINGS)
    assert first == request_id("pose", ASSET, None, dict(POSE_FILES), list(WARNINGS))
    assert first.startswith("review-") and len(first) == 23
    others = {
        request_id("segmentation", ASSET, None, POSE_FILES, WARNINGS),
        request_id("pose", "asset-" + "c" * 16, None, POSE_FILES, WARNINGS),
        request_id("pose", ASSET, None, {"pose-profile.json": "2" * 64}, WARNINGS),
        request_id("pose", ASSET, None, POSE_FILES, [*WARNINGS, "Another."]),
        request_id("validation", ASSET, "seams", POSE_FILES, WARNINGS),
        request_id("validation", ASSET, "intersections", POSE_FILES, WARNINGS)}
    assert len(others) == 6 and first not in others


def test_a_request_says_what_to_look_at_and_whether_it_can_be_approved() -> None:
    found = pose_request(pictures=[{"name": "pose.png", "path": "C:/runs/review/pose.png",
                                    "sha256": "3" * 64, "of": None}],
                         review_files=["C:/out/review/pose_conversion.blend"])
    assert found["state"] == "review_required" and found["approvable"] is True
    assert found["stage"] == "plan" and found["scope"] == "asset" and found["check"] is None
    assert found["findings"] == WARNINGS and found["files"] == POSE_FILES
    assert found["pictures"][0]["name"] == "pose.png" and not found["pictures_required"]
    assert found["request_id"] == request_id("pose", ASSET, None, POSE_FILES, WARNINGS)
    tear = make_request("validation", ASSEMBLY, check="pose_deformation", result="needs_review",
                        findings=["A thigh tears part-a."], files=FILES)
    assert tear["pictures_required"] and tear["stage"] == "validate"
    assert tear["scope"] == "assembly"
    failed = make_request("validation", ASSEMBLY, check="structure", result="failed",
                          findings=["No armature."], files=FILES,
                          refusal="structure is not a check a person can approve.")
    assert failed["state"] == "failed" and failed["approvable"] is False
    with pytest.raises(DecisionError):
        make_request("validation", ASSEMBLY, result="needs_review", findings=[], files=FILES)
    with pytest.raises(DecisionError):
        pose_request(check="seams")


def test_the_reviews_of_a_plan_are_those_the_gate_turns_on() -> None:
    plan = {"parts": [
        {"part_id": "p1", "source_asset_id": ASSET, "reason_codes": ["pose_not_validated"],
         "approvals": []},
        {"part_id": "p2", "source_asset_id": ASSET,
         "reason_codes": ["pose_not_validated", "segmentation_needs_review"], "approvals": []},
        {"part_id": "p3", "source_asset_id": "asset-" + "c" * 16, "reason_codes": [],
         "approvals": [{"subject": "pose", "approval_id": "approval-1"}]},
        {"part_id": "p4", "source_asset_id": "asset-" + "d" * 16,
         "reason_codes": ["category_unknown"], "approvals": []}]}
    assert gate_reviews(plan) == [("pose", ASSET), ("segmentation", ASSET),
                                  ("pose", "asset-" + "c" * 16)]
    assert gate_reviews({}) == []


def test_only_a_check_that_needs_review_and_is_one_of_three_can_be_approved() -> None:
    validation = {"structure": "failed", "materials": "passed", "seams": "needs_review",
                  "intersections": "needs_review", "categories": "needs_review",
                  "pose_deformation": "not_run", "findings": {"seams": SEAMS},
                  "result": "failed"}
    found = {check: (result, refusal) for check, result, refusal in
             validation_reviews(validation)}
    assert sorted(found) == ["categories", "intersections", "pose_deformation", "seams",
                             "structure"]
    assert found["seams"] == ("needs_review", None)
    assert "not a check a person can approve" in found["categories"][1]
    assert "not a check a person can approve" in found["structure"][1]
    assert "only a check that needs review" in found["pose_deformation"][1]
    assert "says nothing" in found["intersections"][1]


# --- decisions -----------------------------------------------------------------------------

def test_a_rejection_names_who_when_what_and_why() -> None:
    request = pose_request()
    made = rejection(request)
    assert made["decision"] == "rejected" and made["request_id"] == request["request_id"]
    assert made["reviewer"] == "Lee" and made["comment"] == "the left sleeve is torn"
    assert made["files"] == POSE_FILES and made["findings"] == WARNINGS
    assert made["kind"] == "human" and made["withdrew"] is None
    assert made["decision_id"].startswith("decision-")
    document = with_decision(None, "asset", ASSET, made)
    assert errors("review-decisions.schema.json", document) == []
    assert document["schema_version"] == "1.1"
    asked = rejection(request, decision="changes_requested", kind="delegated")
    assert asked["decision_id"] != made["decision_id"]
    document = with_decision(document, "asset", ASSET, asked)
    assert [entry["decision"] for entry in document["decisions"]] == [
        "rejected", "changes_requested"]
    assert errors("review-decisions.schema.json", document) == []


def test_a_decision_that_says_too_little_or_is_an_approval_is_not_made() -> None:
    request = pose_request()
    for changes, said in (
        ({"decision": "approved"}, "recorded by `approve`"),
        ({"decision": "approve"}, "Unknown decision"),
        ({"reviewer": "  "}, "names the person"),
        ({"comment": None}, "says why"), ({"comment": " "}, "says why"),
        ({"kind": "robot"}, "Unknown kind"),
    ):
        with pytest.raises(DecisionError, match=said):
            rejection(request, **changes)
    with pytest.raises(DecisionError, match="nothing to decide"):
        rejection(pose_request(refusal="The pose profile failed."))
    with pytest.raises(DecisionError, match="the files"):
        rejection(pose_request(files={}))
    seams = make_request("validation", ASSEMBLY, check="seams", result="needs_review",
                         findings=SEAMS, files=FILES)
    with pytest.raises(DecisionError, match="drawn of files other than"):
        rejection(seams, reviewed=[{"name": "seams.png", "sha256": "c" * 64, "of": "d" * 64}])
    with pytest.raises(DecisionError, match="not asset"):
        with_decision(with_decision(None, "assembly", ASSEMBLY, rejection(seams)),
                      "asset", ASSET, rejection(request))


def test_a_decision_document_never_holds_an_approval() -> None:
    document = with_decision(None, "asset", ASSET, rejection(pose_request()))
    for change in ({"decision": "approved"}, {"decision": "approve"}, {"comment": ""},
                   {"request_id": "approval-" + "0" * 16}):
        changed = {**document, "decisions": [{**document["decisions"][0], **change}]}
        assert errors("review-decisions.schema.json", changed) != []
    assert errors("review-decisions.schema.json", {**document, "approvals": []}) != []


def test_the_state_of_a_request_follows_what_was_decided_last() -> None:
    request = pose_request()
    decisions = with_decision(None, "asset", ASSET, rejection(request))
    assert pose_request(decisions=decisions)["state"] == "rejected"
    decisions = with_decision(decisions, "asset", ASSET, rejection(
        request, "2026-12-24T01:30:00+00:00", decision="changes_requested"))
    assert pose_request(decisions=decisions)["state"] == "changes_requested"
    # The same files approved afterwards: approved, and the "no" stays readable.
    approval = pose_approval()
    approvals = with_approval(None, ASSET, approval)
    found = pose_request(decisions=decisions, approvals=approvals, standing=approval)
    assert found["state"] == "approved" and found["approval"]["reviewer"] == "Kim"
    assert [(event["decision"], event["reviewer"], event["standing"])
            for event in found["history"]] == [
        ("rejected", "Lee", None), ("changes_requested", "Lee", None), ("approved", "Kim", True)]
    # Withdrawn by hand: it waits again, and is not "rejected" because of what came before.
    withdrawn = without_approval(approvals, "pose")
    found = pose_request(decisions=decisions, approvals=withdrawn)
    assert found["state"] == "review_required" and found["history"][-1]["standing"] is False
    # Rejected after the approval.
    decisions = with_decision(decisions, "asset", ASSET, rejection(
        request, "2026-12-24T03:00:00+00:00", withdrew=approval["approval_id"]))
    assert pose_request(decisions=decisions, approvals=withdrawn)["state"] == "rejected"


def test_a_decision_about_other_files_is_about_another_request() -> None:
    decisions = with_decision(None, "asset", ASSET, rejection(pose_request()))
    approval = pose_approval()
    changed = pose_request(files={"pose-profile.json": "2" * 64}, decisions=decisions,
                           approvals=with_approval(None, ASSET, approval), standing=approval)
    assert changed["state"] == "review_required" and changed["history"] == []
    assert changed["approval"] is None
    # Decisions and approvals of another asset are none of this request's.
    other = "asset-" + "c" * 16
    assert history(pose_request()["request_id"], other, None, decisions) == []


def test_a_rejection_is_never_an_approval_that_stands() -> None:
    seams = make_request("validation", ASSEMBLY, check="seams", result="needs_review",
                         findings=SEAMS, files=FILES)
    decisions = with_decision(None, "assembly", ASSEMBLY, rejection(seams))
    validation = {"seams": "needs_review", "findings": {"seams": SEAMS},
                  "result": "needs_review"}
    assert standing_validation_approvals(decisions, ASSEMBLY, FILES, validation) == {}
    assert standing_validation_approvals(
        {**decisions, "assembly_id": ASSEMBLY}, ASSEMBLY, FILES, validation) == {}
    approval = make_validation_approval("seams", "Kim", None, SEAMS, FILES,
                                        "2026-12-24T02:00:00+00:00", "0.1.0")
    found = make_request(
        "validation", ASSEMBLY, check="seams", result="needs_review", findings=SEAMS,
        files=FILES, decisions=decisions, standing=approval,
        approvals=with_validation_approval(None, ASSEMBLY, approval))
    assert found["state"] == "approved"
    assert [event["decision"] for event in found["history"]] == ["rejected", "approved"]


def test_one_word_for_where_a_run_stands() -> None:
    def states(*names: str) -> list[dict]:
        return [{"state": name} for name in names]

    assert run_state("completed", states("approved")) == "completed"
    assert run_state("failed", states("review_required")) == "failed"
    assert run_state("needs_review", states("approved", "review_required")) == "review_required"
    assert run_state("needs_review", states("approved", "approved")) == "approved"
    assert run_state("needs_review", states("review_required", "changes_requested")) == (
        "changes_requested")
    assert run_state("needs_review", states("changes_requested", "rejected")) == "rejected"
    assert run_state("needs_review", states("approved", "failed", "rejected")) == "failed"
    # A stop for review that is no request: shells to name, a material to look at.
    assert run_state("needs_review", []) == "review_required"
    # A run that was asked to stop is cancelled, whatever its requests say.
    assert run_state("cancelled", []) == "cancelled"
    assert run_state("cancelled", states("approved", "rejected")) == "cancelled"


# --- two writers ---------------------------------------------------------------------------

def test_a_record_is_replaced_only_while_it_is_what_was_read(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    data, token = jsonfile.read_json_guarded(path)
    assert data is None and token is None
    jsonfile.replace_json(path, {"approvals": ["first"]}, token)
    data, token = jsonfile.read_json_guarded(path)
    assert data == {"approvals": ["first"]}
    jsonfile.replace_json(path, {"approvals": ["first", "second"]}, token)
    # Somebody who read before that write is refused, and so is one who saw no file.
    for stale in (token, None):
        with pytest.raises(jsonfile.ChangedSinceRead, match="changed by somebody else"):
            jsonfile.replace_json(path, {"approvals": ["mine"]}, stale)
    assert jsonfile.read_json_guarded(path)[0] == {"approvals": ["first", "second"]}
    assert [entry.name for entry in tmp_path.iterdir()] == ["approvals.json"]


def test_a_writer_does_not_go_past_another_writers_lock(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    jsonfile.write_json(path, {"approvals": []})
    token = jsonfile.read_json_guarded(path)[1]
    lock = tmp_path / ".approvals.json.lock"
    with jsonfile.hold_lock(path):
        with pytest.raises(jsonfile.ChangedSinceRead, match="Another writer holds"):
            jsonfile.replace_json(path, {"approvals": ["mine"]}, token)
        assert lock.is_file() and jsonfile.read_json_guarded(path)[0] == {"approvals": []}
    assert not lock.exists()
    jsonfile.replace_json(path, {"approvals": ["mine"]}, token)
    assert not lock.exists()


# --- the commands --------------------------------------------------------------------------

def write(path: Path, data: dict) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gate_run(root: Path) -> Path:
    """A run that stopped at the gate for the pose of one asset, as `run` leaves it."""
    write(root / ASSET / "manifest.json", {"asset_id": ASSET})
    write(root / ASSET / "pose-profile.json", {
        "pose_profile_id": "pose-1", "status": "needs_review", "result_pose": "a_pose",
        "target_pose": "a_pose", "source_pose": "t_pose",
        "normalization_method": "bone_transform", "warnings": WARNINGS,
        "parameters": {"review_file": "review/pose_conversion.blend"}})
    (root / ASSET / "review").mkdir()
    (root / ASSET / "review" / "pose_conversion.blend").write_bytes(b"blend")
    plan_hash = write(root / "assemblies" / ASSEMBLY / "assembly-plan.json", {
        "assembly_id": ASSEMBLY, "status": "rejected", "validation": {},
        "parts": [{"part_id": "part-1", "source_asset_id": ASSET, "accepted": False,
                   "reason_codes": ["pose_not_validated"], "approvals": []}]})
    run = root / "runs" / "run-0123456789abcdef"
    pictures = run / "review"
    pictures.mkdir(parents=True)
    for name in ("pose_source.png", "pose_converted.png", "pose_source_front.png",
                 "segmentation_body.png"):
        (pictures / name).write_bytes(name.encode())
    write(pictures / "pictures.json", {"pose_converted": "6" * 64})
    write(run / "run-report.json", {
        "run_id": run.name, "status": "needs_review", "stopped_at": "plan",
        "workspaces": [ASSET], "plan": f"assemblies/{ASSEMBLY}/assembly-plan.json",
        "next_steps": ["Review the pose."],
        "stages": [{"stage": "plan", "status": "needs_review", "outputs": [
            {"path": f"assemblies/{ASSEMBLY}/assembly-plan.json", "sha256": plan_hash}]}]})
    return run


def validation_run(root: Path, **checks) -> Path:
    """A run that stopped at validation, as `run` leaves it."""
    folder = root / "assemblies" / ASSEMBLY
    folder.mkdir(parents=True)
    (folder / "assembly.blend").write_bytes(b"assembled")
    assembled = hashlib.sha256(b"assembled").hexdigest()
    (folder / "review").mkdir()
    (folder / "review" / "seams.blend").write_bytes(b"seams")
    validation = {"structure": "passed", "seams": "needs_review",
                  "pose_deformation": "needs_review", "intersections": "passed",
                  "categories": "passed",
                  "findings": {"seams": SEAMS, "pose_deformation": ["A thigh tears part-a."]},
                  "review_files": [{"check": "seams", "file": "review/seams.blend"}],
                  "result": "needs_review", **checks}
    plan_hash = write(folder / "assembly-plan.json", {
        "assembly_id": ASSEMBLY, "status": "assembled", "parts": [],
        "output": {"path": "assembly.blend", "sha256": assembled},
        "validation": validation})
    run = root / "runs" / "run-fedcba9876543210"
    pictures = run / "review" / "validation"
    pictures.mkdir(parents=True)
    for name in ("assembled.png", "seams.png", "seams_detail.png", "pose_deformation.png"):
        (pictures / name).write_bytes(name.encode())
    write(pictures / "pictures.json", {
        name: assembled for name in ("assembled", "seams", "seams_detail", "pose_deformation")})
    write(run / "run-report.json", {
        "run_id": run.name, "status": "needs_review", "stopped_at": "validate",
        "workspaces": [ASSET], "plan": f"assemblies/{ASSEMBLY}/assembly-plan.json",
        "next_steps": [],
        "stages": [{"stage": "assemble", "status": "passed", "outputs": [
            {"path": f"assemblies/{ASSEMBLY}/assembly-plan.json", "sha256": "0" * 64}]},
                   {"stage": "validate", "status": "needs_review", "outputs": [
            {"path": f"assemblies/{ASSEMBLY}/assembly-plan.json", "sha256": plan_hash}]}]})
    return run


def said(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def test_reviews_lists_the_pose_that_waits_at_the_gate(tmp_path: Path, capsys) -> None:
    run = gate_run(tmp_path)
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "review_required" and listing["stopped_at"] == "plan"
    assert listing["reviews_version"] == "1.5" and listing["stale"] is None
    # Reviews 1.2: the stages of the report as a screen shows them, without the files.
    assert listing["stages"] == [{"stage": "plan", "status": "needs_review",
                                  "started_at": None, "seconds": None, "findings": []}]
    assert listing["stop_request"] is None and listing["finished_at"] is None
    assert listing["validation"] is None                  # the plan was not validated
    # Nothing says a run is going, and this report does not say how it was given.
    assert listing["running"] is None and listing["resume_command"] is None
    assert listing["next_steps"] == ["Review the pose."]
    [request] = listing["requests"]
    assert request["subject"] == "pose" and request["scope_id"] == ASSET
    assert request["state"] == "review_required" and request["approvable"]
    assert request["held_back"] is None and request["next_steps"] == []
    assert request["findings"] == WARNINGS and list(request["files"]) == ["pose-profile.json"]
    assert [picture["name"] for picture in request["pictures"]] == [
        "pose_converted.png", "pose_source.png"]
    assert request["pictures"][0]["of"] == "6" * 64
    assert Path(request["pictures"][0]["path"]) == run / "review" / "pose_converted.png"
    assert [Path(path).name for path in request["review_files"]] == ["pose_conversion.blend"]
    # The report itself is taken as well as its folder; anything else is bad input.
    assert main(["reviews", str(run / "run-report.json")]) == 1
    assert said(capsys)["requests"][0]["request_id"] == request["request_id"]
    assert main(["reviews", str(tmp_path / "nowhere")]) == 2
    assert said(capsys)["reason"] == "bad_input"


def test_an_approval_by_request_is_the_record_approve_writes(tmp_path: Path, capsys) -> None:
    run = gate_run(tmp_path)
    main(["reviews", str(run)])
    identity = said(capsys)["requests"][0]["request_id"]
    assert main(["decide", str(run), identity, "--decision", "approve"]) == 2    # nobody
    assert said(capsys)["reason"] == "bad_input"
    assert main(["decide", str(run), identity, "--decision", "approve", "--reviewer", "Kim",
                 "--comment", "arms checked", "--reviewed",
                 str(run / "review" / "pose_converted.png")]) == 0
    done = said(capsys)
    assert done["status"] == "recorded" and done["decision"] == "approved"
    assert done["run_state"] == "approved"
    assert done["next"] == "Run again with the same inputs."
    document = json.loads((tmp_path / ASSET / "approvals.json").read_text(encoding="utf-8"))
    assert errors("approvals.schema.json", document) == []
    [approval] = document["approvals"]
    assert approval == done["record"] and approval["note"] == "arms checked"
    assert approval["reviewed"][0]["name"] == "pose_converted.png"
    assert not (tmp_path / ASSET / "review-decisions.json").exists()
    # The same request is now approved; the run itself has not gone on.
    assert main(["reviews", str(run)]) == 0
    listing = said(capsys)
    assert listing["state"] == "approved" and listing["run_status"] == "needs_review"
    assert listing["requests"][0]["request_id"] == identity
    assert listing["requests"][0]["approval"]["approval_id"] == approval["approval_id"]


def test_a_decision_for_files_that_changed_is_refused(tmp_path: Path, capsys) -> None:
    run = gate_run(tmp_path)
    main(["reviews", str(run)])
    identity = said(capsys)["requests"][0]["request_id"]
    profile = tmp_path / ASSET / "pose-profile.json"
    profile.write_text(profile.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    for decision in ("approve", "reject", "request-changes"):
        assert main(["decide", str(run), identity, "--decision", decision, "--reviewer",
                     "Kim", "--comment", "looked"]) == 1
        refused = said(capsys)
        assert refused["status"] == "refused" and refused["reason"] == "stale_request"
    assert not (tmp_path / ASSET / "approvals.json").exists()
    assert not (tmp_path / ASSET / "review-decisions.json").exists()
    # The request there is now has another ID.
    main(["reviews", str(run)])
    assert said(capsys)["requests"][0]["request_id"] != identity
    # A plan that is not the one the report describes: nothing is offered at all.
    plan = tmp_path / "assemblies" / ASSEMBLY / "assembly-plan.json"
    plan.write_text(plan.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "stale" and listing["requests"] == []
    assert main(["decide", str(run), identity, "--decision", "approve", "--reviewer",
                 "Kim"]) == 1
    assert said(capsys)["reason"] == "stale_request"


def test_the_approval_itself_checks_the_request_once_more(tmp_path: Path) -> None:
    from modularcharacter import cli
    gate_run(tmp_path)
    with pytest.raises(cli.StaleRequestError, match="Nothing was recorded"):
        cli.approve(tmp_path / ASSET, "pose", "Kim", None, False,
                    request_id="review-" + "0" * 16)
    assert not (tmp_path / ASSET / "approvals.json").exists()


def test_rejecting_and_asking_for_changes_let_nothing_pass(tmp_path: Path, capsys) -> None:
    run = validation_run(tmp_path)
    folder = tmp_path / "assemblies" / ASSEMBLY
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    by_check = {request["check"]: request for request in listing["requests"]}
    assert sorted(by_check) == ["pose_deformation", "seams"]
    seams, tear = by_check["seams"], by_check["pose_deformation"]
    assert tear["pictures_required"] and not seams["pictures_required"]
    assert [picture["name"] for picture in seams["pictures"]] == [
        "assembled.png", "seams.png", "seams_detail.png"]
    assert [Path(path).name for path in seams["review_files"]] == ["seams.blend"]
    assert list(seams["files"]) == ["assembly.blend"]

    assert main(["decide", str(run), seams["request_id"], "--decision", "reject",
                 "--reviewer", "Lee"]) == 2                       # no comment
    assert said(capsys)["reason"] == "bad_input"
    assert main(["decide", str(run), seams["request_id"], "--decision", "reject",
                 "--reviewer", "Lee", "--comment", "the hem is open at the back"]) == 0
    done = said(capsys)
    assert done["decision"] == "rejected" and done["run_state"] == "rejected"
    assert done["next"] is None
    assert main(["decide", str(run), tear["request_id"], "--decision", "request-changes",
                 "--reviewer", "Lee", "--comment", "lower the thigh weights",
                 "--kind", "delegated"]) == 0
    said(capsys)
    document = json.loads((folder / "review-decisions.json").read_text(encoding="utf-8"))
    assert errors("review-decisions.schema.json", document) == []
    assert document["scope"] == "assembly" and document["scope_id"] == ASSEMBLY
    assert [(entry["decision"], entry["check"], entry["kind"])
            for entry in document["decisions"]] == [
        ("rejected", "seams", "human"), ("changes_requested", "pose_deformation", "delegated")]
    assert not (folder / "validation-approvals.json").exists()
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "rejected"
    assert {request["check"]: request["state"] for request in listing["requests"]} == {
        "seams": "rejected", "pose_deformation": "changes_requested"}
    # What holds each back, and what a person can do: the "no" itself did nothing.
    held = {request["check"]: request for request in listing["requests"]}
    assert held["seams"]["held_back"] == {
        "decision": "rejected", "reviewer": "Lee", "kind": "human",
        "comment": "the hem is open at the back",
        "at": document["decisions"][0]["decided_at"]}
    assert held["pose_deformation"]["held_back"]["decision"] == "changes_requested"
    assert held["pose_deformation"]["held_back"]["comment"] == "lower the thigh weights"
    first, *rest = held["seams"]["next_steps"]
    assert first.startswith("Lee rejected this (") and first.endswith(
        "): the hem is open at the back")
    assert held["pose_deformation"]["next_steps"][0].startswith("Lee asked for changes (")
    assert rest == held["pose_deformation"]["next_steps"][1:] and len(rest) == 3
    assert "started nothing" in rest[0] and "another run" in rest[1]
    assert "can still be approved" in rest[2]
    # Every check of the plan's validation, the passed ones too.
    assert listing["validation"] == {"result": "needs_review", "checks": {
        "categories": "passed", "intersections": "passed", "pose_deformation": "needs_review",
        "seams": "needs_review", "structure": "passed"}}

    # The same unchanged files can still be approved, and the "no" stays on record.
    assert main(["decide", str(run), tear["request_id"], "--decision", "approve",
                 "--reviewer", "Kim"]) == 2                       # a tear needs pictures
    said(capsys)
    assert main(["decide", str(run), tear["request_id"], "--decision", "approve",
                 "--reviewer", "Kim", "--reviewed", tear["pictures"][1]["path"]]) == 0
    said(capsys)
    assert main(["decide", str(run), seams["request_id"], "--decision", "approve",
                 "--reviewer", "Kim", "--comment", "looked again: as the asset was"]) == 0
    assert said(capsys)["run_state"] == "approved"
    approvals = json.loads((folder / "validation-approvals.json").read_text(encoding="utf-8"))
    assert errors("validation-approvals.schema.json", approvals) == []
    assert sorted(entry["check"] for entry in approvals["approvals"]) == [
        "pose_deformation", "seams"]
    assert main(["reviews", str(run)]) == 0
    seams = next(request for request in said(capsys)["requests"]
                 if request["check"] == "seams")
    assert [event["decision"] for event in seams["history"]] == ["rejected", "approved"]
    assert seams["held_back"] is None and seams["next_steps"] == []      # approved since
    assert len(json.loads((folder / "review-decisions.json").read_text(
        encoding="utf-8"))["decisions"]) == 2

    # A "no" after the "yes" takes the approval back.
    assert main(["decide", str(run), seams["request_id"], "--decision", "reject",
                 "--reviewer", "Lee", "--comment", "on a third look, no"]) == 0
    done = said(capsys)
    assert done["record"]["withdrew"] == seams["approval"]["approval_id"]
    assert done["run_state"] == "rejected"
    approvals = json.loads((folder / "validation-approvals.json").read_text(encoding="utf-8"))
    assert [entry["check"] for entry in approvals["approvals"]] == ["pose_deformation"]
    assert [entry["approval_id"] for entry in approvals["superseded"]] == [
        seams["approval"]["approval_id"]]


def test_what_failed_is_listed_and_cannot_be_decided(tmp_path: Path, capsys) -> None:
    run = validation_run(tmp_path, structure="failed", categories="needs_review",
                         result="failed")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "failed"
    by_check = {request["check"]: request for request in listing["requests"]}
    for check in ("structure", "categories"):
        assert by_check[check]["state"] == "failed" and not by_check[check]["approvable"]
        for decision in ("approve", "reject"):
            assert main(["decide", str(run), by_check[check]["request_id"], "--decision",
                         decision, "--reviewer", "Kim", "--comment", "fine"]) == 1
            assert said(capsys)["reason"] == "not_approvable"
    folder = tmp_path / "assemblies" / ASSEMBLY
    assert not (folder / "validation-approvals.json").exists()
    assert not (folder / "review-decisions.json").exists()


def test_a_record_another_writer_holds_is_not_written_over(tmp_path: Path, capsys) -> None:
    run = validation_run(tmp_path)
    folder = tmp_path / "assemblies" / ASSEMBLY
    main(["reviews", str(run)])
    seams = next(request for request in said(capsys)["requests"]
                 if request["check"] == "seams")
    with (jsonfile.hold_lock(folder / "validation-approvals.json"),
          jsonfile.hold_lock(folder / "review-decisions.json")):
        for decision in ("approve", "reject"):
            assert main(["decide", str(run), seams["request_id"], "--decision", decision,
                         "--reviewer", "Kim", "--comment", "looked"]) == 1
            assert said(capsys)["reason"] == "conflict"
    assert not (folder / "validation-approvals.json").exists()
    assert not (folder / "review-decisions.json").exists()


def test_approve_does_not_write_over_another_writer_either(tmp_path: Path, capsys) -> None:
    gate_run(tmp_path)
    folder = tmp_path / ASSET
    lock = folder / ".approvals.json.lock"
    with jsonfile.hold_lock(folder / "approvals.json"):
        assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim"]) == 1
        assert "Another writer holds" in capsys.readouterr().err
        assert not (folder / "approvals.json").exists()
    lock.write_text("", encoding="utf-8")          # left by one that was killed: no hindrance
    assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim"]) == 0
    assert sorted(entry.name for entry in folder.iterdir()) == [
        "approvals.json", "manifest.json", "pose-profile.json", "review"]


# --- a run that is going, and one that can be given again ----------------------------------

def test_while_the_run_is_going_nothing_is_listed_and_nothing_decided(
    tmp_path: Path, capsys
) -> None:
    import os

    from test_running import gone_pid, left_marker
    run = gate_run(tmp_path)
    main(["reviews", str(run)])
    identity = said(capsys)["requests"][0]["request_id"]
    marker = left_marker(run, os.getpid(), run_id=run.name, stage="validate")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "running" and listing["requests"] == []
    assert listing["running"]["stage"] == "validate" and listing["running"]["alive"] is True
    assert listing["running"]["pid"] == os.getpid() and str(marker) in listing["next_steps"][0]
    # The stages are those of the report on disk, which is of the run before.
    assert [stage["stage"] for stage in listing["stages"]] == ["plan"]
    assert listing["running"]["stop_request"] is None and listing["validation"] is None
    assert main(["stop", str(run), "--by", "Kim"]) == 0
    said(capsys)
    assert main(["reviews", str(run)]) == 1
    asked = said(capsys)["running"]["stop_request"]
    assert asked["requested_by"] == "Kim" and asked["requested_at"]
    (run / "stop-request.json").unlink()
    assert main(["decide", str(run), identity, "--decision", "approve", "--reviewer", "Kim",
                 "--comment", "arms checked"]) == 1
    refused = said(capsys)
    assert refused["status"] == "refused" and refused["reason"] == "running"
    assert main(["decide", str(run), identity, "--decision", "reject", "--reviewer", "Kim",
                 "--comment", "no"]) == 1
    assert said(capsys)["reason"] == "running"
    assert not (tmp_path / ASSET / "approvals.json").exists()
    assert not (tmp_path / ASSET / "review-decisions.json").exists()
    # A marker that cannot be checked counts as a run that is going.
    left_marker(run, os.getpid(), host="another-machine")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "running" and listing["running"]["alive"] is None
    assert "another host" in listing["next_steps"][0]
    assert main(["decide", str(run), identity, "--decision", "approve", "--reviewer", "Kim",
                 "--comment", "arms checked"]) == 1
    assert said(capsys)["reason"] == "running"

    # One whose process is gone is an interrupted run: said so, and what the files
    # say can still be answered. `reviews` leaves the marker where it is.
    left_marker(run, gone_pid(), run_id=run.name, stage="validate")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "interrupted" and listing["running"]["alive"] is False
    assert "ended without finishing" in listing["next_steps"][0]
    assert [request["request_id"] for request in listing["requests"]] == [identity]
    assert marker.is_file()
    assert main(["decide", str(run), identity, "--decision", "approve", "--reviewer", "Kim",
                 "--comment", "arms checked", "--reviewed",
                 str(run / "review" / "pose_converted.png")]) == 0
    done = said(capsys)
    assert done["run_state"] == "interrupted" and done["next"] is None
    marker.unlink()
    assert main(["reviews", str(run)]) == 0
    assert said(capsys)["state"] == "approved"


def test_a_first_run_that_has_not_ended_has_a_marker_and_no_report(
    tmp_path: Path, capsys
) -> None:
    import os

    from test_running import gone_pid, left_marker
    run = tmp_path / "runs" / "run-0123456789abcdef"
    left_marker(run, os.getpid(), stage="extract")
    for given in (run, run / "run-report.json"):
        assert main(["reviews", str(given)]) == 1
        listing = said(capsys)
        assert listing["state"] == "running" and listing["report"] is None
        assert listing["run_id"] == run.name and listing["running"]["stage"] == "extract"
        assert listing["requests"] == [] and listing["resume_command"] is None
        assert listing["stages"] is None and listing["stop_request"] is None
    assert main(["decide", str(run), "review-" + "0" * 16, "--decision", "approve",
                 "--reviewer", "Kim"]) == 1
    assert said(capsys)["reason"] == "running"
    left_marker(run, gone_pid(), stage="extract")
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "interrupted" and "left no report" in listing["next_steps"][0]


def test_a_report_that_says_how_it_was_given_names_the_command_to_go_on(
    tmp_path: Path, capsys
) -> None:
    run = gate_run(tmp_path)
    report = json.loads((run / "run-report.json").read_text(encoding="utf-8"))
    write(run / "run-report.json", {**report, "invocation": {
        "inputs": [str(tmp_path / "hero.fbx")], "name": None, "mode": None,
        "segmentation": None, "refine_material": [], "config": None,
        "output_root": str(tmp_path), "blender": None}})
    command = f'modularcharacter resume "{run}"'
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["resume_command"] == command
    assert main(["decide", str(run), listing["requests"][0]["request_id"], "--decision",
                 "approve", "--reviewer", "Kim", "--comment", "arms checked", "--reviewed",
                 str(run / "review" / "pose_converted.png")]) == 0
    done = said(capsys)
    assert done["run_state"] == "approved"
    assert done["next"] == f"Run again with the same inputs: {command}"


def test_a_cancelled_run_is_said_so_and_its_requests_can_still_be_answered(
    tmp_path: Path, capsys
) -> None:
    """A report as `run` writes it when it was asked to stop after the plan passed
    on an approval: the state is `cancelled`, and the request is listed as it is."""
    run = gate_run(tmp_path)
    report = json.loads((run / "run-report.json").read_text(encoding="utf-8"))
    asked = {"requested_by": "Kim", "requested_at": "2026-12-24T03:00:00+00:00", "note": None,
             "honoured": True}
    write(run / "run-report.json", {**report, "status": "cancelled", "stopped_at": "assemble",
                                    "stop_request": asked, "next_steps": ["Give it again."]})
    assert main(["reviews", str(run)]) == 1                 # not completed, not approved
    listing = said(capsys)
    assert (listing["state"], listing["run_status"], listing["stopped_at"]) == (
        "cancelled", "cancelled", "assemble")
    assert listing["stop_request"] == asked and listing["next_steps"] == ["Give it again."]
    [request] = listing["requests"]
    assert request["state"] == "review_required" and request["approvable"]
    # A decision is about files and is bound to their hashes: it is taken as always.
    assert main(["decide", str(run), request["request_id"], "--decision", "approve",
                 "--reviewer", "Kim", "--comment", "arms checked", "--reviewed",
                 str(run / "review" / "pose_converted.png")]) == 0
    done = said(capsys)
    assert done["run_state"] == "cancelled" and done["next"] is None
    assert main(["reviews", str(run)]) == 1
    listing = said(capsys)
    assert listing["state"] == "cancelled" and listing["requests"][0]["state"] == "approved"


def test_versions_names_the_pipeline_and_what_its_commands_print(capsys) -> None:
    """`versions` is how a program learns, before it relies on a field, whether
    this pipeline is new enough: the numbers are the ones the commands print."""
    from modularcharacter import __version__, run_cli
    from modularcharacter.core import running
    from modularcharacter.core.review.requests import REVIEWS_VERSION

    assert main(["versions"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed == {
        "versions_version": "1.0",
        "tool": {"name": "modularcharacter", "version": __version__},
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        "interfaces": {"reviews_version": REVIEWS_VERSION,
                       "result_version": run_cli.RESULT_VERSION,
                       "step_version": STEP_VERSION,
                       "run_report_version": run_cli.SCHEMA_VERSION,
                       "marker_version": running.MARKER_VERSION,
                       "stop_version": running.STOP_VERSION},
        "commands": ["assemble", "body-review", "decide", "export", "extract", "inspect", "plan",
                     "pose", "resume", "reviews", "run", "stop", "validate", "versions"]}
    assert printed["interfaces"]["reviews_version"] == "1.5"
    assert printed["interfaces"]["result_version"] == "1.1"
    assert printed["interfaces"]["step_version"] == "1.0"
    with pytest.raises(SystemExit) as refused:      # it takes no arguments
        main(["versions", "something"])
    assert refused.value.code == 2
    with pytest.raises(SystemExit) as shown:        # and the plain version is as before
        main(["--version"])
    assert shown.value.code == 0 and capsys.readouterr().out.strip() == __version__
