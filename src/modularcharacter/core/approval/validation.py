"""Approvals of what validation sent to review in an assembly.

`validate` asks a person to look when parts cut into each other, when a mesh has
open edges that are not plainly the asset's own, when a bend tears a mesh, when
vertices follow more bones than an engine keeps by default, when the engine is known
to import a mesh differently, or when garments of different assets take one place. An approval here is the
record that somebody looked at one of these checks and let it pass: who, when, the
sentences validation had written about it, and the hash of the files it was about. It
holds while those files are as they were and validation still says the same of the
check, word for word. The check stays "needs_review" in the plan; the approval is kept
beside it, and `export` says which approvals it rested on.

A check that failed cannot be approved, and neither can any other check.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.approval.records import KINDS, ApprovalError, check_reviewed

VALIDATION_APPROVALS_SCHEMA_VERSION = "1.3"   # 1.1: bone_influences, 1.2: engine_import,
                                              # 1.3: garment_slots
VALIDATION_APPROVALS_NAME = "validation-approvals.json"
SUBJECT = "validation"
# The checks whose "needs review" a person can let pass.
CHECKS = ("seams", "intersections", "pose_deformation", "bone_influences", "engine_import",
          "garment_slots")
# A tear was damage in four of five real cases looked at: it is not approved
# without naming the pictures that were looked at.
PICTURES_REQUIRED = ("pose_deformation",)
# What `validation` holds besides the results of checks.
_RESULTS = ("passed", "needs_review", "failed", "not_run")


def results_of(validation: Mapping[str, Any]) -> dict[str, str]:
    """The result of every check in a plan's `validation`, by check name."""
    return {name: value for name, value in validation.items()
            if name != "result" and isinstance(value, str) and value in _RESULTS}


def check_validation(validation: Mapping[str, Any], check: str) -> list[str]:
    """What is being accepted when `check` is approved: the sentences validation
    wrote about it. Raises when the check is not one a person can let pass."""
    if check not in CHECKS:
        raise ApprovalError(f"{check!r} cannot be approved; one of {', '.join(CHECKS)}.")
    result = validation.get(check)
    if result == "passed":
        raise ApprovalError(f"{check} passed; there is nothing to approve.")
    if result != "needs_review":
        raise ApprovalError(f"{check} is {result or 'not run'!r}; only a check that needs "
                            "review can be approved. Run `validate` first.")
    findings = [str(text) for text in (validation.get("findings") or {}).get(check) or []]
    if not findings:
        raise ApprovalError(f"Validation says nothing of {check}; there is nothing to look at.")
    return findings


def make_validation_approval(
    check: str, reviewer: str, note: str | None, accepted: Sequence[str],
    files: Mapping[str, str], approved_at: str, tool_version: str, *,
    kind: str = "human", reviewed: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """One approval of one check. `files` maps the files the decision was about, by
    their path from the plan's folder, to their SHA-256; `accepted` is what
    validation said of the check."""
    if check not in CHECKS:
        raise ApprovalError(f"{check!r} cannot be approved; one of {', '.join(CHECKS)}.")
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    reviewed = sorted(({"name": str(picture["name"]), "sha256": picture["sha256"],
                        "of": picture.get("of")} for picture in reviewed),
                      key=lambda picture: picture["name"])
    check_reviewed(SUBJECT, files, reviewed)
    if check in PICTURES_REQUIRED and not reviewed:
        raise ApprovalError(f"An approval of {check} names the pictures that were looked "
                            "at (--reviewed).")
    reviewer = reviewer.strip() if isinstance(reviewer, str) else ""
    if not reviewer:
        raise ApprovalError("An approval names the person who reviewed.")
    if not files:
        raise ApprovalError("An approval names the files it is about.")
    if not accepted:
        raise ApprovalError("An approval names what it accepts.")
    key = "|".join([SUBJECT, check, reviewer, approved_at, f"kind={kind}",
                    *(f"{path}={digest}" for path, digest in sorted(files.items())),
                    *(f"accepted:{text}" for text in accepted),
                    *(f"reviewed:{picture['name']}={picture['sha256']}"
                      for picture in reviewed)])
    return {
        "approval_id": "approval-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        "subject": SUBJECT, "check": check, "kind": kind, "reviewer": reviewer,
        "note": note or None, "approved_at": approved_at,
        "tool": {"name": "modularcharacter", "version": tool_version},
        "accepted": list(accepted), "files": dict(sorted(files.items())),
        "reviewed": reviewed,
    }


def with_validation_approval(document: Mapping[str, Any] | None, assembly_id: str,
                             approval: Mapping[str, Any]) -> dict[str, Any]:
    """The approvals of an assembly with one added. An earlier approval of the same
    check is kept in `superseded`."""
    document = document or {}
    if document and document.get("assembly_id") not in (None, assembly_id):
        raise ApprovalError(
            f"These approvals are of {document.get('assembly_id')}, not {assembly_id}.")
    same = [entry for entry in document.get("approvals", [])
            if entry.get("check") == approval["check"]]
    return {"schema_version": VALIDATION_APPROVALS_SCHEMA_VERSION, "assembly_id": assembly_id,
            "approvals": [*(entry for entry in document.get("approvals", [])
                            if entry.get("check") != approval["check"]), dict(approval)],
            "superseded": [*document.get("superseded", []), *same]}


def without_validation_approval(document: Mapping[str, Any], check: str) -> dict[str, Any]:
    """The approvals of an assembly with that of one check withdrawn."""
    gone = [entry for entry in document.get("approvals", []) if entry.get("check") == check]
    if not gone:
        raise ApprovalError(f"There is no approval of {check} to withdraw.")
    return {**document, "schema_version": VALIDATION_APPROVALS_SCHEMA_VERSION,
            "approvals": [entry for entry in document.get("approvals", [])
                          if entry.get("check") != check],
            "superseded": [*document.get("superseded", []), *gone]}


def standing_validation_approvals(
    document: Mapping[str, Any] | None, assembly_id: str,
    current: Mapping[str, str | None], validation: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """The approvals that still apply, by check.

    `current` gives the SHA-256 each file has now, None when it is gone. An
    approval applies while every file it was about is as it was, the check still
    needs review, and validation says of it exactly what was accepted.
    """
    if not document or document.get("assembly_id") != assembly_id:
        return {}
    standing = {}
    for approval in document.get("approvals", []):
        check, files = approval.get("check"), approval.get("files") or {}
        if (check in CHECKS and files and validation.get(check) == "needs_review"
                and all(current.get(path) == digest for path, digest in files.items())
                and list(approval.get("accepted") or []) == [
                    str(text) for text in (validation.get("findings") or {}).get(check) or []]):
            standing[check] = dict(approval)
    return standing


def open_reviews(validation: Mapping[str, Any],
                 standing: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """What still stands between an assembled plan and an export: the checks a
    person could approve and has not, and the checks nobody can approve (failed,
    not run, or a review of something else)."""
    waiting, closed = [], []
    for check, result in results_of(validation).items():
        if result == "passed":
            continue
        if result == "needs_review" and check in CHECKS:
            if check not in standing:
                waiting.append(check)
        else:
            closed.append(check)
    return sorted(waiting), sorted(closed)
