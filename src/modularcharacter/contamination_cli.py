"""`python -m modularcharacter texture-contamination inspect | repair | inpaint`: skin painted
on clothes, and clothes on skin.

`inspect` takes an asset and a label per face (body, clothing), as `segment` writes them, and
measures the base colour on the surface. A place is reported when its colour is one the
other label is known by and is not at home where it lies; what else speaks for or against
it is weighed in core/texture_contamination.py. The asset is drawn from ten directions, and
what they show is compared by itself, without the inner walls. Every place is then looked at
in the pictures: a view that does not show it says nothing, and views that
show something else make it doubtful. It repairs nothing, confirms nothing
and the asset is not changed. See docs/TEXTURE_CONTAMINATION.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__, contamination_inpaint_run, contamination_repair_run
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.segmentation.fusion import view_directions
from modularcharacter.core.segmentation.labels import LabelError, read_label_file
from modularcharacter.core.texture_contamination import (
    DIRECTIONS, JudgeParameters, judge_region, review_reasons, weigh_views,
)

REPORT_NAME = "texture-contamination.json"
FOLDER = "texture-contamination"
SCHEMA_VERSION = contamination_repair_run.INSPECTION_VERSION
SEGMENT_LABELS, SEGMENT_REPORT = "labels-refined.json", "segmentation-report.json"
VIEW_COUNT, VIEW_SIZE, VIEW_SAMPLES = 10, 1024, 8
WRITTEN = ("mask_*.png", "regions_*.npy.gz", "region_*.png", "views/*_*.png", "views/*_*.npy.gz",
           "logs/*.log")
MAX_SHARED = 0.01       # of a region's texels: as `face apply` refuses more


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter texture-contamination",
                                     description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    inspect = commands.add_parser("inspect", help="find and report it; nothing is repaired")
    inspect.add_argument("input", type=Path)
    inspect.add_argument("--labels", type=Path, required=True,
                         help="a label file for the mesh's faces, or a folder `segment` wrote")
    inspect.add_argument("--object", help="the mesh object, if the label file does not name it")
    inspect.add_argument("--output-root", type=Path, default=Path("data/output/contamination"))
    inspect.add_argument("--blender", type=Path)
    contamination_repair_run.add_arguments(commands.add_parser(
        "repair", help="fill what was found from beside it, in a copy"))
    contamination_inpaint_run.add_arguments(commands.add_parser(
        "inpaint", help="have an image model paint what has no clean place beside it"))
    return parser


def read_labels(path: Path) -> tuple[Path, dict]:
    """The label file, and what is known of where it came from."""
    record: dict = {"segmentation": None}
    if path.is_dir():
        report = json.loads((path / SEGMENT_REPORT).read_text(encoding="utf-8"))
        record["segmentation"] = {key: report.get(key) for key in (
            "schema_version", "method", "status", "review_required", "confidence", "model")}
        record["segmentation"]["source_sha256"] = (report.get("source") or {}).get("sha256")
        path = path / SEGMENT_LABELS
    data = read_label_file(path)
    if not isinstance(data, dict):
        raise LabelError("A label file holds one JSON object.")
    return path, {**record, "file": path.name, "sha256": sha256_file(path),
                  "object": data.get("object"), "provenance": data.get("provenance")}


def written(workspace: Path) -> list[Path]:
    """The files of a run beside its report."""
    return sorted(path for pattern in WRITTEN for path in workspace.glob(pattern))


def describe(found: dict, number: int, whole: float, textures: list[dict],
             parameters: JudgeParameters) -> dict:
    """One region as the report has it."""
    shown = [{**{key: texture[key] for key in ("image", "mask", "region_map")},
              **{key: entry[key] for key in (
                  "texels", "shared_texels", "uv_islands", "seam_texels")}}
             for texture in textures for entry in texture["regions"]
             if entry["region"] == number]
    texels = sum(entry["texels"] for entry in shown)
    shared = sum(entry["shared_texels"] for entry in shown)
    blocks = [name for name, met in (
        ("texels_shared", shared > MAX_SHARED * texels), ("no_texels", not texels)) if met]
    views = weigh_views(found["views"], found["seen"], parameters)
    return {
        "id": number, **judge_region(found, found["lies_on"], parameters, views),
        "views": views, "picture": found["picture"],
        "area_ratio": round(found["area"] / whole, 6) if whole else 0.0,
        "center": [round(value, 5) for value in found["center"]],
        "bounds": [[round(value, 5) for value in corner] for corner in found["bounds"]],
        "evidence": {key: round(found[key], 4) for key in (
            "step", "at_home", "touching", "fills", "fine", "other_fine")},
        "colour_lab": [round(value, 2) for value in found["colour"]],
        "patch_count": found["patch_count"], "faces": found["faces"], "textures": shown,
        "unsafe_to_repair": blocks}


def inspect(args: argparse.Namespace) -> int:
    source = args.input.expanduser().resolve()
    try:
        if not source.is_file():
            raise ValueError(f"Input file not found: {source}")
        blender = find_blender(args.blender)
        labels, record = read_labels(args.labels.expanduser().resolve())
        target = args.object or record["object"]
        if not target:
            raise ValueError("The label file names no object; give it with --object.")
        source_hash = sha256_file(source)
        made_for = (record["segmentation"] or {}).get("source_sha256")
        if made_for not in (None, source_hash):
            raise ValueError("The segmentation is of another file than the input.")
    except (BlenderNotFoundError, OSError, ValueError, KeyError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    asset_id = "asset-" + source_hash[:16]
    workspace = args.output_root.expanduser().resolve() / asset_id / FOLDER
    for path in written(workspace):
        path.unlink()       # an earlier result does not describe this run
    (workspace / REPORT_NAME).unlink(missing_ok=True)
    for made_from_it in (contamination_repair_run.FOLDER, contamination_repair_run.PAINT_FOLDER):
        shutil.rmtree(workspace / made_from_it, ignore_errors=True)
    workspace.mkdir(parents=True, exist_ok=True)
    logs = LogFolder(workspace, blender, workspace.parents[1], (source.parent, "<source>"))
    judging = JudgeParameters()
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__}, "asset_id": asset_id,
        "source": {"file_name": source.name, "sha256": source_hash, "unchanged": None},
        "labels": record, "object": target, "status": "failed", "review_required": True,
        "review_reasons": [], "messages": [], "parameters": {"judge": asdict(judging)},
        "surface": None, "views": None, "regions": [], "textures": [], "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        report["source"]["unchanged"] = sha256_file(source) == source_hash
        if not report["source"]["unchanged"]:
            status, messages = "failed", ["The source file changed during the run."]
        report.update(status=status, review_required=status != "completed", messages=messages)
        report["files"] = {path.relative_to(workspace).as_posix(): sha256_file(path)
                           for path in written(workspace)}
        write_json(workspace / REPORT_NAME, report)
        print(f"Texture contamination: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {workspace / REPORT_NAME}")
        return 0 if status == "completed" else 1

    job_path, result_path = workspace / ".job.json", workspace / ".result.json"
    try:
        job_path.write_text(json.dumps({
            "object": target, "labels": str(labels), "output_dir": str(workspace),
            "views": {"directions": view_directions(VIEW_COUNT), "size": VIEW_SIZE,
                      "samples": VIEW_SAMPLES},
            "parameters": {}, "directions": [[label, other] for label, (other, _)
                                             in DIRECTIONS.items()]}), encoding="utf-8")
        run_blender_script(blender, script_path("blender_texture_contamination.py"), [
            "--input", str(source), "--output", str(result_path), "--job", str(job_path)],
            timeout_seconds=3600, **logs.keep("search"))
        found = json.loads(result_path.read_text(encoding="utf-8"))
    except (BlenderRunError, OSError, json.JSONDecodeError) as error:
        for path in workspace.iterdir():   # nothing half made is left, but what was said
            if path.is_dir() and path != logs.folder:
                shutil.rmtree(path, ignore_errors=True)
            elif path.is_file():
                path.unlink()
        return finish("failed", [str(error)])
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    whole = found["area"]
    shares = {label: area / whole if whole else 0.0
              for label, area in found["area_by_label"].items()}
    measured = found["measured_area"] / whole if whole else 0.0
    report["parameters"]["search"] = found["parameters"]
    report["surface"] = {
        "face_count": found["face_count"], "cube": found["cube"],
        "area_by_label": {label: round(share, 6) for label, share in shares.items()},
        "measured": round(measured, 6), "not_measured_because": found["refused"],
        "seen": None if found["seen_area"] is None else round(
            found["seen_area"] / found["measured_area"], 6),
        "colours_alike": {label: round(share, 4) for label, share in found["alike"].items()}}
    report["views"] = found["views"]
    report["textures"] = [{key: texture[key] for key in ("image", "size", "mask", "region_map")}
                          for texture in found["textures"]]
    report["regions"] = [describe(region, number, whole, found["textures"], judging)
                         for number, region in enumerate(found["regions"])]
    report["review_reasons"] = review_reasons(
        report["regions"], found["alike"], unknown_area=shares["unknown"],
        unmeasured_area=1.0 - measured,
        present={label: shares[label] > 0.0 for label in DIRECTIONS}, parameters=judging)
    counts: dict[str, int] = {}
    for region in report["regions"]:
        counts[region["type"]] = counts.get(region["type"], 0) + 1
    messages = [f"{kind}: {count}" for kind, count in sorted(counts.items())]
    if found["refused"]:
        messages.append(found["refused"])
    if report["review_reasons"]:
        messages.append("A person has to look: " + ", ".join(report["review_reasons"]))
    return finish("needs_review" if report["review_reasons"] else "completed", messages)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return {"inspect": inspect, "repair": contamination_repair_run.repair,
            "inpaint": contamination_inpaint_run.inpaint}[args.action](args)
