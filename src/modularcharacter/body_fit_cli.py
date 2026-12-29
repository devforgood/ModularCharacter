"""`python -m modularcharacter body-fit`: move the incomplete regions of a body mesh towards a
template, by landmarks a person placed.

Writes a candidate mesh and a report beside it; the source is not changed. The candidate has
moved vertices and no new ones: a surface that is missing stays missing. It is approved by
nothing here. See docs/BODY_FIT.md.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.core.body_fit import read_inputs
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json

SCHEMA_VERSION = "1.0"
FOLDER, REPORT_NAME = "body-fit", "body-fit-report.json"
CANDIDATE = "candidate.obj"
WRITTEN = (CANDIDATE, "review.blend", "topology.json")
MEASURED = ("mesh", "vertices", "registration", "regions", "geometry_validation",
            "blender_geometry", "preservation", "written_position_error",
            "unused_template_landmarks")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter body-fit", description=__doc__)
    parser.add_argument("source", type=Path, help="a file that holds the one body mesh")
    parser.add_argument("--request", type=Path, required=True,
                        help="landmarks on the mesh, neighbouring regions and limits")
    parser.add_argument("--template", type=Path, required=True, help="a body template profile")
    parser.add_argument("--assessment", type=Path, required=True,
                        help="the body reconstruction report of the source mesh")
    parser.add_argument("--output-root", type=Path, default=Path("data/output/body-fit"))
    parser.add_argument("--blender", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source = args.source.expanduser().resolve()
    files = {name: getattr(args, name).expanduser().resolve()
             for name in ("request", "template", "assessment")}
    try:
        if not source.is_file():
            raise ValueError(f"Input file not found: {source}")
        read = {name: json.loads(path.read_text(encoding="utf-8"))
                for name, path in files.items()}
        hashes = {name: sha256_file(path) for name, path in files.items()}
        source_hash = sha256_file(source)
        inputs = read_inputs(read["request"], read["template"], read["assessment"], source_hash)
        asset_id = inputs["asset_id"]
        if not isinstance(asset_id, str) or not re.fullmatch(r"\w[\w.-]*", asset_id):
            raise ValueError("The assessment's asset_id cannot name a folder.")
        blender = find_blender(args.blender)
    except (BlenderNotFoundError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    output_root = args.output_root.expanduser().resolve()
    workspace = output_root / asset_id / FOLDER
    if source.parent == workspace or any(path.parent == workspace for path in files.values()):
        print("error: an input lies in the folder the results are written to", file=sys.stderr)
        return 2
    for name in (*WRITTEN, REPORT_NAME):
        (workspace / name).unlink(missing_ok=True)  # an earlier result does not describe this run
    workspace.mkdir(parents=True, exist_ok=True)
    logs = LogFolder(workspace, blender, output_root, (source.parent, "<source>"))
    template = read["template"]
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "source": {"asset_id": asset_id, "file_name": source.name, "sha256": source_hash,
                   "unchanged": None},
        "template": {"template_id": template.get("template_id"),
                     "template_version": template.get("template_version"),
                     "asset_sha256": template["asset"]["sha256"],
                     "profile_sha256": hashes["template"]},
        "assessment": {"sha256": hashes["assessment"]},
        "request": {"sha256": hashes["request"], "limits": inputs["limits"],
                    "landmark_vertex_indices": inputs["landmark_vertex_indices"]},
        "topology_sha256": None, "candidate": None, "status": "failed",
        "review_reasons": [], "messages": [], **dict.fromkeys(MEASURED),
        "limitations": [], "files": {}}

    job, result = workspace / ".job.json", workspace / ".result.json"
    messages: list[str] = []
    try:
        write_json(job, {"source": str(source), "source_sha256": source_hash,
                         "output_dir": str(workspace), "inputs": inputs})
        run_blender_script(blender, script_path("blender_body_fit.py"),
                           ["--job", str(job), "--result", str(result)], **logs.keep("fit"))
        found = json.loads(result.read_text(encoding="utf-8"))
        measured = found.get("report") or {}
        report.update({key: measured[key] for key in (
            *MEASURED, "topology_sha256", "review_reasons", "limitations") if key in measured})
        if "failed" in found:
            messages.append(found["failed"])
        else:
            report["status"] = measured["status"]
    except (BlenderRunError, OSError, json.JSONDecodeError) as error:
        messages.append(str(error))
    finally:
        job.unlink(missing_ok=True)
        result.unlink(missing_ok=True)
    report["source"]["unchanged"] = sha256_file(source) == source_hash
    if not report["source"]["unchanged"]:
        report["status"] = "failed"
        messages.append("The source file changed during the run.")
    if report["status"] == "failed":
        for name in (CANDIDATE, "review.blend"):
            (workspace / name).unlink(missing_ok=True)
    elif (workspace / CANDIDATE).is_file():
        report["candidate"] = {"file": CANDIDATE, "sha256": sha256_file(workspace / CANDIDATE)}
    for region in report["regions"] or ():
        near = "" if region["landmark_rms_before"] is None else (
            f", landmarks {region['landmark_rms_before']:.4g} -> "
            f"{region['landmark_rms_after']:.4g} from the template")
        why = f" ({', '.join(region['held_reasons'])})" if region["held_reasons"] else ""
        messages.append(f"{region['region_id']}: {region['status']}{why}{near}")
    if report["review_reasons"]:
        messages.append("A person has to look: " + ", ".join(report["review_reasons"]))
    report["messages"] = messages
    report["files"] = {path.relative_to(workspace).as_posix(): sha256_file(path)
                       for path in [*(workspace / name for name in WRITTEN),
                                    *sorted(logs.folder.glob("*.log"))] if path.is_file()}
    write_json(workspace / REPORT_NAME, report)
    print(f"Body fit: {report['status']}")
    for message in messages:
        print(f"  {message}")
    print(f"Report: {workspace / REPORT_NAME}")
    return 0 if report["status"] in ("candidate", "no_change") else 1
