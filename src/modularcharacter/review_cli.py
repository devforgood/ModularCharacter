"""`python -m modularcharacter reviews` and `decide`: what waits for a person in a
run, as JSON, and the recording of what they decided.

    modularcharacter reviews <run folder or run-report.json>
    modularcharacter reviews --plan <assembly-plan.json or its folder>
    modularcharacter reviews --workspace <asset workspace>
    modularcharacter reviews --steps <output root>
    modularcharacter decide <run> <request ID> --decision approve|reject|request-changes
                            --reviewer <name> [--comment <text>] [--kind ...]
                            [--reviewed <picture> ...]
    modularcharacter decide --plan <plan> <request ID> ...
    modularcharacter decide --workspace <workspace> <request ID> ...

`--plan` and `--workspace` are for work that was done a step at a time
(`extract`, `segment`, `plan`, `assemble`, `validate`) and that no run made:
the same requests, built from the same files by the same code, with no run
report between. `--steps` lists every asset workspace and plan under an output
root with where each stands.

Both are for a program to call: a screen with buttons, or an agent. `reviews`
lists the review requests of a run (docs/COMFYUI_EXTENSION.md). `decide` answers
one of them by its ID. An approval is recorded exactly as `approve` records it,
through the same code; a rejection or a request for changes is written to
`review-decisions.json` beside it and lets nothing pass. A request whose files
or findings changed has another ID, and a decision for the earlier one is
refused.

Neither command runs a stage, and neither needs Blender. After an approval the
run is given again with the same inputs, as before (`resume` does it from the
report). While the run is going (`running.json` in its folder, of a process
that lives) `reviews` says so and lists no request, and `decide` is refused:
the files a decision would be about may be about to change. Both print one
JSON object. Exit 0: done. Exit 1: `reviews` found something waiting or not
approvable, or the run going, interrupted or cancelled; `decide` was refused
(`stale_request`, `conflict`, `not_approvable`, `running`). Exit 2: the request
cannot be read as given.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modularcharacter import __version__, cli, run_cli
from modularcharacter.core import running
from modularcharacter.core.approval.body_reconstruction_store import (
    BODY_REGION_APPROVALS_NAME, BODY_REGION_DECISIONS_NAME,
    current_artifact_hashes, decide_body_region_review, list_body_region_reviews,
)
from modularcharacter.core.approval.records import (
    ApprovalError, standing_approvals, without_approval,
)
from modularcharacter.core.approval.validation import (
    VALIDATION_APPROVALS_NAME, results_of, without_validation_approval,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import ChangedSinceRead, read_json_guarded, replace_json
from modularcharacter.core.review.requests import (
    ANSWERS, GATE_REASONS, REVIEW_DECISIONS_NAME, REVIEWS_VERSION, DecisionError, gate_reviews,
    make_decision, make_request, request_id_of, run_state, step_state, validation_reviews,
    with_decision,
)
from modularcharacter.core.validation.pairs import CHECK as PAIR_CHECK, pairs_to_keep

REPORT_NAME = "run-report.json"
PICTURES_DIR = "review"
VALIDATION_PICTURES = "validation"


class Refused(Exception):
    """A decision that was understood and not recorded."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def read_document(path: Path) -> Any:
    """A JSON document that may not be there; one that cannot be read is bad input."""
    try:
        return cli.read_json(path) if path.is_file() else None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise cli.UsageError(f"{path} cannot be read: {error}") from error


def report_of(run: Path) -> tuple[dict[str, Any], Path]:
    """The report of a run and its folder, from the folder or the report's path."""
    run = run.expanduser().resolve()
    path = run / REPORT_NAME if run.is_dir() else run
    if not path.is_file():
        raise cli.UsageError(f"No run report at {path}.")
    report = read_document(path)
    if not isinstance(report, dict) or "run_id" not in report or "stages" not in report:
        raise cli.UsageError(f"Not a run report: {path}")
    return report, path.parent


def pictures_in(folder: Path, wanted) -> list[dict[str, Any]]:
    """The sheets in a folder of review pictures whose name `wanted` takes, with
    their place, their hash and the hash of the file each was drawn of."""
    found = []
    for path in sorted(folder.glob("*.png")) if folder.is_dir() else []:
        if path.stem.endswith(("_front", "_side", "_back")) or not wanted(path.stem):
            continue        # one view of a sheet that is listed whole
        [picture] = cli.reviewed_pictures([path])
        found.append({**picture, "path": str(path)})
    return found


def gate_request(root: Path, run_dir: Path, report: dict[str, Any], subject: str,
                 asset_id: str) -> dict[str, Any]:
    """The request to review the pose, the segmentation or the conversion of one asset."""
    folder = root / asset_id
    review_files: list[Path] = []
    try:
        if not (folder / cli.MANIFEST_NAME).is_file():
            raise ApprovalError(f"The workspace of {asset_id} is not at {folder}.")
        findings, files, _ = cli.approval_subject(folder, subject)
        refusal = None
    except ApprovalError as error:
        findings, files, refusal = [], {}, str(error)
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        findings, files, refusal = [], {}, f"The {subject} cannot be read: {error}"
    approvals = read_document(folder / cli.APPROVALS_NAME)
    current = {name: (sha256_file(folder / name) if (folder / name).is_file() else None)
               for approval in (approvals or {}).get("approvals", [])
               for name in approval.get("files") or {}}
    if subject == "pose":
        workspaces = report.get("workspaces") or []
        stem = (f"pose_{workspaces.index(asset_id) + 1}"
                if len(workspaces) > 1 and asset_id in workspaces else "pose")
        names = (stem, f"{stem}_source", f"{stem}_converted")
        pictures = pictures_in(run_dir / PICTURES_DIR, lambda name: name in names)
        # The file a conversion marks stretched edges and crossings in lies with the asset
        # the copy was made from.
        try:
            relative = (cli.read_json(folder / cli.POSE_PROFILE_NAME).get("parameters")
                        or {}).get("review_file")
            source = (cli.read_json(folder / cli.MANIFEST_NAME).get("derived_from")
                      or {}).get("asset_id")
            review_files = [place / relative for place in
                            (folder, *([root / source] if source else []))
                            if relative and (place / relative).is_file()]
        except (OSError, AttributeError, TypeError, json.JSONDecodeError):
            pass
    elif subject == "conversion":       # drawn when it was made, and kept with it
        record = read_document(folder / cli.CONVERSION_NAME)
        record = record if isinstance(record, dict) else {}
        drawn = {Path(picture["file"]).stem: picture for picture in record.get("pictures") or []}
        pictures = [{**picture, "shows": drawn[Path(picture["name"]).stem]["shows"]}
                    for picture in pictures_in(folder / PICTURES_DIR, lambda name: name in drawn)]
        review_file = (record.get("output") or {}).get("review_file")
        review_files = ([folder / review_file]
                        if review_file and (folder / review_file).is_file() else [])
    else:
        pictures = pictures_in(run_dir / PICTURES_DIR,
                               lambda name: name.startswith("segmentation_"))
        review_files = [folder / name for name in files if not name.endswith(".json")]
    request = make_request(
        subject, asset_id, result="needs_review" if refusal is None else "failed",
        findings=findings, files=files, refusal=refusal, pictures=pictures,
        review_files=[str(path) for path in review_files],
        standing=standing_approvals(approvals, current).get(subject),
        approvals=approvals, decisions=read_document(folder / REVIEW_DECISIONS_NAME))
    return {**request, "records": str(folder)}


def validation_requests(plan_path: Path, plan: dict[str, Any], run_dir: Path
                        ) -> list[dict[str, Any]]:
    """The requests to review the checks of a plan's validation that did not pass."""
    validation = plan.get("validation") or {}
    if "result" not in validation:
        return []
    folder = plan_path.parent
    files = {name: digest for name, digest in cli.reviewed_files(folder, plan).items()
             if digest}
    same_file = files.get(plan["output"]["path"]) == plan["output"].get("sha256")
    approvals = read_document(folder / VALIDATION_APPROVALS_NAME)
    decisions = read_document(folder / REVIEW_DECISIONS_NAME)
    standing = cli.validation_approvals(plan_path, plan)
    marked = {review["check"]: folder / review["file"]
              for review in validation.get("review_files", [])}
    requests = []
    for check, result, refusal in validation_reviews(validation):
        if refusal is None and plan.get("status") != "assembled":
            refusal = "Only an assembled plan that `validate` sent to review can be approved."
        if refusal is None and not same_file:
            refusal = ("The assembled file is missing or not the one the plan describes; "
                       "assemble and validate again.")
        names = ("assembled", check, f"{check}_detail")
        request = make_request(
            "validation", plan["assembly_id"], check=check, result=result,
            findings=(validation.get("findings") or {}).get(check) or [], files=files,
            refusal=refusal,
            pictures=pictures_in(run_dir / PICTURES_DIR / VALIDATION_PICTURES,
                                 lambda name, names=names: name in names),
            review_files=[str(marked[check])] if check in marked and marked[check].is_file()
            else [],
            standing=standing.get(check), approvals=approvals, decisions=decisions)
        crossings = (pairs_to_keep(plan)[0] if check == PAIR_CHECK and refusal is None
                     and cli.pairs_folder(plan_path) else [])
        requests.append({**request, "records": str(folder), "plan": str(plan_path),
                         # What an approval can keep for other assemblies, if asked to.
                         "pairs_to_keep": [{"a": pair["a"], "b": pair["b"]}
                                           for pair in crossings]})
    return requests


def plan_as_reported(report: dict[str, Any], root: Path) -> tuple[Path | None, str | None]:
    """Where the plan of a run is and the hash the report last gave it."""
    if not report.get("plan"):
        return None, None
    path = Path(report["plan"])
    path = path if path.is_absolute() else root / path
    recorded = None
    for stage in report.get("stages") or []:
        for output in stage.get("outputs") or []:
            if output.get("path") == report["plan"] and output.get("sha256"):
                recorded = output["sha256"]
    return path, recorded


class BodyEvidenceChanged(cli.UsageError):
    """The files a plan's body reconstruction binding names are not the ones it was made with."""


def body_region_requests(plan_path: Path, plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The body-region requests explicitly bound by an assembly plan, if any."""
    binding = plan.get("body_reconstruction")
    if binding is None:
        return []
    if not isinstance(binding, Mapping) or not isinstance(binding.get("artifacts"), Mapping):
        raise cli.UsageError("Plan body_reconstruction must name workspace, report and artifacts.")
    if not binding.get("workspace") or not binding.get("report"):
        raise cli.UsageError("Plan body_reconstruction must name workspace and report.")
    root = plan_path.parent

    def resolve(value: Any) -> Path:
        try:
            path = Path(value).expanduser()
            return path.resolve() if path.is_absolute() else (root / path).resolve()
        except (TypeError, ValueError, OSError) as error:
            raise cli.UsageError("Plan body_reconstruction contains an invalid path.") from error

    report_path = resolve(binding["report"])
    workspace = resolve(binding["workspace"])
    artifacts = {key: resolve(value) for key, value in binding["artifacts"].items()}
    if set(artifacts) != {"report", "source_mesh", "candidate_mesh", "topology"}:
        raise cli.UsageError("Plan body_reconstruction must bind report, source_mesh, candidate_mesh and topology.")
    expected_hashes = binding.get("hashes")
    if not isinstance(expected_hashes, Mapping) or set(expected_hashes) != set(artifacts):
        raise cli.UsageError("Plan body_reconstruction must pin hashes for all four artifacts.")
    try:
        if current_artifact_hashes(artifacts) != expected_hashes:
            raise ApprovalError("Body reconstruction artifacts changed after this run was planned.")
    except ApprovalError as error:
        raise BodyEvidenceChanged(f"Body-region review evidence is stale: {error}") from error
    if artifacts["report"] != report_path or not report_path.is_file():
        raise cli.UsageError("Plan body_reconstruction report path is missing or inconsistent.")
    try:
        report = cli.read_json(report_path)
        if not isinstance(report, Mapping):
            raise ApprovalError("The body reconstruction report must be a JSON object.")
        source = report.get("source")
        if not isinstance(source, Mapping):
            raise ApprovalError("The body reconstruction report source must be an object.")
        asset_id = source.get("asset_id")
        if binding.get("asset_id") != asset_id:
            raise ApprovalError("Body reconstruction binding asset_id does not match its report.")
        planned_assets = {part.get("source_asset_id") for part in plan.get("parts", [])
                          if isinstance(part, dict)}
        if asset_id not in planned_assets:
            raise ApprovalError("Body reconstruction report asset is not among the planned source assets.")
        requests = list_body_region_reviews(workspace, report, artifacts)
    except (OSError, json.JSONDecodeError, ApprovalError, ValueError) as error:
        raise cli.UsageError(f"Body-region review data cannot be read: {error}") from error
    for request in requests:
        request["records"] = str(workspace)
        request["body_report"] = str(report_path)
        request["body_artifacts"] = {key: str(value) for key, value in artifacts.items()}
        request["review_files"] = [str(artifacts["candidate_mesh"])]
    return requests


def list_reviews(run: Path) -> dict[str, Any]:
    """What waits for a person in a run: its review requests, and where it stands.

    Read from the files as they are now, not from what the report said: the
    report tells which plan and which assets, the plan and the workspaces tell
    the rest. When the plan is no longer the one the report describes, the report
    is stale and no request is given."""
    run = run.expanduser().resolve()
    seen = running.look(run if run.is_dir() else run.parent)
    if seen is not None and not (run / REPORT_NAME if run.is_dir() else run).is_file():
        # The first run of these inputs has not ended: there is a marker and no report.
        going = seen["alive"] is not False
        folder = Path(seen["marker"]).parent
        again = run_cli.resume_command(folder) if running.given_to(folder) else None
        return {
            "reviews_version": REVIEWS_VERSION, "scope": "run", "scope_id": seen["run_id"],
            "run_id": seen["run_id"], "report": None,
            "run_status": None, "stopped_at": None,
            "state": "running" if going else "interrupted", "stale": None, "running": seen,
            "resume_command": again, "finished_at": None, "stages": None,
            "stop_request": None, "validation": None,
            "next_steps": [running.refusal(seen) if going else INTERRUPTED + " It left no "
                           "report. " + (f"Run again: {again}" if again else
                                                         "Give the `run` command again.")],
            "requests": []}
    report, run_dir = report_of(run)
    root = run_dir.parent.parent
    plan_path, recorded = plan_as_reported(report, root)
    listing: dict[str, Any] = {
        "reviews_version": REVIEWS_VERSION, "scope": "run", "scope_id": report["run_id"],
        "run_id": report["run_id"],
        "report": str(run_dir / REPORT_NAME), "run_status": report.get("status"),
        "stopped_at": report.get("stopped_at"), "state": None, "stale": None,
        "running": seen,
        "resume_command": run_cli.resume_command(run_dir) if run_cli.resumable(report)
        else None,
        "next_steps": list(report.get("next_steps") or []), "requests": [],
        # As the report on disk has them: while a run is going, of the run before.
        "finished_at": report.get("finished_at"), "stages": stages_of(report),
        "stop_request": report.get("stop_request"), "validation": None}
    if seen is not None and seen["alive"] is not False:
        # Nothing is read of files a run may be writing, and nothing is asked.
        listing["state"] = "running"
        listing["next_steps"] = [running.refusal(seen)]
        return listing
    if seen is not None:
        listing["next_steps"].insert(0, INTERRUPTED + " The report is of the run before it. "
                                     + (f"Run again: {listing['resume_command']}"
                                        if listing["resume_command"] else
                                        "Run again with the same inputs."))
    if plan_path is not None:
        if not plan_path.is_file() or sha256_file(plan_path) != recorded:
            listing["stale"] = (f"The plan {plan_path} is missing or not the one this report "
                                "describes. Run again with the same inputs.")
        else:
            plan = cli.read_json(plan_path)
            checks = plan.get("validation") or {}
            if "result" in checks:
                listing["validation"] = {"result": checks["result"],
                                         "checks": dict(sorted(results_of(checks).items()))}
            try:
                bodies = body_region_requests(plan_path, plan)
            except BodyEvidenceChanged as changed:
                # The run is of evidence that is gone: a new run has to be given.
                listing["stale"] = (f"{changed} Give `run` again with the body reconstruction "
                                    "as it is now; that is another run.")
                listing["validation"] = None
            else:
                listing["requests"] = [
                    *(gate_request(root, run_dir, report, subject, asset)
                      for subject, asset in gate_reviews(plan)),
                    *validation_requests(plan_path, plan, run_dir), *bodies]
    listing["state"] = ("interrupted" if seen is not None else
                        "stale" if listing["stale"] else
                        run_state(str(report.get("status")), listing["requests"]))
    return listing


# --- a plan or an asset workspace by itself, without a run -----------------------------------

def _by_itself(scope: str, scope_id: str) -> dict[str, Any]:
    """The listing of something that is not a run, with the fields a run's has."""
    return {"reviews_version": REVIEWS_VERSION, "scope": scope, "scope_id": scope_id,
            "run_id": None, "report": None, "run_status": None, "stopped_at": None,
            "state": None, "stale": None, "running": None, "resume_command": None,
            "next_steps": [], "requests": [], "finished_at": None, "stages": None,
            "stop_request": None, "validation": None}


def plan_file(plan: Path) -> Path:
    plan = plan.expanduser().resolve()
    return plan / cli.PLAN_NAME if plan.is_dir() else plan


def list_plan_reviews(plan: Path) -> dict[str, Any]:
    """What waits for a person in an assembly plan as it is now, when no run
    report stands between: the reviews its gate turns on and the checks its
    validation sent to review, as `list_reviews` builds them for a run's plan.

    The pictures are those in `review/` beside the plan (`validate
    --review-pictures` draws them there); a run's pictures are with the run.
    `plan` says how far the work is; `state` only what it asks of a person."""
    plan_path = plan_file(plan)
    if not plan_path.is_file():
        raise cli.UsageError(f"No assembly plan at {plan_path}.")
    plan_data = read_document(plan_path)
    if not isinstance(plan_data, dict) or "assembly_id" not in plan_data \
            or not isinstance(plan_data.get("parts"), list):
        raise cli.UsageError(f"Not an assembly plan: {plan_path}")
    folder, root = plan_path.parent, plan_path.parent.parent.parent
    listing = _by_itself("plan", plan_data["assembly_id"])
    checks = plan_data.get("validation") or {}
    if "result" in checks:
        listing["validation"] = {"result": checks["result"],
                                 "checks": dict(sorted(results_of(checks).items()))}
    try:
        # A plan a run bound a body reconstruction to carries it wherever it is read.
        bodies = body_region_requests(plan_path, plan_data)
    except BodyEvidenceChanged as changed:
        bodies = None
        listing["stale"] = (f"{changed} The plan is bound to evidence that is gone; give "
                            "`run` again with the body reconstruction as it is now.")
        listing["validation"] = None
    else:
        listing["requests"] = [
            *(gate_request(root, folder, {}, subject, asset)
              for subject, asset in gate_reviews(plan_data)),
            *validation_requests(plan_path, plan_data, folder), *bodies]
    rejected = [{"part_id": entry.get("part_id"),
                 "reason_codes": list(entry.get("reason_codes") or [])}
                for entry in plan_data["parts"] if not entry.get("accepted")]
    codes = {code for entry in rejected for code in entry["reason_codes"]}
    status = plan_data.get("status")
    # What no approval can answer: a part rejected for another reason than a
    # review, an assembly that failed, a validation that failed.
    hard = (status not in ("planned", "rejected", "assembled", "validated")
            or bool(rejected and not codes <= set(GATE_REASONS))
            or (status == "rejected" and not rejected)
            or checks.get("result") == "failed")
    listing["state"] = "stale" if bodies is None else step_state(hard, listing["requests"])
    exported = plan_data.get("export") if isinstance(plan_data.get("export"), dict) else None
    listing["plan"] = {
        "path": str(plan_path), "sha256": sha256_file(plan_path),
        "assembly_id": plan_data["assembly_id"], "status": status,
        "policy": plan_data.get("policy"),
        "part_count": len(plan_data["parts"]), "accepted": len(plan_data["parts"]) - len(rejected),
        "rejected": rejected,
        "assets": sorted({str(entry["source_asset_id"]) for entry in plan_data["parts"]
                          if entry.get("source_asset_id")}),
        "output": plan_data.get("output"), "error": plan_data.get("error"),
        "export": {"manifest": str(folder / str(exported.get("manifest"))),
                   "sha256": exported.get("sha256"),
                   "validated": exported.get("validated") is True} if exported else None}
    if status == "rejected" and listing["state"] == "approved":
        listing["next_steps"] = ["Every review the gate asked for is approved; give `plan` "
                                 "again and the parts are accepted on those approvals."]
    return listing


def workspace_folder(workspace: Path) -> Path:
    folder = cli.asset_folder(workspace)
    if not (folder / cli.MANIFEST_NAME).is_file():
        raise cli.UsageError(f"Not a job workspace (no {cli.MANIFEST_NAME}): {folder}")
    return folder


def list_workspace_reviews(workspace: Path) -> dict[str, Any]:
    """What waits for a person in an asset workspace as it is now: the pose of an
    asset whose parts were extracted there, its segmentation, and the conversion
    that made it, each when it did not simply pass. These are the reviews the gate of a plan would turn on
    for its parts, asked before there is a plan. `workspace` says what is there."""
    folder = workspace_folder(workspace)
    manifest = read_document(folder / cli.MANIFEST_NAME)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("asset_id"), str):
        raise cli.UsageError(f"Not a job workspace: {folder}")
    stages = manifest.get("stages") if isinstance(manifest.get("stages"), dict) else {}
    extraction = stages.get("extraction") if isinstance(stages.get("extraction"), dict) else None
    pose = read_document(folder / cli.POSE_PROFILE_NAME)
    pose = pose if isinstance(pose, dict) else None
    report_path = folder / "segmentation" / cli.SEGMENTATION_REPORT_NAME
    report = read_document(report_path)
    report = report if isinstance(report, dict) else None
    extracted = (extraction or {}).get("status") == "completed"
    listing = _by_itself("workspace", manifest["asset_id"])
    asked = []
    if pose is not None and pose.get("status") != "passed" and (extracted or report):
        asked.append("pose")
    if report is not None and report.get("status") != "completed":
        asked.append("segmentation")
    conversion = read_document(folder / cli.CONVERSION_NAME)
    conversion = conversion if isinstance(conversion, dict) else None
    if conversion is not None:      # one never passes by itself
        asked.append("conversion")
    listing["requests"] = [gate_request(folder.parent, folder, {}, subject, folder.name)
                           for subject in asked]
    listing["state"] = step_state((extraction or {}).get("status") == "failed",
                                  listing["requests"])
    derived = manifest.get("derived_from") if isinstance(manifest.get("derived_from"), dict) \
        else None
    derived_file = (folder.parent / str(derived.get("asset_id")) / cli.DERIVED_DIR
                    / f"{manifest['asset_id']}.blend") if derived else None
    separation = (report or {}).get("separation") or {}
    vote = ((report or {}).get("evidence") or {}).get("shell_vote") or None
    listing["workspace"] = {
        "path": str(folder), "asset_id": manifest["asset_id"],
        "manifest_sha256": sha256_file(folder / cli.MANIFEST_NAME),
        "source": manifest.get("source"), "derived_from": derived,
        "derived_file": str(derived_file) if derived_file and derived_file.is_file() else None,
        "extraction": {key: extraction.get(key) for key in (
            "status", "mode", "part_count", "rig_status", "error")} if extraction else None,
        "pose": {key: pose.get(key) for key in (
            "status", "source_pose", "result_pose", "target_pose", "rig_status",
            "normalization_method", "warnings")} if pose else None,
        "segmentation": {
            "status": report.get("status"), "report": str(report_path),
            "report_sha256": sha256_file(report_path),
            "separation": separation.get("status"),
            "parts": [{"label": part.get("label"), "polygon_count": part.get("polygon_count")}
                      for part in separation.get("parts") or []],
            "review_reasons": [str(reason) for reason in report.get("review_reasons") or []],
            "source_sha256": (report.get("source") or {}).get("sha256"),
            "label_kind": run_cli.labels_of(report)[0],
            "labels_sha256": run_cli.labels_of(report)[1],
            # Whether `run` would keep it: made by this version of the same file and
            # labels, and its parts still the files it wrote.
            "stands": _segmentation_stands(report_path.parent, report),
            "shells": {"count": vote.get("shell_count"),
                       "decided": (vote.get("shells_by_outcome") or {}).get("decided", 0),
                       "voted_labels": str(report_path.parent / run_cli.VOTED_LABELS)}
            if isinstance(vote, dict) else None} if report else None,
        "conversion": {
            "status": conversion.get("status"), "conversion_id": conversion.get("conversion_id"),
            "source": conversion.get("source"), "body": (conversion.get("target") or {}).get("body"),
            "scale": (conversion.get("scale") or {}).get("factor"),
            "comparison": conversion.get("comparison")} if conversion else None}
    return listing


def _segmentation_stands(folder: Path, report: dict[str, Any]) -> bool:
    kind, labels = run_cli.labels_of(report)
    try:
        return bool(kind and labels) and run_cli.segmented_before(
            folder, str((report.get("source") or {}).get("sha256")), kind, labels) is not None
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return False


def list_steps(root: Path) -> dict[str, Any]:
    """Every asset workspace and every assembly plan under an output root, the
    one changed last first, each with where it stands: what `reviews
    --workspace` and `reviews --plan` say of it, in one line. One that cannot
    be read is listed with why."""
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise cli.UsageError(f"Not a folder: {root}")
    found: list[tuple[str, Path, Path]] = [
        ("workspace", folder, folder / cli.MANIFEST_NAME) for folder in sorted(root.iterdir())
        if (folder / cli.MANIFEST_NAME).is_file()]
    assemblies = root / cli.ASSEMBLIES_DIR
    found += [("plan", folder, folder / cli.PLAN_NAME)
              for folder in (sorted(assemblies.iterdir()) if assemblies.is_dir() else [])
              if (folder / cli.PLAN_NAME).is_file()]
    items = []
    for kind, folder, file in found:
        item: dict[str, Any] = {
            "kind": kind, "id": folder.name, "state": "unreadable", "status": None,
            "requests": 0, "waiting": 0, "problem": None,
            "modified": datetime.fromtimestamp(
                file.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
        try:
            listing = (list_plan_reviews(file) if kind == "plan"
                       else list_workspace_reviews(folder))
            item.update(
                state=listing["state"], requests=len(listing["requests"]),
                waiting=sum(1 for request in listing["requests"]
                            if request["state"] == "review_required"),
                status=listing["plan"]["status"] if kind == "plan"
                else (listing["workspace"]["extraction"] or listing["workspace"]["conversion"]
                      or {}).get("status"))
        except (cli.UsageError, OSError, KeyError, TypeError, AttributeError,
                json.JSONDecodeError) as error:
            item["problem"] = f"{type(error).__name__}: {error}"
        items.append(item)
    items.sort(key=lambda item: item["modified"], reverse=True)
    return {"reviews_version": REVIEWS_VERSION, "scope": "steps", "root": str(root),
            "items": items}


def listing_of(run: Path | None, plan: Path | None = None, workspace: Path | None = None
               ) -> dict[str, Any]:
    """The listing of what was named: a run, a plan, or an asset workspace."""
    if sum(given is not None for given in (run, plan, workspace)) != 1:
        raise cli.UsageError("Name one thing: a run, or --plan, or --workspace.")
    if plan is not None:
        return list_plan_reviews(plan)
    if workspace is not None:
        return list_workspace_reviews(workspace)
    return list_reviews(run)


def stages_of(report: dict[str, Any]) -> list[dict[str, Any]]:
    """The stages of a report as a screen shows them: status, time and findings,
    without the files each wrote."""
    return [{"stage": stage.get("stage"), "status": stage.get("status"),
             "started_at": stage.get("started_at"), "seconds": stage.get("seconds"),
             "findings": [str(finding) for finding in stage.get("findings") or []]}
            for stage in report.get("stages") or [] if isinstance(stage, dict)]


INTERRUPTED = ("A run of these inputs ended without finishing (its process is gone and its "
               "marker is still there): it was killed, or it crashed.")


def withdraw_standing(request: dict[str, Any]) -> str | None:
    """Take back the approval of a request that stands, so that a later "no" is
    not outvoted by an earlier "yes". Returns its ID, None when there was none."""
    if request["approval"] is None:
        return None
    folder, validation = Path(request["records"]), request["subject"] == "validation"
    path = folder / (VALIDATION_APPROVALS_NAME if validation else cli.APPROVALS_NAME)
    document, token = read_json_guarded(path)
    mine = [approval for approval in (document or {}).get("approvals", [])
            if approval.get("approval_id") == request["approval"]["approval_id"]
            and request_id_of(approval, request["scope_id"]) == request["request_id"]]
    if not mine:
        raise Refused("conflict", f"{path} was changed by somebody else since it was read; "
                                  "nothing was written. List the requests again.")
    if validation:      # what was kept for other assemblies ends with it, and before it
        cli.end_pairs(cli.pairs_folder(Path(request["plan"])),
                      cli.approval_ids(document, request["check"]))
    replace_json(path, without_validation_approval(document, request["check"]) if validation
                 else without_approval(document, request["subject"]), token)
    return mine[0]["approval_id"]


def decide(run: Path | None, identity: str, answer: str, reviewer: str | None,
           comment: str | None = None, kind: str = "human",
           reviewed: Sequence[Path] = (), *, plan: Path | None = None,
           workspace: Path | None = None, keep_pairs: bool = False) -> dict[str, Any]:
    """Record what a person decided about one review request of a run, or of a
    plan or an asset workspace that is looked at by itself (`plan`, `workspace`).
    With `keep_pairs`, an approval of crossings keeps those the request lists in
    `pairs_to_keep` for other assemblies of the same files.

    `answer` is `approve`, `reject` or `request-changes`. Raises `Refused` when
    the request is not (or no longer) there, cannot be approved by anybody, or
    the records changed under the decision; `cli.UsageError` when the decision
    cannot be recorded as given."""
    if answer not in ANSWERS:
        raise cli.UsageError(f"Unknown decision {answer!r}; one of {', '.join(ANSWERS)}.")
    if not (reviewer or "").strip():
        raise cli.UsageError("Say who reviewed it with --reviewer.")
    listing = listing_of(run, plan, workspace)
    if listing["state"] == "running":
        raise Refused("running", "Nothing is decided while the run is going: the files a "
                                 "decision would be about may be about to change. "
                                 + listing["next_steps"][0])
    if listing["stale"]:
        raise Refused("stale_request", listing["stale"])
    request = next((entry for entry in listing["requests"]
                    if entry["request_id"] == identity), None)
    if request is None:
        raise Refused("stale_request",
                      f"Request {identity} is not what there is to review in this run now: "
                      "the files or the findings changed since, or it never was. Nothing "
                      "was recorded; list the requests again.")
    if not request["approvable"]:
        raise Refused("not_approvable", "This result did not pass and nobody can approve "
                                        f"it: there is nothing to decide. {request['refusal']}")
    if keep_pairs and (answer != "approve" or not request.get("pairs_to_keep")):
        raise cli.UsageError("--keep-pairs goes with an approval of crossings that can be kept; "
                             "the request lists them in `pairs_to_keep`.")
    folder = Path(request["records"])
    kept: list[Path] = []
    try:
        if request["subject"] == "body_reconstruction":
            body_report = cli.read_json(Path(request["body_report"]))
            body_artifacts = {key: Path(value)
                              for key, value in request["body_artifacts"].items()}
            outcome = decide_body_region_review(
                folder, body_report, request["region_id"], body_artifacts, identity,
                answer, reviewer or "", cli.now(), __version__, comment=comment, kind=kind)
            record = outcome["record"]
            path = folder / (BODY_REGION_APPROVALS_NAME if answer == "approve"
                             else BODY_REGION_DECISIONS_NAME)
        elif answer == "approve":
            if request["subject"] == "validation":
                record, path, kept = cli.approve_validation(
                    Path(request["plan"]), request["check"], reviewer, comment, False, kind, reviewed,
                    request_id=identity, keep=keep_pairs)
            else:
                record, path = cli.approve(folder, request["subject"], reviewer, comment,
                                           False, kind, reviewed, request_id=identity)
        else:
            path = folder / REVIEW_DECISIONS_NAME
            document, token = read_json_guarded(path)
            # Checked before anything is written: a decision that cannot be recorded
            # takes no approval back.
            make_decision(request, ANSWERS[answer], reviewer or "", comment, cli.now(),
                          __version__, kind=kind, reviewed=cli.reviewed_pictures(reviewed))
            withdrew = withdraw_standing(request)
            record = make_decision(
                request, ANSWERS[answer], reviewer or "", comment, cli.now(), __version__,
                kind=kind, reviewed=cli.reviewed_pictures(reviewed), withdrew=withdrew)
            replace_json(path, with_decision(document, request["scope"], request["scope_id"],
                                             record), token)
    except cli.StaleRequestError as error:
        raise Refused("stale_request", str(error)) from error
    except ChangedSinceRead as error:
        raise Refused("conflict", str(error)) from error
    except (OSError, json.JSONDecodeError) as error:
        if request["subject"] == "body_reconstruction":
            raise Refused("stale_request", f"Body-region evidence changed or disappeared: {error}") from error
        raise cli.UsageError(str(error)) from error
    except (DecisionError, ApprovalError) as error:
        if request["subject"] == "body_reconstruction" and "stale" in str(error).lower():
            raise Refused("stale_request", str(error)) from error
        raise cli.UsageError(str(error)) from error
    after = listing_of(run, plan, workspace)
    if run is None:
        following = ("Give the step again: nothing here starts it."
                     if after["state"] == "approved" else None)
    else:
        following = None if after["state"] != "approved" else (
            "Run again with the same inputs" + (f": {after['resume_command']}"
                                                if after["resume_command"] else "."))
    return {"status": "recorded", "request_id": identity, "decision": ANSWERS[answer],
            "record": record, "written_to": str(path),
            "kept_pairs": [str(pair) for pair in kept], "run_state": after["state"],
            "next": following}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    lister = commands.add_parser(
        "reviews", help="print what waits for a person in a run, as JSON")
    lister.add_argument("run", type=Path, nargs="?",
                        help="the run's folder, or its run-report.json")
    lister.add_argument("--steps", type=Path, metavar="OUTPUT_ROOT",
                        help="list every asset workspace and plan under this output root "
                             "with where each stands, in place of one run")
    decider = commands.add_parser(
        "decide", help="record a decision about one review request of a run")
    decider.add_argument("run", type=Path, nargs="?",
                         help="the run's folder, or its run-report.json")
    decider.add_argument("request", help="the request's ID, as `reviews` printed it")
    for command in (lister, decider):
        command.add_argument("--plan", type=Path, metavar="PLAN",
                             help="in place of a run: an assembly plan (or its folder) that "
                                  "is looked at by itself")
        command.add_argument("--workspace", type=Path, metavar="WORKSPACE",
                             help="in place of a run: an asset workspace that is looked at "
                                  "by itself")
    decider.add_argument("--decision", required=True, choices=tuple(ANSWERS))
    decider.add_argument("--reviewer", help="who reviewed it")
    decider.add_argument(
        "--kind", choices=cli.KINDS, default="human",
        help="who stands behind the decision: a person who looked (default), a tool or "
             "agent a person let decide, or a stand-in entered while developing")
    decider.add_argument("--comment", help="what was looked at and why; needed to reject "
                                           "or to request changes")
    decider.add_argument("--keep-pairs", action="store_true",
                         help="with an approval of crossings: keep those listed in the "
                              "request's `pairs_to_keep`, so that another assembly of the same "
                              "files is not asked about them unless they are larger there")
    decider.add_argument("--reviewed", type=Path, nargs="+", default=[], metavar="PICTURE",
                         help="the pictures that were looked at; their hashes are recorded")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "reviews":
            if args.steps is not None:
                if args.run is not None or args.plan is not None or args.workspace is not None:
                    raise cli.UsageError("--steps lists an output root and takes nothing else.")
                print(json.dumps(list_steps(args.steps), indent=2, ensure_ascii=False))
                return 0
            listing = listing_of(args.run, args.plan, args.workspace)
            print(json.dumps(listing, indent=2, ensure_ascii=False))
            return 0 if listing["state"] in ("completed", "approved", "clear") else 1
        print(json.dumps(decide(args.run, args.request, args.decision, args.reviewer,
                                args.comment, args.kind, args.reviewed, plan=args.plan,
                                workspace=args.workspace, keep_pairs=args.keep_pairs),
                         indent=2, ensure_ascii=False))
        return 0
    except Refused as error:
        print(json.dumps({"status": "refused", "reason": error.reason, "message": str(error)},
                         indent=2, ensure_ascii=False))
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (cli.UsageError, FileNotFoundError, json.JSONDecodeError) as error:
        print(json.dumps({"status": "error", "reason": "bad_input", "message": str(error)},
                         indent=2, ensure_ascii=False))
        print(f"error: {error}", file=sys.stderr)
        return 2


VERSIONS_VERSION = "1.0"
# The commands a program can give and read the answer of, which `versions` names.
PROGRAM_COMMANDS = ("assemble", "body-review", "decide", "export", "extract", "inspect", "plan",
                    "pose", "resume", "reviews", "run", "stop", "validate", "versions")


def versions() -> dict[str, Any]:
    """Which pipeline this is and which version each thing it prints for a
    program has: for a program that has to know, before it relies on a field,
    whether this pipeline is new enough. Reads no file and needs no Blender."""
    return {
        "versions_version": VERSIONS_VERSION,
        "tool": {"name": "modularcharacter", "version": __version__},
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        "interfaces": {
            "reviews_version": REVIEWS_VERSION,
            "result_version": run_cli.RESULT_VERSION,
            "run_report_version": run_cli.SCHEMA_VERSION,
            "marker_version": running.MARKER_VERSION,
            "stop_version": running.STOP_VERSION,
            "step_version": cli.STEP_VERSION,
        },
        "commands": list(PROGRAM_COMMANDS),
    }


def versions_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modularcharacter versions",
        description="Print, as one JSON object, the version of the pipeline and of what "
                    "its commands print for a program.")
    parser.parse_args(argv)
    print(json.dumps(versions(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
