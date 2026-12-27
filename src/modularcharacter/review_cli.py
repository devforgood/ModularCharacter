"""`python -m modularcharacter reviews` and `decide`: what waits for a person in a
run, as JSON, and the recording of what they decided.

    modularcharacter reviews <run folder or run-report.json>
    modularcharacter decide <run> <request ID> --decision approve|reject|request-changes
                            --reviewer <name> [--comment <text>] [--kind ...]
                            [--reviewed <picture> ...]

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
    ANSWERS, REVIEW_DECISIONS_NAME, REVIEWS_VERSION, DecisionError, gate_reviews,
    make_decision, make_request, request_id_of, run_state, validation_reviews, with_decision,
)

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
    """The request to review the pose or the segmentation of one asset."""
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
        # The file a conversion marks its stretched edges in lies with the asset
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
        requests.append({**request, "records": str(folder), "plan": str(plan_path)})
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
            "reviews_version": REVIEWS_VERSION, "run_id": seen["run_id"], "report": None,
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
        "reviews_version": REVIEWS_VERSION, "run_id": report["run_id"],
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
    replace_json(path, without_validation_approval(document, request["check"]) if validation
                 else without_approval(document, request["subject"]), token)
    return mine[0]["approval_id"]


def decide(run: Path, identity: str, answer: str, reviewer: str | None,
           comment: str | None = None, kind: str = "human",
           reviewed: Sequence[Path] = ()) -> dict[str, Any]:
    """Record what a person decided about one review request of a run.

    `answer` is `approve`, `reject` or `request-changes`. Raises `Refused` when
    the request is not (or no longer) there, cannot be approved by anybody, or
    the records changed under the decision; `cli.UsageError` when the decision
    cannot be recorded as given."""
    if answer not in ANSWERS:
        raise cli.UsageError(f"Unknown decision {answer!r}; one of {', '.join(ANSWERS)}.")
    if not (reviewer or "").strip():
        raise cli.UsageError("Say who reviewed it with --reviewer.")
    listing = list_reviews(run)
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
    folder = Path(request["records"])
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
                record, path = cli.approve_validation(
                    Path(request["plan"]), request["check"], reviewer, comment, False, kind, reviewed,
                    request_id=identity)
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
    after = list_reviews(run)
    return {"status": "recorded", "request_id": identity, "decision": ANSWERS[answer],
            "record": record, "written_to": str(path), "run_state": after["state"],
            "next": None if after["state"] != "approved" else
            "Run again with the same inputs" + (f": {after['resume_command']}"
                                                if after["resume_command"] else ".")}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    lister = commands.add_parser(
        "reviews", help="print what waits for a person in a run, as JSON")
    lister.add_argument("run", type=Path, help="the run's folder, or its run-report.json")
    decider = commands.add_parser(
        "decide", help="record a decision about one review request of a run")
    decider.add_argument("run", type=Path, help="the run's folder, or its run-report.json")
    decider.add_argument("request", help="the request's ID, as `reviews` printed it")
    decider.add_argument("--decision", required=True, choices=tuple(ANSWERS))
    decider.add_argument("--reviewer", help="who reviewed it")
    decider.add_argument(
        "--kind", choices=cli.KINDS, default="human",
        help="who stands behind the decision: a person who looked (default), a tool or "
             "agent a person let decide, or a stand-in entered while developing")
    decider.add_argument("--comment", help="what was looked at and why; needed to reject "
                                           "or to request changes")
    decider.add_argument("--reviewed", type=Path, nargs="+", default=[], metavar="PICTURE",
                         help="the pictures that were looked at; their hashes are recorded")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "reviews":
            listing = list_reviews(args.run)
            print(json.dumps(listing, indent=2, ensure_ascii=False))
            return 0 if listing["state"] in ("completed", "approved") else 1
        print(json.dumps(decide(args.run, args.request, args.decision, args.reviewer,
                                args.comment, args.kind, args.reviewed),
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
PROGRAM_COMMANDS = ("body-review", "decide", "inspect", "resume", "reviews", "run", "stop", "versions")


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
