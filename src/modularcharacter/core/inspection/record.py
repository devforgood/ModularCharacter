"""Turn an inspection report into a character record.

An inspection report (schemas/inspection-report.schema.json) is the raw output of
scripts/blender_inspect.py. A character record (schemas/character.schema.json) is
the stable metadata entry for a source asset, to which extracted parts refer.

Command line:
    python -m modularcharacter.core.inspection.record report.json --output character.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

CHARACTER_SCHEMA_VERSION = "1.0"
_ASSET_ID_HASH_LENGTH = 16


def asset_id_from_sha256(sha256: str) -> str:
    """Derive a stable asset ID from the source file hash.

    The same file always gets the same ID, on any machine and under any name.
    """
    return "asset-" + sha256[:_ASSET_ID_HASH_LENGTH]


def character_record_from_report(
    report: dict[str, Any], *, asset_id: str | None = None, license: str | None = None
) -> dict[str, Any]:
    """Build a character record from an inspection report.

    `asset_id` defaults to an ID derived from the source SHA-256. A report without
    a hash (an unsaved Blender scene) needs an explicit `asset_id`.
    """
    source = report["source"]
    scene = report["scene"]
    sha256 = source.get("sha256")
    if asset_id is None:
        if not sha256:
            raise ValueError("The report has no source hash; pass an explicit asset_id.")
        asset_id = asset_id_from_sha256(sha256)

    frame = scene.get("coordinate_frame") or {}
    record_source: dict[str, Any] = {
        "file_name": source.get("file_name") or "",
        "format": source["format"],
        "license": license,
    }
    if sha256:
        record_source["sha256"] = sha256

    return {
        "schema_version": CHARACTER_SCHEMA_VERSION,
        "asset_id": asset_id,
        "source": record_source,
        "inspection": {
            "object_count": scene["object_count"],
            "mesh_count": scene["mesh_count"],
            "armature_count": scene["armature_count"],
            "material_count": scene["material_count"],
            "unit_scale": scene.get("scale_length"),
            "up_axis": frame.get("up_axis"),
            "forward_axis": frame.get("forward_axis"),
            "warnings": list(report.get("warnings", [])),
            "inspected_at": report.get("generated_at"),
            "blender_version": report.get("blender", {}).get("version"),
            "report_schema_version": report.get("schema_version"),
        },
        "parts": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert an inspection report into a character record."
    )
    parser.add_argument("report", type=Path, help="inspection report JSON")
    parser.add_argument("--output", type=Path, help="write here instead of standard output")
    parser.add_argument("--asset-id", help="override the ID derived from the source hash")
    parser.add_argument("--license", help="license of the source asset, if known")
    args = parser.parse_args(argv)

    report = json.loads(args.report.read_text(encoding="utf-8"))
    try:
        record = character_record_from_report(
            report, asset_id=args.asset_id, license=args.license
        )
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    text = json.dumps(record, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
