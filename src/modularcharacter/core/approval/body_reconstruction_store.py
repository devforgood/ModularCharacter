"""Persistent, hash-bound approvals for body reconstruction regions.

The record is deliberately separate from pose/segmentation approvals: a body
region is one region of one report and is bound to four concrete artifacts.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
import hashlib
import json

from modularcharacter.core.approval.body_reconstruction import (
    REQUIRED_FILES, make_body_region_approval, standing_body_region_approval,
)
from modularcharacter.core.approval.records import ApprovalError, KINDS
from modularcharacter.core.review.body_reconstruction import body_region_request
from modularcharacter.core.body_reconstruction import (
    validate_candidate_assessment, validate_geometry_validation,
)
from modularcharacter.core.jsonfile import read_json_guarded, replace_json

BODY_REGION_APPROVALS_NAME = "body-region-approvals.json"
BODY_REGION_DECISIONS_NAME = "body-region-decisions.json"
SCHEMA_VERSION = "1.0"


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def current_artifact_hashes(paths: Mapping[str, Path]) -> dict[str, str]:
    """Hash the exact report/source/candidate/topology files supplied by a caller."""
    if not isinstance(paths, Mapping) or set(paths) != set(REQUIRED_FILES):
        raise ApprovalError("Supply paths for report, source_mesh, candidate_mesh and topology.")
    result = {}
    for label, path in paths.items():
        try:
            candidate = Path(path).expanduser().resolve()
        except (TypeError, ValueError, OSError) as error:
            raise ApprovalError(f"The {label} artifact path is invalid.") from error
        if not candidate.is_file():
            raise ApprovalError(f"The {label} artifact is missing: {candidate}")
        try:
            result[label] = _digest(candidate)
        except OSError as error:
            raise ApprovalError(f"The {label} artifact cannot be read: {candidate}") from error
    return dict(sorted(result.items()))


def _document(workspace: Path, asset_id: str) -> tuple[dict[str, Any], str | None, Path]:
    path = Path(workspace).expanduser().resolve() / BODY_REGION_APPROVALS_NAME
    document, token = read_json_guarded(path)
    if document is None:
        document = {"schema_version": SCHEMA_VERSION, "asset_id": asset_id,
                    "approvals": [], "superseded": []}
    if (not isinstance(document, dict)
            or document.get("schema_version") != SCHEMA_VERSION
            or document.get("asset_id") != asset_id
            or not isinstance(document.get("approvals"), list)
            or not isinstance(document.get("superseded"), list)):
        raise ApprovalError(f"{path} is not a body-region approval record for {asset_id}.")
    records = [*document["approvals"], *document["superseded"]]
    valid_records = all(
        isinstance(entry, Mapping)
        and isinstance(entry.get("region_id"), str) and bool(entry["region_id"])
        and isinstance(entry.get("approved_at"), str)
        and isinstance(entry.get("files"), Mapping)
        and isinstance(entry.get("accepted"), list)
        for entry in records)
    active_regions = [entry["region_id"] for entry in document["approvals"]
                      if isinstance(entry, Mapping)]
    if (not valid_records or len(set(active_regions)) != len(active_regions)):
        raise ApprovalError(f"{path} has malformed or duplicate active region approvals.")
    return document, token, path


def record_body_region_approval(
    workspace: Path, report: Mapping[str, Any], region_id: str,
    artifact_paths: Mapping[str, Path], reviewer: str, approved_at: str,
    tool_version: str, *, note: str | None = None, kind: str = "human",
) -> dict[str, Any]:
    """Atomically append an approval after hashing and validating current artifacts."""
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    source = report.get("source")
    if not isinstance(source, Mapping):
        raise ApprovalError("The body report source must be an object.")
    asset_id = source.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id:
        raise ApprovalError("The body report must identify its source asset.")
    if report.get("schema_version") != "1.1" or not isinstance(report.get("regions"), list):
        raise ApprovalError("Only complete body reconstruction report schema 1.1 has geometry approvals.")
    region = next((entry for entry in report["regions"]
                   if isinstance(entry, Mapping) and entry.get("region_id") == region_id), None)
    if region is None:
        raise ApprovalError(f"Unknown body region {region_id!r}.")
    hashes = current_artifact_hashes(artifact_paths)
    try:
        stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ApprovalError("The report artifact cannot be read as JSON.") from error
    if stored_report != report:
        raise ApprovalError("The supplied report does not match the report artifact being hashed.")
    if source.get("sha256") != hashes["source_mesh"]:
        raise ApprovalError("The source_mesh hash does not match report.source.sha256.")
    approval = make_body_region_approval(region, reviewer, approved_at, tool_version,
                                         hashes, note=note, kind=kind)
    document, token, path = _document(workspace, asset_id)
    previous = [entry for entry in document["approvals"]
                if entry.get("region_id") == region_id]
    updated = {
        **document,
        "approvals": [entry for entry in document["approvals"]
                      if entry.get("region_id") != region_id] + [approval],
        "superseded": [*document["superseded"], *previous],
    }
    replace_json(path, updated, token)
    return approval


def standing_body_region_approvals(
    workspace: Path, report: Mapping[str, Any], artifact_paths: Mapping[str, Path],
) -> dict[str, dict[str, Any]]:
    """Return only approvals still bound to the current report and all its artifacts."""
    source = report.get("source")
    if not isinstance(source, Mapping):
        return {}
    asset_id = source.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id:
        return {}
    try:
        hashes = current_artifact_hashes(artifact_paths)
        stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    except (ApprovalError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        return {}
    if stored_report != report or (report.get("source") or {}).get("sha256") != hashes["source_mesh"]:
        return {}
    try:
        document, _, _ = _document(workspace, asset_id)
        decisions, _, _ = _decisions(workspace, asset_id)
    except (ApprovalError, json.JSONDecodeError, OSError, ValueError, KeyError, TypeError):
        return {}
    standing = {}
    for region in report.get("regions", []):
        region_id = region.get("region_id")
        approval = next((entry for entry in document["approvals"]
                         if entry.get("region_id") == region_id), None)
        if approval and standing_body_region_approval(approval, region, hashes):
            request = body_region_request(report, region_id, hashes,
                                          approvals=document, decisions=decisions)
            if request.get("state") == "approved":
                standing[region_id] = dict(approval)
    return standing


def body_region_export_blockers(
    workspace: Path, report: Mapping[str, Any], artifact_paths: Mapping[str, Path],
) -> list[str]:
    """Require complete candidate coverage and standing approval for review geometry."""
    waiting, closed = body_region_open_items(workspace, report, artifact_paths)
    return closed + waiting


def body_region_open_items(
    workspace: Path, report: Mapping[str, Any], artifact_paths: Mapping[str, Path],
) -> tuple[list[str], list[str]]:
    """What stands between a report and an export: what a person can approve and has
    not, and what no approval can release."""
    waiting: list[str] = []
    closed: list[str] = []
    source = report.get("source")
    regions = report.get("regions")
    if (not isinstance(source, Mapping)
            or report.get("schema_version") != "1.1"
            or not isinstance(source.get("asset_id"), str) or not source.get("asset_id")
            or not isinstance(regions, list) or not regions
            or any(not isinstance(region, Mapping) for region in regions)):
        return [], ["body reconstruction report is not a complete schema 1.1 report"]
    region_ids = [region.get("region_id") for region in regions]
    if (any(not isinstance(region_id, str) or not region_id for region_id in region_ids)
            or len(set(region_ids)) != len(region_ids)):
        return [], ["body reconstruction report has missing or duplicate region IDs"]
    try:
        hashes = current_artifact_hashes(artifact_paths)
        stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    except (ApprovalError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        return [], ["body reconstruction report or one of its four bound artifacts is missing or unreadable"]
    if stored_report != report or source.get("sha256") != hashes["source_mesh"]:
        return [], ["body reconstruction report or source mesh hash does not match its artifact binding"]
    standing = standing_body_region_approvals(workspace, report, artifact_paths)
    for region in regions:
        region_id = str(region.get("region_id", "<unknown>"))
        candidate_assessment = region.get("candidate_assessment")
        try:
            candidate_result = validate_candidate_assessment(
                region, candidate_assessment, hashes["candidate_mesh"]
            )
        except (TypeError, ValueError):
            closed.append(
                f"{region_id}: candidate mesh lacks a valid hash-bound anatomical coverage assessment"
            )
        else:
            if candidate_result["status"] not in {"complete", "intentionally_internal"}:
                closed.append(
                    f"{region_id}: candidate mesh assessment is {candidate_result['status']!r}; "
                    "reconstruction coverage is not complete"
                )
        validation = region.get("geometry_validation")
        status = validation.get("status") if isinstance(validation, Mapping) else None
        if status == "failed":
            closed.append(f"{region_id}: geometry validation failed and cannot be approved")
            continue
        try:
            validate_geometry_validation(validation)
        except (TypeError, ValueError) as error:
            closed.append(f"{region_id}: geometry validation is missing or unusable ({error})")
            continue
        if status == "needs_review" and region_id not in standing:
            waiting.append(f"{region_id}: needs a standing hash-bound body-region approval")
    return waiting, closed


def _decisions(workspace: Path, asset_id: str) -> tuple[dict[str, Any], str | None, Path]:
    path = Path(workspace).expanduser().resolve() / BODY_REGION_DECISIONS_NAME
    document, token = read_json_guarded(path)
    if document is None:
        document = {"schema_version": SCHEMA_VERSION, "asset_id": asset_id, "decisions": []}
    if (not isinstance(document, dict)
            or document.get("schema_version") != SCHEMA_VERSION
            or document.get("asset_id") != asset_id
            or not isinstance(document.get("decisions"), list)
            or any(not isinstance(item, Mapping)
                   or not isinstance(item.get("request_id"), str)
                   or not isinstance(item.get("region_id"), str)
                   or not isinstance(item.get("decided_at"), str)
                   or not isinstance(item.get("findings"), list)
                   or not isinstance(item.get("files"), Mapping)
                   or item.get("decision") not in {"rejected", "changes_requested"}
                   for item in document["decisions"])):
        raise ApprovalError(f"{path} is not a body-region decision record for {asset_id}.")
    return document, token, path


def list_body_region_reviews(
    workspace: Path, report: Mapping[str, Any], artifact_paths: Mapping[str, Path],
) -> list[dict[str, Any]]:
    """List region review requests using current hashes and persisted history."""
    source = report.get("source")
    if not isinstance(source, Mapping):
        raise ApprovalError("The body report source must be an object.")
    asset_id = source.get("asset_id")
    if (report.get("schema_version") != "1.1" or not isinstance(asset_id, str)
            or not asset_id or not isinstance(report.get("regions"), list)):
        raise ApprovalError("A schema 1.1 body report with a source asset and regions is required.")
    hashes = current_artifact_hashes(artifact_paths)
    stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    if stored_report != report or source.get("sha256") != hashes["source_mesh"]:
        raise ApprovalError("The report or source mesh no longer matches its artifact binding.")
    approvals, _, _ = _document(workspace, asset_id)
    decisions, _, _ = _decisions(workspace, asset_id)
    requests = []
    for region in report["regions"]:
        if not isinstance(region, Mapping):
            raise ApprovalError("Every body report region must be an object.")
        validation = region.get("geometry_validation")
        if not isinstance(validation, Mapping):
            continue
        if validation.get("status") not in {"needs_review", "failed"}:
            continue
        region_id = region.get("region_id")
        if not isinstance(region_id, str) or not region_id:
            raise ApprovalError("Every geometry-reviewed region needs a region_id.")
        try:
            requests.append(body_region_request(report, region_id, hashes,
                                                approvals=approvals, decisions=decisions))
        except (ValueError, KeyError, TypeError) as error:
            raise ApprovalError(str(error)) from error
    return requests


def decide_body_region_review(
    workspace: Path, report: Mapping[str, Any], region_id: str,
    artifact_paths: Mapping[str, Path], request_identity: str, decision: str,
    reviewer: str, decided_at: str, tool_version: str, *,
    comment: str | None = None, kind: str = "human",
) -> dict[str, Any]:
    """Record an approval or a non-approval only for the current exact request."""
    if decision not in {"approve", "reject", "request-changes"}:
        raise ApprovalError("Decision must be approve, reject or request-changes.")
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    reviewer = reviewer.strip() if isinstance(reviewer, str) else ""
    if not reviewer:
        raise ApprovalError("A body-region decision names the reviewer.")
    hashes = current_artifact_hashes(artifact_paths)
    stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    if stored_report != report:
        raise ApprovalError("The report changed; list body-region reviews again.")
    source = report.get("source")
    if not isinstance(source, Mapping):
        raise ApprovalError("The body report source must be an object.")
    asset_id = source.get("asset_id")
    if not isinstance(asset_id, str) or source.get("sha256") != hashes["source_mesh"]:
        raise ApprovalError("The source asset or source mesh binding is invalid.")
    approvals, _, _ = _document(workspace, asset_id)
    decisions, token, path = _decisions(workspace, asset_id)
    try:
        request = body_region_request(report, region_id, hashes,
                                      approvals=approvals, decisions=decisions)
    except ValueError as error:
        raise ApprovalError(str(error)) from error
    if request["request_id"] != request_identity:
        raise ApprovalError("This body-region request is stale; list reviews again.")
    if not request["approvable"]:
        raise ApprovalError(str(request["refusal"] or "This body region cannot be approved."))
    if decision == "approve":
        approval = record_body_region_approval(
            workspace, report, region_id, artifact_paths, reviewer, decided_at,
            tool_version, note=comment, kind=kind)
        return {"status": "recorded", "decision": "approved", "request_id": request_identity,
                "record": approval}
    comment = comment.strip() if isinstance(comment, str) else ""
    if not comment:
        raise ApprovalError("A rejection or request for changes must explain why.")
    answer = "rejected" if decision == "reject" else "changes_requested"
    key = "|".join([request_identity, answer, reviewer, decided_at, kind, comment])
    record = {
        "decision_id": "body-decision-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        "request_id": request_identity, "subject": "body_reconstruction",
        "region_id": region_id, "decision": answer, "kind": kind, "reviewer": reviewer,
        "comment": comment, "decided_at": decided_at, "tool": {
            "name": "modularcharacter", "version": tool_version},
        "findings": list(request["findings"]), "files": dict(request["files"]),
    }
    replace_json(path, {**decisions, "decisions": [*decisions["decisions"], record]}, token)
    return {"status": "recorded", "decision": answer, "request_id": request_identity,
            "record": record}
