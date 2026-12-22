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
from modularcharacter.core.materials.profiles import MaterialProfileError, load_profile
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        source = args.input.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Input file not found: {source}")
        if source.suffix.lower() not in IMPORT_EXTENSIONS and source.suffix.lower() != ".blend":
            raise ValueError(f"Unsupported input format: {source.suffix}")
        source_hash = _sha256(source)
        asset_id = "asset-" + source_hash[:16]
        workspace = (args.output_root.expanduser().resolve() / asset_id / "materials")
        workspace.mkdir(parents=True, exist_ok=True)
        blender = find_blender(args.blender)
        script = script_path("blender_material.py")
        report_path = workspace / ("inventory.json" if args.action == "inspect" else "refinement.json")
        output_file = workspace / "refined.blend"
        script_args = ["--input", str(source), "--action", args.action,
                       "--output", str(report_path if args.action == "inspect" else output_file)]
        profile = None
        if args.action == "refine":
            profile = load_profile(args.profile)
            if args.mode == "full":
                raise ValueError("Full mode requires the Phase 2 ComfyUI adapter; it is not implemented yet. Use --mode parameters.")
            profile_path = Path(__file__).resolve().parents[2] / "config" / "material-profiles" / f"{args.profile}.json"
            script_args += ["--profile", str(profile_path)]
            if args.all_materials:
                script_args.append("--all-materials")
        run_blender_script(blender, script, script_args, timeout_seconds=1800)
        if _sha256(source) != source_hash:
            raise RuntimeError("Source asset hash changed; source preservation check failed.")
        if args.action == "refine":
            # Blender writes its report next to refined.blend.
            report_path = output_file.with_suffix(".json")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        manifest = {
            "schema_version": "1.0", "created_at": datetime.now(timezone.utc).isoformat(),
            "source": {"file_name": source.name, "sha256": source_hash},
            "operation": args.action,
            "profile_id": getattr(args, "profile", None),
            "mode": getattr(args, "mode", "inspect"),
            "status": report.get("refinement", {}).get("status", "completed"),
            "report": report_path.name,
            "output": output_file.name if args.action == "refine" else None,
            "ai_stage": "not_requested" if getattr(args, "mode", None) != "full" else "not_implemented",
        }
        (workspace / "material-manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")
        print(f"Material {args.action}: {manifest['status']}")
        print(f"Report: {report_path}")
        if args.action == "refine":
            print(f"Derived Blender file: {output_file}")
        return 0
    except (FileNotFoundError, ValueError, MaterialProfileError, BlenderNotFoundError,
            BlenderRunError, json.JSONDecodeError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
