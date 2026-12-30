"""Approvals of checks that validation sent to review."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.approval.records import ApprovalError
from modularcharacter.core.approval.validation import (
    check_validation, make_validation_approval, open_reviews, standing_validation_approvals,
    with_validation_approval, without_validation_approval,
)

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                     / "validation-approvals.schema.json").read_text(encoding="utf-8"))
FILES = {"assembly-1.blend": "a" * 64, "seam-baseline.json": "b" * 64}
SEAMS = ["part-a has 8 open boundary edges."]
PICTURE = {"name": "torn.png", "sha256": "c" * 64, "of": None}


def validation(**changes) -> dict:
    return {"structure": "passed", "weight_integrity": "passed", "materials": "passed",
            "pose_deformation": "passed", "intersections": "passed", "seams": "needs_review",
            "shared_skeleton": "passed", "categories": "passed", "pose_profiles": "passed",
            "findings": {"seams": list(SEAMS)}, "result": "needs_review", **changes}


def approval(check: str = "seams", accepted: list[str] | None = None, **changes) -> dict:
    return make_validation_approval(**{
        "check": check, "reviewer": "Kim", "note": "hems", "accepted": accepted or SEAMS,
        "files": FILES, "approved_at": "2026-12-24T00:00:00+00:00", "tool_version": "0.1.0",
        **changes})


def test_a_check_that_needs_review_can_be_approved_and_no_other() -> None:
    assert check_validation(validation(), "seams") == SEAMS
    for check, changes, said in (
        ("intersections", {}, "passed; there is nothing to approve"),
        ("seams", {"seams": "failed"}, "only a check that needs review"),
        ("seams", {"seams": "not_run"}, "only a check that needs review"),
        ("seams", {"findings": {}}, "says nothing of seams"),
        ("materials", {"materials": "needs_review"}, "cannot be approved"),
        ("categories", {"categories": "needs_review"}, "cannot be approved"),
    ):
        with pytest.raises(ApprovalError, match=said):
            check_validation(validation(**changes), check)


def test_too_many_bones_on_a_vertex_can_be_approved_and_loose_weights_cannot() -> None:
    said = ["part-a: 1 of 8 vertices use more than 8 bone influences (up to 9)."]
    found = validation(seams="passed", bone_influences="needs_review",
                       findings={"bone_influences": said})
    assert open_reviews(found, {}) == (["bone_influences"], [])
    made = approval("bone_influences", check_validation(found, "bone_influences"))
    document = with_validation_approval(None, "assembly-1", made)
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(document)] == []
    standing = standing_validation_approvals(document, "assembly-1", FILES, found)
    assert open_reviews(found, standing) == ([], [])
    loose = {**found, "weight_integrity": "needs_review"}
    assert open_reviews(loose, standing) == ([], ["weight_integrity"])


def test_an_approval_names_who_which_check_what_was_said_and_which_files() -> None:
    made = approval()
    assert made["subject"] == "validation" and made["check"] == "seams"
    assert made["accepted"] == SEAMS and made["files"] == FILES and made["kind"] == "human"
    document = with_validation_approval(None, "assembly-1", made)
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(document)] == []
    assert approval(kind="development")["approval_id"] != made["approval_id"]
    assert approval("intersections", ["x"])["approval_id"] != approval("seams", ["x"])[
        "approval_id"]
    for changes, said in (({"reviewer": " "}, "names the person"), ({"files": {}}, "the files"),
                          ({"kind": "robot"}, "Unknown kind")):
        with pytest.raises(ApprovalError, match=said):
            approval(**changes)


def test_a_tear_is_not_approved_without_the_pictures_looked_at() -> None:
    with pytest.raises(ApprovalError, match="names the pictures"):
        approval("pose_deformation", ["A thigh tears part-a."])
    made = approval("pose_deformation", ["A thigh tears part-a."], reviewed=[PICTURE])
    assert made["reviewed"] == [PICTURE]
    # A picture drawn of another file than the ones approved shows an earlier result.
    with pytest.raises(ApprovalError, match="drawn of files other than"):
        approval(reviewed=[{**PICTURE, "of": "d" * 64}])
    assert approval(reviewed=[{**PICTURE, "of": "a" * 64}])["reviewed"][0]["of"] == "a" * 64


def test_approvals_are_kept_one_per_check_and_nothing_is_forgotten() -> None:
    first = approval()
    document = with_validation_approval(None, "assembly-1", first)
    crossing = approval("intersections", ["a and b intersect."])
    document = with_validation_approval(document, "assembly-1", crossing)
    again = approval(note="looked again", approved_at="2026-12-25T00:00:00+00:00")
    document = with_validation_approval(document, "assembly-1", again)
    assert [entry["approval_id"] for entry in document["approvals"]] == [
        crossing["approval_id"], again["approval_id"]]
    assert document["superseded"] == [first]
    document = without_validation_approval(document, "seams")
    assert [entry["check"] for entry in document["approvals"]] == ["intersections"]
    assert document["superseded"] == [first, again]
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(document)] == []
    with pytest.raises(ApprovalError, match="no approval of seams"):
        without_validation_approval(document, "seams")
    with pytest.raises(ApprovalError, match="not assembly-2"):
        with_validation_approval(document, "assembly-2", first)


def test_an_approval_stands_while_files_and_findings_are_as_they_were() -> None:
    document = with_validation_approval(None, "assembly-1", approval())

    def standing(files: dict = FILES, name: str = "assembly-1", **changes) -> list[str]:
        return sorted(standing_validation_approvals(document, name, files, validation(**changes)))

    assert standing() == ["seams"]
    assert standing({**FILES, "assembly-1.blend": "0" * 64}) == []      # assembled again
    assert standing({"assembly-1.blend": "a" * 64}) == []               # a file is gone
    assert standing(name="assembly-2") == []
    assert standing(findings={"seams": ["part-a has 9 open boundary edges."]}) == []
    assert standing(findings={"seams": [*SEAMS, "part-b has 2 open boundary edges."]}) == []
    assert standing(seams="failed") == [] and standing(seams="passed") == []
    assert standing_validation_approvals(None, "assembly-1", FILES, validation()) == {}


def test_what_stands_between_a_plan_and_its_export() -> None:
    checks = validation(intersections="needs_review", pose_deformation="needs_review")
    assert open_reviews(checks, {}) == (["intersections", "pose_deformation", "seams"], [])
    assert open_reviews(checks, {"seams": {}, "intersections": {}}) == (["pose_deformation"], [])
    assert open_reviews(checks, {"seams": {}, "intersections": {}, "pose_deformation": {}}) == (
        [], [])
    # Garments in one slot can be let pass; two bodies cannot.
    assert open_reviews(validation(seams="passed", garment_slots="needs_review"), {}) == (
        ["garment_slots"], [])
    # No approval reaches a check that failed, was not run, or is not one of these.
    everything = {"seams": {}, "structure": {}, "categories": {}, "pose_profiles": {}}
    assert open_reviews(validation(structure="failed"), everything) == ([], ["structure"])
    assert open_reviews(validation(categories="needs_review", pose_profiles="not_run"),
                        everything) == ([], ["categories", "pose_profiles"])


@pytest.mark.parametrize("kind, development", [("development", True), ("human", False)])
def test_export_says_which_approvals_of_validation_it_rests_on(
        kind: str, development: bool, tmp_path: Path, monkeypatch, capsys) -> None:
    """An export let through by an approval of a check names it, and says so when the
    approval is a development stand-in, as it does for a pose or a segmentation."""
    from modularcharacter import cli

    manifest = {
        "validated": False, "name": "Hero", "parts": [], "customization": None,
        "combined": {"file": "SK_Hero.fbx"}, "review": {"file": "Hero_review.glb"},
        "approvals_used": [], "conversions": [], "approved_pairs": [],
        "validation_approvals": [{"approval_id": "approval-1", "check": "intersections",
                                  "reviewer": "Kim", "kind": kind, "accepted": []}],
    }
    monkeypatch.setattr(cli, "export", lambda *args: (manifest, tmp_path / "export"))
    assert cli.main(["export", str(tmp_path / "assembly-plan.json")]) == 0
    printed = capsys.readouterr().out
    assert ("Rests on an approval: intersections of validation approved by Kim "
            f"(approval-1, {kind}).") in printed
    assert ("DEVELOPMENT APPROVAL" in printed) is development
    # What was approved is not called unvalidated; only a stand-in keeps it from production.
    assert "Validated with approvals" in printed and "NOT VALIDATED" not in printed
    assert ("Not a production export" in printed) is development
