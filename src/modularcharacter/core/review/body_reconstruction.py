"""Review requests for reconstructed body regions.

The request is scoped to its source asset and uniquely identifies the region,
findings and exact artifact hashes. Missing evidence is a refusal.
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
    """Build a read-only review request for one schema 1.1 report region.

    The request uses the source asset as scope_id (the same convention as the
    other asset review requests). region_id is included in the request identity
    as its check discriminator, but is exposed separately to clients.
    """
    if report.get("schema_version") != "1.1":
        raise ValueError("body-region review requires report schema 1.1")
    source = report.get("source") or {}
    asset_id = source.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id.strip():
        raise ValueError("body report source.asset_id must be non-empty")
    if not isinstance(region_id, str) or not region_id.strip():
        raise ValueError("region_id must be a non-empty string")
    regions = report.get("regions")
    if not isinstance(regions, Sequence) or isinstance(regions, (str, bytes)):
        raise ValueError("body report regions must be a sequence")
    region_ids = [item.get("region_id") for item in regions if isinstance(item, Mapping)]
    if len(region_ids) != len(regions) or len(set(region_ids)) != len(region_ids):
        raise ValueError("body report region_id values must be present and unique")
    region = next((item for item in regions
                   if isinstance(item, Mapping) and item.get("region_id") == region_id), None)
    if region is None:
        raise ValueError(f"unknown body region {region_id!r}")
    validation = region.get("geometry_validation")
    if not isinstance(validation, Mapping):
        raise ValueError("region has no geometry validation")
    status = validation.get("status")
    if status not in {"candidate", "needs_review", "failed"}:
        raise ValueError("region has no recognized geometry validation")
    raw_findings = validation.get("review_reasons") or []
    if (not isinstance(raw_findings, Sequence) or isinstance(raw_findings, (str, bytes))
            or any(not isinstance(item, str) or not item for item in raw_findings)):
        raise ValueError("geometry review_reasons must be a sequence of non-empty strings")
    findings = sorted(set(raw_findings))
    if status == "needs_review" and not findings:
        raise ValueError("needs_review geometry validation has no review findings")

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
    if normalized.get("source_mesh") != source.get("sha256"):
        refusal = refusal or "source_mesh hash does not match report.source.sha256."
    if refusal:
        normalized = {key: value for key, value in normalized.items()
                      if isinstance(value, str) and len(value) == 64
                      and all(char in "0123456789abcdef" for char in value)}

    identity = request_id("body_reconstruction", asset_id, region_id, normalized, findings)
    events = []
    standing_approval = None
    approval_document = approvals or {}
    for approval, is_current in [*((item, True) for item in approval_document.get("approvals", [])),
                                *((item, False) for item in approval_document.get("superseded", []))]:
        if (approval.get("subject") == "body_reconstruction"
                and approval.get("region_id") == region_id):
            is_standing = (is_current and set(approval.get("files") or {}) == set(REQUIRED_FILES)
                           and approval.get("accepted") == findings
                           and approval.get("files") == normalized
                           and refusal is None)
            events.append({"decision": "approved", "id": approval.get("approval_id"),
                           "at": approval.get("approved_at"), "reviewer": approval.get("reviewer"),
                           "kind": approval.get("kind"), "comment": approval.get("note"),
                           "standing": is_standing})
            if is_standing:
                standing_approval = approval
    for decision in (decisions or {}).get("decisions", []):
        if decision.get("request_id") == identity:
            events.append({"decision": decision.get("decision"), "id": decision.get("decision_id"),
                           "at": decision.get("decided_at"), "reviewer": decision.get("reviewer"),
                           "kind": decision.get("kind"), "comment": decision.get("comment"),
                           "standing": None})
    events.sort(key=lambda item: str(item.get("at") or ""))
    last = events[-1] if events else None
    if status == "failed":
        state = "failed"
    elif last and last["decision"] == "approved" and last["standing"]:
        state = "approved"
    elif last and last["decision"] in {"rejected", "changes_requested"}:
        state = last["decision"]
    else:
        state = "review_required"
    if state != "approved":
        standing_approval = None
        if last and last["decision"] in {"rejected", "changes_requested"}:
            for event in events:
                if event["decision"] == "approved":
                    event["standing"] = False
    held = ({"decision": last["decision"], "reviewer": last.get("reviewer"),
             "at": last.get("at"), "kind": last.get("kind"), "comment": last.get("comment")}
            if last and last["decision"] in {"rejected", "changes_requested"} else None)
    return {
        "request_id": identity, "subject": "body_reconstruction", "check": None,
        "stage": "reconstruct", "scope": "asset", "scope_id": asset_id,
        "region_id": region_id, "state": state, "result": status,
        "approvable": refusal is None, "refusal": refusal,
        "pictures_required": False, "findings": findings, "files": normalized,
        "pictures": [], "review_files": [], "approval": standing_approval,
        "history": events, "held_back": held, "next_steps": [],
    }
