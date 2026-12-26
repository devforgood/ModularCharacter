from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.approval.records import KINDS, ApprovalError

SCHEMA_VERSION = "1.0"
REQUIRED_FILES = ("report", "source_mesh", "candidate_mesh", "topology")


def make_body_region_approval(region: Mapping[str, Any], reviewer: str, approved_at: str,
                              tool_version: str, files: Mapping[str, str], *,
                              note: str | None = None, kind: str = "human") -> dict[str, Any]:
    """Record approval of one needs_review region and the exact files examined."""
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    region_id = region.get("region_id")
    if not isinstance(region_id, str) or not region_id.strip():
        raise ApprovalError("A body-region approval names its region_id.")
    validation = region.get("geometry_validation")
    if not isinstance(validation, Mapping):
        raise ApprovalError("The region has no geometry validation to approve.")
    if validation.get("status") != "needs_review":
        raise ApprovalError("Only a geometry result with needs_review can be approved.")
    findings = validation.get("review_reasons") or []
    if (not isinstance(findings, Sequence) or isinstance(findings, (str, bytes))
            or not findings or any(not isinstance(item, str) or not item for item in findings)):
        raise ApprovalError("A body-region approval names the findings that were reviewed.")
    reviewer = reviewer.strip() if isinstance(reviewer, str) else ""
    if not reviewer:
        raise ApprovalError("An approval names the person who reviewed.")
    if not isinstance(files, Mapping) or set(files) != set(REQUIRED_FILES):
        raise ApprovalError("An approval binds report, source_mesh, candidate_mesh and topology hashes.")
    normalized = dict(sorted(files.items()))
    for label, digest in normalized.items():
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            raise ApprovalError(f"{label} must be a lowercase SHA-256 digest.")
    accepted = sorted(set(findings))
    key = "|".join(["body_reconstruction", region_id, reviewer, approved_at, f"kind={kind}",
                    *(f"{label}={digest}" for label, digest in normalized.items()),
                    *(f"finding:{finding}" for finding in accepted)])
    return {"approval_id": "body-approval-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
            "subject": "body_reconstruction", "region_id": region_id, "kind": kind,
            "reviewer": reviewer, "note": note or None, "approved_at": approved_at,
            "tool": {"name": "modularcharacter", "version": tool_version},
            "accepted": accepted, "files": normalized}


def standing_body_region_approval(approval: Mapping[str, Any] | None,
                                   region: Mapping[str, Any],
                                   current_files: Mapping[str, str | None]) -> bool:
    """Whether approval still describes this region and all four current files."""
    if not approval or approval.get("subject") != "body_reconstruction":
        return False
    validation = region.get("geometry_validation") or {}
    findings = sorted(set(validation.get("review_reasons") or []))
    files = approval.get("files") or {}
    return bool(validation.get("status") == "needs_review"
                and approval.get("region_id") == region.get("region_id")
                and approval.get("accepted") == findings
                and set(files) == set(REQUIRED_FILES)
                and all(current_files.get(label) == digest for label, digest in files.items()))
