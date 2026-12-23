"""A person's approval of a result that was sent to review."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.approval.records import (
    ApprovalError, check_pose, check_segmentation, kind_of, make_approval, standing_approvals,
    with_approval, without_approval,
)
from modularcharacter.core.compatibility.gate import approval_kind_warnings, build_plan
from test_compatibility import part, segmented, skeleton

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
ASSET = "asset-" + "a" * 16
WHEN = "2026-12-22T10:00:00+00:00"


def errors(schema: str, record: dict) -> list[str]:
    return [error.message for error in Draft202012Validator(
        json.loads((SCHEMAS / schema).read_text(encoding="utf-8"))).iter_errors(record)]


def approval(subject: str = "pose", **changes) -> dict:
    given = {"reviewer": "Kim", "note": "looked at it", "accepted": ["a warning"],
             "files": {"pose-profile.json": "1" * 64}, "approved_at": WHEN,
             "tool_version": "0.1.0", "details": {}}
    given.update(changes)
    return make_approval(subject, **given)


def report(**changes) -> dict:
    found = {"status": "needs_review", "review_reasons": ["non_manifold_edges", "low_confidence"],
             "separation": {"status": "separated", "parts": [
                 {"part_id": "part-1", "checks": {"uvs": {"result": "passed"},
                                                  "weights": {"result": "passed"}}}]}}
    found.update(changes)
    return found


# --- what can be approved ---------------------------------------------------------------

def test_a_pose_that_needs_review_can_be_approved_and_no_other() -> None:
    profile = {"status": "needs_review", "result_pose": "a_pose", "target_pose": "a_pose",
               "warnings": ["Converted assets need review before assembly."]}
    assert check_pose(profile) == ["Converted assets need review before assembly."]
    for change in ({"status": "passed"}, {"status": "failed"}, {"status": "rejected"},
                   {"status": None}, {"result_pose": "t_pose"}):
        with pytest.raises(ApprovalError):
            check_pose({**profile, **change})


def test_a_segmentation_in_doubt_can_be_approved() -> None:
    assert check_segmentation(report()) == ["non_manifold_edges", "low_confidence"]


@pytest.mark.parametrize("changes", [
    {"status": "completed"}, {"status": "failed"}, {"status": "rendered"},
    {"review_reasons": ["low_confidence", "unknown_part"]},
    {"review_reasons": ["separation_not_completed"]},
    {"review_reasons": ["optimization_failed"]},
    {"separation": None},
    {"separation": {"status": "rolled_back", "parts": []}},
    {"separation": {"status": "separated", "parts": [
        {"part_id": "part-1", "checks": {"uvs": {"result": "failed"}}}]}},
    {"separation": {"status": "separated", "parts": [{"part_id": "part-1", "checks": {}}]}},
])
def test_a_segmentation_that_failed_or_lost_something_cannot_be_approved(changes: dict) -> None:
    with pytest.raises(ApprovalError):
        check_segmentation(report(**changes))


# --- the record --------------------------------------------------------------------------

def test_an_approval_names_who_what_and_which_files() -> None:
    found = approval()
    assert found["approval_id"].startswith("approval-") and found["reviewer"] == "Kim"
    assert found["files"] == {"pose-profile.json": "1" * 64}
    assert approval()["approval_id"] == found["approval_id"]
    assert approval(reviewer="Lee")["approval_id"] != found["approval_id"]
    assert approval(files={"pose-profile.json": "2" * 64})["approval_id"] != found["approval_id"]
    for wrong in ({"reviewer": "  "}, {"files": {}}):
        with pytest.raises(ApprovalError):
            approval(**wrong)
    with pytest.raises(ApprovalError):
        approval("validation")


def test_an_approval_says_what_kind_it_is_and_which_pictures_were_looked_at() -> None:
    plain = approval()
    assert plain["kind"] == "human" and plain["reviewed"] == []
    # A person's approval of no pictures has the ID it had before kinds were recorded.
    assert plain["approval_id"] == "approval-" + hashlib.sha256(
        f"pose|Kim|{WHEN}|pose-profile.json={'1' * 64}".encode()).hexdigest()[:16]
    picture = {"name": "pose_converted.png", "sha256": "5" * 64, "of": "6" * 64}
    seen = approval(kind="delegated", reviewed=[picture, {"name": "a.png", "sha256": "7" * 64}])
    assert seen["kind"] == "delegated"
    assert seen["reviewed"] == [{"name": "a.png", "sha256": "7" * 64, "of": None}, picture]
    assert len({plain["approval_id"], seen["approval_id"],
                approval(kind="development")["approval_id"],
                approval(reviewed=[picture])["approval_id"],
                approval(reviewed=[{**picture, "sha256": "8" * 64}])["approval_id"]}) == 5
    assert errors("approvals.schema.json", with_approval(None, ASSET, seen)) == []
    with pytest.raises(ApprovalError, match="kind"):
        approval(kind="agent")
    with pytest.raises(ApprovalError, match="more than once"):
        approval(reviewed=[picture, picture])


def test_a_picture_of_an_earlier_segmentation_is_not_what_was_reviewed() -> None:
    files = {"segmentation/segmentation-report.json": "3" * 64, "segmentation/body.fbx": "4" * 64}
    fresh = {"name": "segmentation_body.png", "sha256": "5" * 64, "of": "4" * 64}
    assert approval("segmentation", files=files, reviewed=[fresh])["reviewed"] == [fresh]
    with pytest.raises(ApprovalError, match="segmentation_body.png"):
        approval("segmentation", files=files, reviewed=[{**fresh, "of": "9" * 64}])
    # Where the picture came from is not known: recorded as that, not refused.
    assert approval("segmentation", files=files,
                    reviewed=[{**fresh, "of": None}])["reviewed"][0]["of"] is None


def test_an_approval_from_before_kinds_is_read_and_not_taken_for_a_persons() -> None:
    old = {key: value for key, value in approval().items() if key not in ("kind", "reviewed")}
    document = {"schema_version": "1.0", "asset_id": ASSET, "approvals": [old], "superseded": []}
    assert errors("approvals.schema.json", document) == []
    assert kind_of(old) == "unrecorded" and kind_of(approval()) == "human"
    assert list(standing_approvals(document, {"pose-profile.json": "1" * 64})) == ["pose"]
    found = plan_of(part("converted", pose_status="needs_review"), pose=old)
    assert found["parts"][0]["approvals"][0]["kind"] == "unrecorded"
    assert any("before kinds were recorded" in warning for warning in found["warnings"])
    # Adding to an old document keeps what it held and says nothing new of it.
    cut = approval("segmentation", files={"segmentation/segmentation-report.json": "3" * 64})
    document = with_approval(document, ASSET, cut)
    assert document["schema_version"] == "1.1" and "kind" not in document["approvals"][0]
    assert errors("approvals.schema.json", document) == []


def test_a_plan_says_what_kind_of_approval_it_rests_on() -> None:
    record = part("converted", pose_status="needs_review")
    person = plan_of(record, pose=approval())
    assert person["parts"][0]["approvals"][0]["kind"] == "human"
    assert len(person["warnings"]) == 1
    stand_in = plan_of(record, pose=approval(kind="development"))
    assert stand_in["parts"][0]["approvals"][0]["kind"] == "development"
    assert any("development" in warning and "not a production result" in warning
               for warning in stand_in["warnings"])
    assert stand_in["assembly_id"] != person["assembly_id"]
    agent = plan_of(record, pose=approval(kind="delegated"))
    assert any("delegated" in warning for warning in agent["warnings"])
    assert approval_kind_warnings(["human", "human"]) == []
    assert len(approval_kind_warnings(["development", "delegated", "unrecorded"])) == 3


def test_approvals_are_kept_one_per_subject_and_nothing_is_forgotten() -> None:
    first = approval()
    document = with_approval(None, ASSET, first)
    assert errors("approvals.schema.json", document) == []
    second = approval(reviewer="Lee")
    cut = approval("segmentation", files={"segmentation/segmentation-report.json": "3" * 64})
    document = with_approval(with_approval(document, ASSET, second), ASSET, cut)
    assert [entry["reviewer"] for entry in document["approvals"]] == ["Lee", "Kim"]
    assert document["superseded"] == [first]
    document = without_approval(document, "pose")
    assert [entry["subject"] for entry in document["approvals"]] == ["segmentation"]
    assert document["superseded"] == [first, second]
    assert errors("approvals.schema.json", document) == []
    with pytest.raises(ApprovalError):
        without_approval(document, "pose")
    with pytest.raises(ApprovalError):
        with_approval(document, "asset-" + "b" * 16, first)


def test_an_approval_stands_only_while_its_files_are_as_they_were() -> None:
    document = with_approval(None, ASSET, approval(files={"a.json": "1" * 64, "b.blend": "2" * 64}))
    assert list(standing_approvals(document, {"a.json": "1" * 64, "b.blend": "2" * 64})) == ["pose"]
    assert standing_approvals(document, {"a.json": "1" * 64, "b.blend": "9" * 64}) == {}
    assert standing_approvals(document, {"a.json": "1" * 64, "b.blend": None}) == {}
    assert standing_approvals(document, {"a.json": "1" * 64}) == {}
    assert standing_approvals(None, {}) == {}
    # What was withdrawn decides nothing.
    assert standing_approvals(without_approval(document, "pose"),
                              {"a.json": "1" * 64, "b.blend": "2" * 64}) == {}


# --- the gate ----------------------------------------------------------------------------

def plan_of(record: dict, **approvals) -> dict:
    found = build_plan([record], skeleton(), approvals={record["part_id"]: approvals})
    assert errors("assembly-plan.schema.json", found) == []
    return found


def test_an_approved_review_lets_a_part_through_and_the_plan_says_so() -> None:
    record = part(pose_status="needs_review")
    assert build_plan([record], skeleton())["parts"][0]["reason_codes"] == ["pose_not_validated"]
    found = plan_of(record, pose=approval())
    entry = found["parts"][0]
    assert found["status"] == "planned" and entry["accepted"] and entry["reason_codes"] == []
    assert entry["approvals"] == [{
        "approval_id": approval()["approval_id"], "subject": "pose", "reviewer": "Kim",
        "approved_at": WHEN, "accepted": ["a warning"], "kind": "human"}]
    assert found["policy"]["approvals_used"] == [approval()["approval_id"]]
    assert any("the reviewer did" in warning for warning in found["warnings"])
    # Not the plan that the checks alone would have made.
    assert found["assembly_id"] != build_plan([record], skeleton())["assembly_id"]


def test_an_approval_that_was_not_needed_is_not_claimed() -> None:
    found = plan_of(part(), pose=approval())
    assert found["status"] == "planned" and found["parts"][0]["approvals"] == []
    assert found["policy"]["approvals_used"] == [] and found["warnings"] == []
    assert found["assembly_id"] == build_plan([part()], skeleton())["assembly_id"]


@pytest.mark.parametrize(("record", "expected"), [
    (part(pose_profile_id=None), "pose_unknown"),               # no profile at all
    (part(pose_status="failed"), "pose_not_validated"),
    (part(pose_status="rejected"), "pose_not_validated"),
    (part(pose_status="needs_review", pose_label="t_pose"), "pose_not_target"),
])
def test_an_approval_answers_needs_review_and_nothing_else(record: dict, expected: str) -> None:
    found = plan_of(record, pose=approval(), segmentation=approval("segmentation"))
    assert found["status"] == "rejected"
    assert found["parts"][0]["reason_codes"] == [expected]
    assert found["parts"][0]["approvals"] == [] and found["policy"]["approvals_used"] == []


def test_a_segmented_part_needs_the_approval_of_its_segmentation() -> None:
    record = segmented(review_required=True)
    cut = approval("segmentation")
    assert plan_of(record, pose=approval())["parts"][0]["reason_codes"] == [
        "segmentation_needs_review"]
    found = plan_of(record, segmentation=cut)
    assert found["status"] == "planned"
    assert [entry["subject"] for entry in found["parts"][0]["approvals"]] == ["segmentation"]
    # A part that lost what its source had, or does not say, is not a matter of review.
    lost = segmented(review_required=True)
    lost["segmentation"]["preservation"] = {"result": "failed"}
    assert plan_of(lost, segmentation=cut)["status"] == "rejected"
    silent = segmented()
    del silent["segmentation"]["review_required"]
    assert plan_of(silent, segmentation=cut)["status"] == "rejected"
    both = segmented(review_required=True)
    both["pose_status"] = "needs_review"
    found = plan_of(both, pose=approval(), segmentation=cut)
    assert found["status"] == "planned" and len(found["policy"]["approvals_used"]) == 2


# --- the command -------------------------------------------------------------------------

def workspace(tmp_path: Path, status: str = "needs_review") -> Path:
    folder = tmp_path / ASSET
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"asset_id": ASSET}), encoding="utf-8")
    (folder / "pose-profile.json").write_text(json.dumps({
        "pose_profile_id": "pose-1", "status": status, "result_pose": "a_pose",
        "target_pose": "a_pose", "source_pose": "t_pose", "normalization_method": "bone_transform",
        "warnings": ["Converted assets need review before assembly."]}), encoding="utf-8")
    return folder


def test_approving_writes_a_record_and_withdrawing_keeps_it_on_file(tmp_path: Path, capsys) -> None:
    folder = workspace(tmp_path)
    assert main(["approve", str(folder), "--subject", "pose"]) == 2
    assert "--reviewer" in capsys.readouterr().err
    assert not (folder / "approvals.json").exists()
    assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim",
                 "--note", "arms checked in the viewport"]) == 0
    document = json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
    assert errors("approvals.schema.json", document) == []
    [found] = document["approvals"]
    assert found["reviewer"] == "Kim" and found["note"] == "arms checked in the viewport"
    assert found["accepted"] == ["Converted assets need review before assembly."]
    assert found["details"]["pose_profile_id"] == "pose-1"
    assert list(found["files"]) == ["pose-profile.json"]
    assert main(["approve", str(folder), "--subject", "pose", "--withdraw"]) == 0
    document = json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
    assert document["approvals"] == [] and document["superseded"] == [found]
    assert main(["approve", str(folder), "--subject", "pose", "--withdraw"]) == 2


def test_the_kind_and_the_pictures_named_are_written_down(tmp_path: Path, capsys) -> None:
    folder = workspace(tmp_path)
    pictures = tmp_path / "runs" / "review"
    pictures.mkdir(parents=True)
    (pictures / "pose_converted.png").write_bytes(b"a picture")
    (pictures / "pose_source.png").write_bytes(b"another")
    (pictures / "pictures.json").write_text(json.dumps({"pose_converted": "6" * 64}),
                                            encoding="utf-8")
    assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim",
                 "--reviewed", str(pictures / "missing.png")]) == 2
    with pytest.raises(SystemExit):
        main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim",
              "--kind", "agent"])
    assert not (folder / "approvals.json").exists()
    capsys.readouterr()
    assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "suite",
                 "--kind", "development", "--reviewed", str(pictures / "pose_source.png"),
                 str(pictures / "pose_converted.png")]) == 0
    out = capsys.readouterr().out
    assert "development" in out and "no sign-off" in out and "pose_source.png" in out
    document = json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
    assert errors("approvals.schema.json", document) == [] and document["schema_version"] == "1.1"
    [found] = document["approvals"]
    assert found["kind"] == "development"
    assert found["reviewed"] == [
        {"name": "pose_converted.png", "sha256": hashlib.sha256(b"a picture").hexdigest(),
         "of": "6" * 64},
        {"name": "pose_source.png", "sha256": hashlib.sha256(b"another").hexdigest(),
         "of": None}]
    # Where the pictures lie is not in the record.
    assert str(tmp_path) not in (folder / "approvals.json").read_text(encoding="utf-8")


def test_what_passed_failed_or_is_not_there_is_not_approved(tmp_path: Path, capsys) -> None:
    for status in ("passed", "failed"):
        folder = workspace(tmp_path / status, status)
        assert main(["approve", str(folder), "--subject", "pose", "--reviewer", "Kim"]) == 2
        assert not (folder / "approvals.json").exists()
    folder = workspace(tmp_path / "none")
    assert main(["approve", str(folder), "--subject", "segmentation", "--reviewer", "Kim"]) == 2
    assert "No segmentation" in capsys.readouterr().err
    assert main(["approve", str(tmp_path), "--subject", "pose", "--reviewer", "Kim"]) == 2
