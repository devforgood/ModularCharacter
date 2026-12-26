"""Review requests for reconstructed body regions.

This adapter is deliberately explicit about artifact bindings: callers supply
SHA-256 digests for the report, source mesh, candidate mesh and topology.
Missing evidence is a refusal, never an implicitly approvable request.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.approval.body_reconstruction import REQUIRED_FILES
from modularcharacter.core.review.requests import request_id


def body_region_request(
    report: Mapping[str, Any], region_id: str,
    files: Mapping[str, str | None], *,
    approvals: Mapping[str, Any] | None = None,
    decisions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a standard review-request payload for one report region.

    Only `needs_review` geometry is offered. `failed` remains non-approvable;
    `candidate` and absent geometry checks have nothing to review. The returned
    payload is compatible with the read-only request shape used by `reviews`.
    The caller remains responsible for persisting the eventual approval.
    """
    if not isinstance(region_id, str) or not region_id.strip():
        raise ValueError("region_id must be a non-empty string")
    regions = report.get("regions") or []
    region = next((item for item in regions if item.get("region_id") == region_id), None)
    if region is None:
        raise ValueError(f"unknown body region {region_id!r}")
    validation = region.get("geometry_validation") or {}
    status = validation.get("status")
    if status not in {"candidate", "needs_review", "failed"}:
        raise ValueError("region has no recognized geometry validation")
    findings = sorted(set(validation.get("review_reasons") or []))
    if not findings:
        raise ValueError("geometry validation has no review findings")
    refusal = None
    if status != "needs_review":
        refusal = ("A failed geometry check cannot be approved." if status == "failed"
                   else "A candidate geometry check has nothing awaiting approval.")
    normalized = dict(sorted(files.items())) if isinstance(files, Mapping) else {}
    if set(normalized) != set(REQUIRED_FILES):
        refusal = refusal or "The request must bind report, source_mesh, candidate_mesh and topology."
    for label, digest in normalized.items():
        if not isinstance(digest, str) or len(digest) != 64 or any(
            char not in "0123456789abcdef" for char in digest
        ):
            refusal = refusal or f"{label} is not a lowercase SHA-256 digest."
    if refusal:
        normalized = {key: value for key, value in normalized.items()
                      if isinstance(value, str) and len(value) == 64
                      and all(char in "0123456789abcdef" for char in value)}
    identity = request_id("body_reconstruction", region_id, None, normalized, findings)
    history = []
    for approval in (approvals or {}).get("approvals", []):
        if approval.get("subject") == "body_reconstruction" and approval.get("region_id") == region_id:
            history.append({"decision": "approved", "id": approval.get("approval_id"),
                            "at": approval.get("approved_at"), "reviewer": approval.get("reviewer"),
                            "kind": approval.get("kind"), "comment": approval.get("note"),
                            "standing": (set(approval.get("files") or {}) == set(REQUIRED_FILES)
                                         and approval.get("accepted") == findings
                                         and approval.get("files") == normalized)})
    for decision in (decisions or {}).get("decisions", []):
        if decision.get("request_id") == identity:
            history.append({"decision": decision.get("decision"), "id": decision.get("decision_id"),
                            "at": decision.get("decided_at"), "reviewer": decision.get("reviewer"),
                            "kind": decision.get("kind"), "comment": decision.get("comment"),
                            "standing": None})
    history.sort(key=lambda item: str(item.get("at") or ""))
    standing = any(item["decision"] == "approved" and item["standing"] for item in history)
    last_no = next((item for item in reversed(history)
                    if item["decision"] in {"rejected", "changes_requested"}), None)
    state = "failed" if status == "failed" else (
        "approved" if standing else last_no["decision"] if last_no else "review_required")
    return {
        "request_id": identity, "subject": "body_reconstruction", "check": None,
        "stage": "reconstruct", "scope": "asset", "scope_id": region_id,
        "region_id": region_id, "state": state, "result": status,
        "approvable": refusal is None, "refusal": refusal,
        "pictures_required": True, "findings": findings, "files": normalized,
        "pictures": [], "review_files": [], "approval": next(
            (entry for entry in (approvals or {}).get("approvals", [])
             if entry.get("subject") == "body_reconstruction"
             and entry.get("region_id") == region_id and entry.get("files") == normalized), None),
        "history": history, "held_back": last_no,
        "next_steps": [],
    }
