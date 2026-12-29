"""Approvals: what a person looked at, and that they let it pass.

A pose conversion or a segmentation that "needs review" is kept out of an
assembly until somebody has reviewed it. An approval is the record of that:
who, when, with what note, and the hash of every file the decision was about.
It holds for those files only. When one of them changes, the approval no
longer applies and the result needs review again.

An approval also says what kind it is and which pictures were looked at. It is
a record of what somebody said they did. Nothing verifies the name or the kind:
this is consent written down, not authentication.

Nothing here approves anything by itself, and a failed result cannot be
approved: there is nothing in it to let pass.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

APPROVALS_SCHEMA_VERSION = "1.2"   # 1.2: the subject conversion
SUBJECTS = ("pose", "segmentation", "conversion")
# Who stands behind an approval: a person who looked; a tool or agent a person
# let decide for them; or a stand-in entered while developing or testing, which
# is no sign-off of anything.
KINDS = ("human", "delegated", "development")
# Records written before 1.1 do not say. They are not taken for a person's.
UNRECORDED_KIND = "unrecorded"
# Reasons that say a segmentation did not do what was asked. A person can accept a
# doubt; these are not doubts.
HARD_SEGMENTATION_REASONS = (
    "no_labelled_faces", "optimization_failed", "face_map_mismatch",
    "boundary_cut_not_applied", "separation_not_completed", "unknown_part",
)


class ApprovalError(ValueError):
    """The result cannot be approved, or the approval cannot be recorded as given."""


def check_pose(profile: Mapping[str, Any]) -> list[str]:
    """What is being accepted when a pose profile is approved. Raises when the
    profile is not one a person can let pass."""
    status = profile.get("status")
    if status == "passed":
        raise ApprovalError("The pose profile passed; there is nothing to approve.")
    if status != "needs_review":
        raise ApprovalError(f"A pose profile with status {status!r} cannot be approved; "
                            "only one that needs review can.")
    if profile.get("result_pose") != profile.get("target_pose"):
        raise ApprovalError(
            f"The pose is {profile.get('result_pose')!r}, not the target "
            f"{profile.get('target_pose')!r}; a review cannot change that.")
    return [str(warning) for warning in profile.get("warnings") or []]


def check_segmentation(report: Mapping[str, Any]) -> list[str]:
    """What is being accepted when a segmentation is approved: its review reasons.
    Raises when it failed, kept less than the source had, or made no parts."""
    status = report.get("status")
    if status == "completed":
        raise ApprovalError("The segmentation needs no review; there is nothing to approve.")
    if status != "needs_review":
        raise ApprovalError(f"A segmentation with status {status!r} cannot be approved; "
                            "only one that needs review can.")
    reasons = list(report.get("review_reasons") or [])
    hard = [reason for reason in reasons if reason in HARD_SEGMENTATION_REASONS]
    if hard:
        raise ApprovalError("This segmentation cannot be approved: " + ", ".join(hard) + ".")
    separation = report.get("separation") or {}
    parts = separation.get("parts") or []
    if separation.get("status") != "separated" or not parts:
        raise ApprovalError("The segmentation made no parts; run `segment --separate`.")
    for part in parts:
        failed = [name for name, check in (part.get("checks") or {}).items()
                  if check.get("result") != "passed"]
        if failed or not part.get("checks"):
            raise ApprovalError(
                f"Part {part.get('part_id')} did not keep what the source had "
                f"({', '.join(failed) or 'not checked'}); that cannot be approved.")
    return reasons


def kind_of(approval: Mapping[str, Any]) -> str:
    """The kind an approval was recorded as; `unrecorded` for one from before 1.1."""
    kind = approval.get("kind")
    return kind if kind in KINDS else UNRECORDED_KIND


def check_reviewed(subject: str, files: Mapping[str, str],
                   reviewed: Sequence[Mapping[str, Any]]) -> None:
    """Refuse pictures that cannot be what was looked at for this decision: one
    named twice, or a picture of a segmentation drawn of a file that is not one of
    the files being approved (it shows an earlier result)."""
    names = [picture.get("name") for picture in reviewed]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise ApprovalError("Pictures named more than once: " + ", ".join(twice) + ".")
    if subject == "pose":
        return      # a pose is drawn of the model files, which the profile does not hold
    stale = [picture["name"] for picture in reviewed
             if picture.get("of") and picture["of"] not in set(files.values())]
    if stale:
        raise ApprovalError(
            "These pictures were drawn of files other than the ones being approved: "
            + ", ".join(stale) + ". Draw them again and look at the result as it is now.")


def make_approval(subject: str, reviewer: str, note: str | None, accepted: list[str],
                  files: Mapping[str, str], approved_at: str, tool_version: str,
                  details: Mapping[str, Any] | None = None, *, kind: str = "human",
                  reviewed: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """One approval. `files` maps each file the decision was about, by its path from
    the asset's folder, to its SHA-256; `accepted` is what review had flagged.
    `reviewed` lists the pictures that were looked at: `name`, `sha256`, and `of`,
    the SHA-256 of the file the picture was drawn of, None when that is not known."""
    if subject not in SUBJECTS:
        raise ApprovalError(f"Unknown subject {subject!r}; one of {', '.join(SUBJECTS)}.")
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    reviewed = sorted(({"name": str(picture["name"]), "sha256": picture["sha256"],
                        "of": picture.get("of")} for picture in reviewed),
                      key=lambda picture: picture["name"])
    check_reviewed(subject, files, reviewed)
    reviewer = reviewer.strip() if isinstance(reviewer, str) else ""
    if not reviewer:
        raise ApprovalError("An approval names the person who reviewed.")
    if not files:
        raise ApprovalError("An approval names the files it is about.")
    if subject == "conversion" and not reviewed:
        raise ApprovalError("A conversion is not approved unseen: name what was looked at "
                            "with --reviewed, the pictures or the conversion.blend that "
                            "`convert` wrote into review/.")
    # A person's approval of no pictures keeps the ID it had before kinds existed.
    key = "|".join([subject, reviewer, approved_at,
                    *(f"{path}={digest}" for path, digest in sorted(files.items())),
                    *([f"kind={kind}"] if kind != "human" else []),
                    *(f"reviewed:{picture['name']}={picture['sha256']}"
                      for picture in reviewed)])
    return {
        "approval_id": "approval-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        "subject": subject, "kind": kind, "reviewer": reviewer, "note": note or None,
        "approved_at": approved_at,
        "tool": {"name": "modularcharacter", "version": tool_version},
        "accepted": list(accepted), "details": dict(details or {}),
        "files": dict(sorted(files.items())),
        "reviewed": reviewed,
    }


def with_approval(document: Mapping[str, Any] | None, asset_id: str,
                  approval: Mapping[str, Any]) -> dict[str, Any]:
    """The approvals of an asset with one added. An earlier approval of the same
    subject is kept in `superseded`: what was decided before stays on record."""
    document = document or {}
    if document and document.get("asset_id") not in (None, asset_id):
        raise ApprovalError(f"These approvals are of {document.get('asset_id')}, not {asset_id}.")
    current = [entry for entry in document.get("approvals", [])
               if entry.get("subject") != approval["subject"]]
    replaced = [entry for entry in document.get("approvals", [])
                if entry.get("subject") == approval["subject"]]
    return {"schema_version": APPROVALS_SCHEMA_VERSION, "asset_id": asset_id,
            "approvals": [*current, dict(approval)],
            "superseded": [*document.get("superseded", []), *replaced]}


def without_approval(document: Mapping[str, Any], subject: str) -> dict[str, Any]:
    """The approvals of an asset with that of one subject withdrawn."""
    gone = [entry for entry in document.get("approvals", []) if entry.get("subject") == subject]
    if not gone:
        raise ApprovalError(f"There is no approval of the {subject} to withdraw.")
    return {**document, "schema_version": APPROVALS_SCHEMA_VERSION,
            "approvals": [entry for entry in document.get("approvals", [])
                          if entry.get("subject") != subject],
            "superseded": [*document.get("superseded", []), *gone]}


def standing_approvals(document: Mapping[str, Any] | None,
                       current: Mapping[str, str | None]) -> dict[str, dict[str, Any]]:
    """The approvals that still apply, by subject.

    `current` gives the SHA-256 each file has now, None when it is gone. An
    approval applies only while every file it was about is as it was.
    """
    standing = {}
    for approval in (document or {}).get("approvals", []):
        files = approval.get("files") or {}
        if approval.get("subject") in SUBJECTS and files and all(
                current.get(path) == digest for path, digest in files.items()):
            standing[approval["subject"]] = dict(approval)
    return standing
