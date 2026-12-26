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
from modularcharacter.core.jsonfile import read_json_guarded, replace_json

BODY_REGION_APPROVALS_NAME = "body-region-approvals.json"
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
        candidate = Path(path).expanduser().resolve()
        if not candidate.is_file():
            raise ApprovalError(f"The {label} artifact is missing: {candidate}")
        result[label] = _digest(candidate)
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
    return document, token, path


def record_body_region_approval(
    workspace: Path, report: Mapping[str, Any], region_id: str,
    artifact_paths: Mapping[str, Path], reviewer: str, approved_at: str,
    tool_version: str, *, note: str | None = None, kind: str = "human",
) -> dict[str, Any]:
    """Atomically append an approval after hashing and validating current artifacts."""
    if kind not in KINDS:
        raise ApprovalError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    source = report.get("source") or {}
    asset_id = source.get("asset_id")
    if not isinstance(asset_id, str) or not asset_id:
        raise ApprovalError("The body report must identify its source asset.")
    if not isinstance(report.get("schema_version"), str) or report["schema_version"] != "1.1":
        raise ApprovalError("Only body reconstruction report schema 1.1 has geometry approvals.")
    region = next((entry for entry in report.get("regions", [])
                   if entry.get("region_id") == region_id), None)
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
    source = report.get("source") or {}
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
    except (ApprovalError, json.JSONDecodeError, OSError):
        return {}
    standing = {}
    for region in report.get("regions", []):
        region_id = region.get("region_id")
        approval = next((entry for entry in document["approvals"]
                         if entry.get("region_id") == region_id), None)
        if approval and standing_body_region_approval(approval, region, hashes):
            standing[region_id] = dict(approval)
    return standing


def body_region_export_blockers(
    workspace: Path, report: Mapping[str, Any], artifact_paths: Mapping[str, Path],
) -> list[str]:
    """Fail-closed export gate: failed geometry always blocks; needs_review needs approval."""
    blockers = []
    source = report.get("source") or {}
    regions = report.get("regions")
    if (report.get("schema_version") != "1.1"
            or not isinstance(source.get("asset_id"), str) or not source.get("asset_id")
            or not isinstance(regions, list) or not regions):
        return ["body reconstruction report is not a complete schema 1.1 report"]
    try:
        hashes = current_artifact_hashes(artifact_paths)
        stored_report = json.loads(Path(artifact_paths["report"]).read_text(encoding="utf-8"))
    except (ApprovalError, OSError, json.JSONDecodeError, UnicodeDecodeError):
        return ["body reconstruction report or one of its four bound artifacts is missing or unreadable"]
    if stored_report != report or source.get("sha256") != hashes["source_mesh"]:
        return ["body reconstruction report or source mesh hash does not match its artifact binding"]
    standing = standing_body_region_approvals(workspace, report, artifact_paths)
    for region in regions:
        region_id = str(region.get("region_id", "<unknown>"))
        validation = region.get("geometry_validation")
        status = validation.get("status") if isinstance(validation, Mapping) else None
        if status == "failed":
            blockers.append(f"{region_id}: geometry validation failed and cannot be approved")
        elif status == "needs_review" and region_id not in standing:
            blockers.append(f"{region_id}: needs a standing hash-bound body-region approval")
        elif status != "candidate" and status != "needs_review":
            blockers.append(f"{region_id}: geometry validation is missing or unrecognized")
    return blockers
