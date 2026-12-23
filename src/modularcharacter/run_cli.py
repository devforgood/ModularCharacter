"""`python -m modularcharacter run`: take assets from extraction to export in one command.

Runs the stages one after another, each as its own command would: `extract`
(which inspects and normalizes the pose), `plan`, `assemble`, `validate`,
`export`. It stops at the first stage that does not pass and writes one
report, `run-report.json`, that says how far it came, what every stage wrote
(with hashes) and what a person can do next.

It adds no judgement of its own and takes no shortcut: the pose requirement of
the gate and the refusal to export an unvalidated plan are always on here,
whatever the configuration file says. A result that needs review stops the
run; after `approve`, running again goes on from the approved state.
See docs/RUN.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter import cli
from modularcharacter.adapters.blender.runner import BlenderNotFoundError, BlenderRunError
from modularcharacter.config import ConfigError, PipelineConfig, load_config
from modularcharacter.core.inspection.files import sha256_file

REPORT_NAME = "run-report.json"
SCHEMA_VERSION = "1.0"
STAGES = ("extract", "plan", "assemble", "validate", "export")
# Reasons of the gate that a person's recorded approval can answer.
REVIEWABLE = {"pose_not_validated": "pose", "segmentation_needs_review": "segmentation"}


class Stopped(Exception):
    """A stage did not pass; the run ends here."""

    def __init__(self, status: str, findings: list[str], next_steps: list[str] | None = None,
                 outputs: list[Path] | None = None) -> None:
        super().__init__(findings[0] if findings else status)
        self.status, self.findings = status, findings
        self.next_steps, self.outputs = next_steps or [], outputs or []


def run_id(hashes: list[str], name: str | None, mode: str | None) -> str:
    key = "|".join(["run-v1", *hashes, name or "", mode or ""])
    return "run-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def described(paths: list[Path], root: Path) -> list[dict[str, Any]]:
    """Files a stage wrote, with their hashes, by path from the output root."""
    found = []
    for path in paths:
        path = path.resolve()
        try:
            shown = path.relative_to(root).as_posix()
        except ValueError:
            shown = str(path)
        found.append({"path": shown, "sha256": sha256_file(path) if path.is_file() else None})
    return found


# Written into a workspace after extraction, by a person or by later commands.
NOT_EXTRACTION = ("approvals.json", "segmentation/", "review/", "deformation-profile.json")


def unchanged(workspace: Path, sha256: str, settings: dict) -> dict | None:
    """The manifest of a workspace that still is what its extraction left: the same
    source, the same settings, every file as recorded. None otherwise."""
    path = workspace / cli.MANIFEST_NAME
    if not path.is_file():
        return None
    manifest = cli.read_json(path)
    if manifest.get("source", {}).get("sha256") != sha256 or manifest.get("config") != settings:
        return None
    if manifest.get("tool", {}).get("version") != __version__:
        return None
    for name, recorded in manifest.get("files", {}).items():
        if name.startswith(NOT_EXTRACTION):
            continue
        if not (workspace / name).is_file() or sha256_file(workspace / name) != recorded:
            return None
    return manifest


def extracted_before(job: cli.Job) -> tuple[Path, dict] | None:
    """The workspace an earlier, identical extraction of this source left, with its
    manifest: the source's own, or the one of the copy its pose was converted in."""
    settings = job.recorded_config()
    manifest = unchanged(job.workspace, job.sha256, settings)
    if manifest is None:
        return None
    workspace = job.workspace
    derived = manifest["stages"].get("pose_normalization", {}).get("derived_asset_id")
    if derived:
        file_hash = manifest["files"].get(
            manifest["stages"]["pose_normalization"].get("derived_file") or "")
        workspace = workspace.parent / derived
        manifest = unchanged(workspace, file_hash or "", settings)
        if manifest is None:
            return None
    if manifest["stages"].get("extraction", {}).get("status") != "completed":
        return None
    return workspace, manifest


def extract_stage(sources: list[Path], config: PipelineConfig, state: dict) -> dict:
    workspaces, outputs, findings = [], [], []
    for source in sources:
        job = cli.Job(source, config)
        before = extracted_before(job)
        if before is not None:
            # Extracting again would write the same parts under new dates, and end
            # every approval a person gave for the files as they are.
            workspace, manifest = before
            count = manifest["stages"]["extraction"]["part_count"]
            pose = manifest["stages"].get("pose_normalization", {})
            workspaces.append(workspace)
            outputs.append(workspace / cli.MANIFEST_NAME)
            findings.append(
                f"{source.name}: asset {manifest['asset_id']}, {count} parts, pose "
                f"{pose.get('result_pose')} ({pose.get('result')}); extracted before with "
                "the same settings and unchanged since, not extracted again.")
            continue
        job, records = job.extract()
        workspaces.append(job.workspace)
        outputs.append(job.workspace / cli.MANIFEST_NAME)
        findings.append(f"{source.name}: asset {job.asset_id}, {len(records)} parts, pose "
                        f"{job.pose['label']} ({job.pose['status']}).")
        if not records:
            raise Stopped("failed", [*findings, f"{source.name} has no parts to extract."],
                          outputs=outputs)
    state["workspaces"] = workspaces
    return {"findings": findings, "outputs": outputs}


def plan_stage(config: PipelineConfig, state: dict) -> dict:
    workspaces = state["workspaces"]
    result, path = cli.plan(workspaces, workspaces[0], config, None)
    state["plan"] = path
    state["approvals_used"] = result["policy"].get("approvals_used", [])
    summary = result["summary"]
    findings = [f"Plan {result['assembly_id']}: {summary['accepted']} of "
                f"{summary['part_count']} parts accepted."]
    if result["status"] == "planned":
        if state["approvals_used"]:
            findings.append("Parts were accepted on a person's approval of a reviewed result: "
                            + ", ".join(state["approvals_used"]) + ".")
        return {"findings": findings, "outputs": [path]}
    rejected = [entry for entry in result["parts"] if not entry["accepted"]]
    findings += [f"{entry['part_id']}: {', '.join(entry['reason_codes'])}" for entry in rejected]
    codes = {code for entry in rejected for code in entry["reason_codes"]}
    if codes <= set(REVIEWABLE):
        # Only reviews stand in the way. A person can look and record an approval.
        subjects = sorted({REVIEWABLE[code] for code in codes})
        assets = sorted({entry.get("source_asset_id") or "?" for entry in rejected})
        raise Stopped("needs_review", findings, [
            f"Review the {subject} of {', '.join(assets)}; if it may pass, record it with "
            f"`approve <workspace> --subject {subject} --reviewer <name>` and run again."
            for subject in subjects], [path])
    hints = []
    if "category_unknown" in codes:
        hints.append(
            "A part has no category. Give the object or material a category rule "
            "(extraction.category_rules); a mesh that holds body and clothing in one object "
            "is first divided with `segment --separate`, which this command does not run.")
    raise Stopped("failed", findings, hints, [path])


def assemble_stage(config: PipelineConfig, state: dict) -> dict:
    result, output = cli.assemble(state["plan"], config, [])
    findings = [f"{len(result['parts'])} parts on one skeleton; categories "
                f"{result['validation']['categories']}."]
    findings += result["validation"]["category_findings"]
    return {"findings": findings, "outputs": [state["plan"], output]}


def validate_stage(config: PipelineConfig, state: dict) -> dict:
    result = cli.validate(state["plan"], config)
    checks = result["validation"]
    outputs = [state["plan"], *(state["plan"].parent / review["file"]
                                for review in checks.get("review_files", []))]
    findings = [f"Validation {checks['result']}."]
    if result["status"] == "validated":
        return {"findings": findings, "outputs": outputs}
    findings += [f"{check}: {text}" for check, texts in checks["findings"].items()
                 for text in texts]
    if checks["result"] == "failed":
        raise Stopped("failed", findings, outputs=outputs)
    raise Stopped("needs_review", findings, [
        "Look at the findings" + (" and the review files" if len(outputs) > 1 else "")
        + ". A validation result cannot be approved; `export --allow-unvalidated` writes a "
        "diagnostic export that is marked as not validated."], outputs)


def export_stage(config: PipelineConfig, state: dict) -> dict:
    manifest, directory = cli.export(state["plan"], config, state["name"])
    files = [directory / "export.json", directory / manifest["combined"]["file"],
             directory / manifest["review"]["file"],
             *(directory / part["file"] for part in manifest["parts"]),
             *(directory / texture["file"] for texture in manifest["textures"])]
    return {"findings": [f"Exported {manifest['name']}: {len(manifest['parts'])} part files."],
            "outputs": files}


def run(sources: list[Path], config: PipelineConfig, name: str | None) -> tuple[dict, Path]:
    """Run the stages over `sources`; write and return the report and its path."""
    sources = [source.expanduser().resolve() for source in sources]
    for source in sources:
        if not source.is_file():
            raise cli.UsageError(f"Input not found: {source}")
    # Never relaxed here, whatever the configuration says.
    config.compatibility.require_pose_profile = True
    config.export.require_validated = True
    inputs = [{"file_name": source.name, "sha256": sha256_file(source)} for source in sources]
    root = Path(config.output_root).resolve()
    identity = run_id([entry["sha256"] for entry in inputs], name, config.extraction.mode)
    path = root / "runs" / identity / REPORT_NAME
    state: dict[str, Any] = {"name": name}
    todo: list[tuple[str, Callable[[], dict]]] = [
        ("extract", lambda: extract_stage(sources, config, state)),
        ("plan", lambda: plan_stage(config, state)),
        ("assemble", lambda: assemble_stage(config, state)),
        ("validate", lambda: validate_stage(config, state)),
        ("export", lambda: export_stage(config, state)),
    ]
    stages, status, next_steps = [], "completed", []
    for stage, action in todo:
        entry: dict[str, Any] = {"stage": stage, "status": "not_run", "findings": [],
                                 "outputs": [], "started_at": None, "seconds": None}
        stages.append(entry)
        if status != "completed":
            continue
        entry["started_at"] = cli.now()
        began = time.monotonic()
        try:
            done = action()
            entry.update(status="passed", findings=done["findings"],
                         outputs=described(done["outputs"], root))
        except Stopped as stop:
            entry.update(status=stop.status, findings=stop.findings,
                         outputs=described(stop.outputs, root))
            status, next_steps = stop.status, stop.next_steps
        except (BlenderRunError, cli.UsageError, FileNotFoundError, KeyError,
                json.JSONDecodeError) as error:
            # A stage that could not do its work. What it left is not counted as output.
            entry.update(status="failed", findings=[f"{type(error).__name__}: {error}"])
            status = "failed"
        entry["seconds"] = round(time.monotonic() - began, 3)
    report = {
        "schema_version": SCHEMA_VERSION,
        "run_id": identity,
        "status": status,
        "stopped_at": next((entry["stage"] for entry in stages
                            if entry["status"] in ("needs_review", "failed")), None),
        "tool": {"name": "modularcharacter", "version": __version__},
        "finished_at": cli.now(),
        "inputs": inputs,
        "policy": {"require_pose_profile": True, "require_validated": True,
                   "approvals_used": state.get("approvals_used", [])},
        "workspaces": [workspace.name for workspace in state.get("workspaces", [])],
        "plan": described([state["plan"]], root)[0]["path"] if state.get("plan") else None,
        "stages": stages,
        "next_steps": next_steps,
    }
    cli.write_json(path, report)
    return report, path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter run", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", type=Path, nargs="+", metavar="input",
                        help="FBX, OBJ, GLB, glTF or .blend file; the first gives the skeleton")
    parser.add_argument("--name", help="character name used in exported file and mesh names")
    parser.add_argument("--mode", choices=["objects", "materials"],
                        help="override the extraction mode")
    parser.add_argument("--config", type=Path, help="YAML configuration file")
    parser.add_argument("--output-root", type=Path, help="override output_root")
    parser.add_argument("--blender", type=Path, help="override blender.executable")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.output_root:
            config.output_root = args.output_root
        if args.blender:
            config.blender.executable = args.blender
        if args.mode:
            config.extraction.mode = args.mode
        report, path = run(args.inputs, config, args.name)
    except (ConfigError, cli.UsageError, BlenderNotFoundError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"Run {report['run_id']}: {report['status']}"
          + (f", stopped at {report['stopped_at']}" if report["stopped_at"] else "") + ".")
    for entry in report["stages"]:
        print(f"  {entry['stage']}: {entry['status']}")
        for finding in entry["findings"]:
            print(f"    {finding}")
    for step in report["next_steps"]:
        print(f"  next: {step}")
    print(f"Report: {path}")
    return 0 if report["status"] == "completed" else 1
