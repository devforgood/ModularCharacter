"""Command line entry point: `python -m modularcharacter <command>`.

Each run works in a job workspace, <output_root>/<asset_id>/, where asset_id is
derived from the source file's SHA-256:

    manifest.json     what was run, with which settings, and a hash of every output
    inspection.json   inspection report
    character.json    character record, listing the extracted parts
    parts/            one part file and one part record per part

The source file is read in place and never modified.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError,
    BlenderRunError,
    find_blender,
    run_blender_script,
    script_path,
)
from modularcharacter.config import ConfigError, PipelineConfig, load_config
from modularcharacter.core.extraction.parts import build_part_record
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.inspection.record import (
    asset_id_from_sha256,
    character_record_from_report,
)

MANIFEST_SCHEMA_VERSION = "1.0"
MANIFEST_NAME = "manifest.json"
INSPECTION_NAME = "inspection.json"
CHARACTER_NAME = "character.json"
PARTS_DIR = "parts"


class UsageError(Exception):
    """The request cannot be carried out as given."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


class Job:
    """One source asset and its workspace."""

    def __init__(self, source: Path, config: PipelineConfig) -> None:
        source = source.expanduser().resolve()
        if not source.is_file():
            raise UsageError(f"Input file not found: {source}")
        extension = source.suffix.lower()
        if extension != ".blend" and extension not in IMPORT_EXTENSIONS:
            raise UsageError(f"Unsupported input format: {source.suffix}")
        self.source = source
        self.config = config
        self.is_blend = extension == ".blend"
        self.sha256 = sha256_file(source)
        self.asset_id = asset_id_from_sha256(self.sha256)
        self.workspace = (config.output_root / self.asset_id).resolve()
        self.blender = find_blender(config.blender.executable)

    def run_script(self, name: str, script_args: list[str]) -> None:
        if not self.is_blend:
            script_args = ["--input", str(self.source), *script_args]
        run_blender_script(
            self.blender, script_path(name), script_args,
            startup_file=self.source if self.is_blend else None,
            timeout_seconds=self.config.blender.timeout_seconds,
        )

    # -- manifest ---------------------------------------------------------

    def load_manifest(self) -> dict[str, Any]:
        path = self.workspace / MANIFEST_NAME
        if path.is_file():
            return read_json(path)
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "asset_id": self.asset_id,
            "source": {
                "file_name": self.source.name,
                "format": self.source.suffix.lower().lstrip("."),
                "sha256": self.sha256,
            },
            "stages": {},
            "files": {},
        }

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        manifest["tool"] = {"name": "modularcharacter", "version": __version__}
        manifest["updated_at"] = now()
        manifest["config"] = self.recorded_config()
        manifest["files"] = {
            path.relative_to(self.workspace).as_posix(): sha256_file(path)
            for path in sorted(self.workspace.rglob("*"))
            if path.is_file() and path.name != MANIFEST_NAME
        }
        write_json(self.workspace / MANIFEST_NAME, manifest)

    def recorded_config(self) -> dict[str, Any]:
        """The settings used, without machine-specific paths unless asked for."""
        recorded = self.config.model_dump(mode="json")
        if not self.config.inspection.include_absolute_paths:
            recorded["blender"]["executable"] = None
            if self.config.output_root.is_absolute():
                recorded["output_root"] = None
        return recorded

    # -- stages -----------------------------------------------------------

    def inspect(self) -> dict[str, Any]:
        report_path = self.workspace / INSPECTION_NAME
        script_args = [
            "--output", str(report_path),
            "--weld-tolerance", repr(self.config.inspection.weld_tolerance),
        ]
        if self.config.inspection.include_absolute_paths:
            script_args.append("--include-absolute-paths")
        self.run_script("blender_inspect.py", script_args)
        report = read_json(report_path)

        character_path = self.workspace / CHARACTER_NAME
        record = character_record_from_report(report, asset_id=self.asset_id)
        if character_path.is_file():  # keep parts and license from earlier runs
            previous = read_json(character_path)
            record["parts"] = previous.get("parts", [])
            record["source"]["license"] = previous.get("source", {}).get("license")
        write_json(character_path, record)

        manifest = self.load_manifest()
        manifest["stages"]["inspection"] = {
            "status": "completed",
            "completed_at": now(),
            "blender_version": report["blender"]["version"],
            "report": INSPECTION_NAME,
            "character_record": CHARACTER_NAME,
            "warning_count": len(report["warnings"]),
        }
        self.save_manifest(manifest)
        return report

    def remove_previous_parts(self, manifest: dict[str, Any]) -> None:
        """Delete the part files the previous extraction recorded, and nothing else."""
        parts_dir = (self.workspace / PARTS_DIR).resolve()
        for relative in manifest["stages"].get("extraction", {}).get("files", []):
            path = (self.workspace / relative).resolve()
            if path.parent == parts_dir and path.is_file():
                path.unlink()

    def extract(self) -> list[dict[str, Any]]:
        report_path = self.workspace / INSPECTION_NAME
        report = read_json(report_path) if report_path.is_file() else self.inspect()
        if report["source"].get("sha256") != self.sha256:
            report = self.inspect()

        settings = self.config.extraction
        manifest = self.load_manifest()
        self.remove_previous_parts(manifest)

        parts_dir = self.workspace / PARTS_DIR
        result_path = parts_dir / "extraction-result.json"
        self.run_script("blender_extract.py", [
            "--output-dir", str(parts_dir),
            "--result", str(result_path),
            "--asset-id", self.asset_id,
            "--mode", settings.mode,
            "--export-format", settings.export_format,
            "--weld-tolerance", repr(self.config.inspection.weld_tolerance),
            "--tiny-island-polygons", str(settings.tiny_island_polygons),
        ])
        result = read_json(result_path)
        result_path.unlink()

        textures = {
            material["name"]: material.get("textures", [])
            for obj in report["objects"]
            for material in obj["materials"]
            if material
        }
        rules = [rule.model_dump() for rule in settings.category_rules]
        records, written = [], []
        for raw in result["parts"]:
            file_name = raw["file"]["name"]
            raw["file"] = {"path": f"{PARTS_DIR}/{file_name}", "format": raw["file"]["format"]}
            record = build_part_record(
                raw,
                asset_id=self.asset_id,
                source=report["source"],
                unit_scale=report["scene"].get("scale_length"),
                category_rules=rules,
                material_textures=textures,
                file_sha256=sha256_file(parts_dir / file_name),
            )
            record_name = f"{PARTS_DIR}/{raw['part_id']}.json"
            write_json(self.workspace / record_name, record)
            records.append(record)
            written += [record["file"]["path"], record_name]

        character_path = self.workspace / CHARACTER_NAME
        character = read_json(character_path)
        character["parts"] = [
            {
                "part_id": record["part_id"],
                "category": record["category"],
                "subcategory": record["subcategory"],
                "record": f"{PARTS_DIR}/{record['part_id']}.json",
                "file": record["file"]["path"],
            }
            for record in records
        ]
        write_json(character_path, character)

        source_polygons = sum(obj["polygon_count"] for obj in result["objects"])
        part_polygons = sum(record["geometry"]["polygon_count"] for record in records)
        manifest["stages"]["extraction"] = {
            "status": "completed",
            "completed_at": now(),
            "blender_version": result["blender"]["version"],
            "mode": settings.mode,
            "export_format": settings.export_format,
            "part_count": len(records),
            "source_polygon_count": source_polygons,
            "part_polygon_count": part_polygons,
            "skipped": result["skipped"],
            "files": written,
        }
        self.save_manifest(manifest)
        if part_polygons != source_polygons:
            raise BlenderRunError(
                f"Extraction lost geometry: the source has {source_polygons} polygons, "
                f"the parts have {part_polygons}."
            )
        return records


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter", description="Character part extraction pipeline."
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add_common(command: argparse.ArgumentParser) -> None:
        command.add_argument("input", type=Path, help="FBX, OBJ, GLB, glTF or .blend file")
        command.add_argument("--config", type=Path, help="YAML configuration file")
        command.add_argument("--output-root", type=Path, help="override output_root")
        command.add_argument("--blender", type=Path, help="override blender.executable")

    add_common(commands.add_parser("inspect", help="write an inspection report"))
    extract = commands.add_parser("extract", help="extract parts into separate files")
    add_common(extract)
    extract.add_argument("--mode", choices=["objects", "materials"], help="override the mode")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
        if args.output_root:
            config.output_root = args.output_root
        if args.blender:
            config.blender.executable = args.blender
        if getattr(args, "mode", None):
            config.extraction.mode = args.mode
        job = Job(args.input, config)
        if args.command == "inspect":
            report = job.inspect()
            print(f"Asset {job.asset_id}: {report['scene']['mesh_count']} meshes, "
                  f"{len(report['warnings'])} warnings.")
        else:
            records = job.extract()
            warned = sum(1 for record in records if record["warnings"])
            print(f"Asset {job.asset_id}: {len(records)} parts, {warned} with warnings.")
        print(f"Workspace: {job.workspace}")
    except (ConfigError, UsageError, BlenderNotFoundError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except BlenderRunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
