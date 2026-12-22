"""CLI for local Blender material inventory and profile-based PBR refinement."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.materials.profiles import (
    MaterialProfileError, load_profile, profile_path,
)
from modularcharacter.core.formats import IMPORT_EXTENSIONS


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter material")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("inspect", "refine"):
        command = commands.add_parser(action)
        command.add_argument("input", type=Path)
        command.add_argument("--output-root", type=Path, default=Path("data/output/materials"))
        command.add_argument("--blender", type=Path)
        if action == "refine":
            command.add_argument("--mode", choices=["parameters", "full"], default="parameters")
            command.add_argument("--profile", default="worn_leather")
            command.add_argument("--all-materials", action="store_true")
            command.add_argument(
                "--material", action="append", default=[], metavar="NAME",
                help="Refine this material, whatever its name suggests. May be repeated.")
    return parser


MANIFEST_SCHEMA_VERSION = "1.1"


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 done, 1 the run failed or nothing could be refined, 2 bad input."""
    args = build_parser().parse_args(argv)
    try:
        source = args.input.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Input file not found: {source}")
        if source.suffix.lower() not in IMPORT_EXTENSIONS and source.suffix.lower() != ".blend":
            raise ValueError(f"Unsupported input format: {source.suffix}")
        refining = args.action == "refine"
        profile = load_profile(args.profile) if refining else None
        if refining and args.mode == "full":
            raise ValueError("Full mode requires the Phase 2 ComfyUI adapter; it is not "
                             "implemented yet. Use --mode parameters.")
        blender = find_blender(args.blender)
        script = script_path("blender_material.py")
    except (FileNotFoundError, ValueError, MaterialProfileError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    source_hash = _sha256(source)
    workspace = args.output_root.expanduser().resolve() / ("asset-" + source_hash[:16]) / "materials"
    workspace.mkdir(parents=True, exist_ok=True)
    output_file = workspace / "refined.blend"
    # Blender writes the report of a refinement beside the refined file.
    report_path = workspace / ("refined.json" if refining else "inventory.json")
    script_args = ["--input", str(source), "--action", args.action,
                   "--output", str(output_file if refining else report_path)]
    if refining:
        for old in (output_file, report_path):  # an earlier result does not describe this run
            old.unlink(missing_ok=True)
        script_args += ["--profile", str(profile_path(args.profile))]
        if args.all_materials:
            script_args.append("--all-materials")
        for name in args.material:
            script_args += ["--material", name]
    try:
        run_blender_script(blender, script, script_args, timeout_seconds=1800)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if _sha256(source) != source_hash:
            raise RuntimeError("Source asset hash changed; source preservation check failed.")
    except (BlenderRunError, OSError, json.JSONDecodeError, RuntimeError) as error:
        output_file.unlink(missing_ok=True)
        print(f"error: Material {args.action} failed: {error}", file=sys.stderr)
        return 1

    refinement = report.get("refinement", {})
    status = refinement.get("status", "completed")
    if status == "failed":  # a check did not pass: the refined file is not kept
        output_file.unlink(missing_ok=True)
    kept = refining and status == "completed"
    warnings = list(refinement.get("warnings", []))
    warnings += [f"{entry['source_material']}: {key} not set, {reason}"
                 for entry in refinement.get("changes", [])
                 for key, reason in entry.get("skipped", {}).items()]
    manifest = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {"file_name": source.name, "sha256": source_hash},
        "operation": args.action,
        "profile_id": profile["profile_id"] if profile else None,
        "profile_version": profile["schema_version"] if profile else None,
        "mode": args.mode if refining else "inspect",
        "status": status,
        "report": report_path.name,
        "output": output_file.name if kept else None,
        "ai_stage": "not_requested",
        "review_required": status != "completed",
        "warnings": warnings,
        "preservation": refinement.get("preservation"),
        "materials": [{key: entry[key] for key in (
            "source_material", "refined_material", "material_type",
            "classification_confidence", "classification_method", "changes", "skipped")}
            for entry in refinement.get("changes", [])] if kept else [],
        "files": {path.name: _sha256(path)
                  for path in ((report_path, output_file) if kept else (report_path,))},
    }
    (workspace / "material-manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Material {args.action}: {status}")
    if status == "needs_review":
        print(f"  {refinement.get('reason', 'Nothing was refined.')}")
    if status == "failed":
        failed = [kind for kind, result in refinement["preservation"]["checks"].items()
                  if result == "failed"]
        print("  The refined file changed what it must keep: " + ", ".join(failed)
              + ". It was not kept.")
    for warning in warnings:
        print(f"  warning: {warning}")
    print(f"Report: {report_path}")
    if kept:
        print(f"Derived Blender file: {output_file}")
    return 0 if status == "completed" else 1
