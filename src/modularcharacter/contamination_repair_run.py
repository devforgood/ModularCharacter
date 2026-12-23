"""`python -m modularcharacter texture-contamination repair <folder> --source <asset>`.

Fills what `inspect` suspected with clean surface of the same kind from beside it, in a
copy: new PNG textures and a .blend that uses them. The copy is opened in another Blender
and compared with the asset, searched again and drawn beside the old pictures. Without a
person's name nothing is accepted. See docs/TEXTURE_CONTAMINATION.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.texture_contamination import (
    DIRECTIONS, JudgeParameters, judge_repair, left_alone,
)

INSPECTION_NAME = "texture-contamination.json"
REPORT_NAME = "texture-repair.json"
FOLDER = "repair"
SCHEMA_VERSION = "1.0"
BLEND_NAME = "repaired.blend"


def region_numbers(text: str) -> list[int]:
    return sorted({int(part) for part in text.split(",")})


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the folder `inspect` wrote")
    parser.add_argument("--source", type=Path, required=True,
                        help="the asset that was inspected; only read")
    parser.add_argument("--labels", type=Path, required=True,
                        help="the label file `inspect` was given, or the folder of `segment`")
    parser.add_argument("--regions", type=region_numbers, metavar="ID,ID",
                        help="only these, ambiguous ones among them; without it every "
                             "suspected region")
    parser.add_argument("--reviewer", metavar="NAME",
                        help="who looked at the pictures and accepts the repair")
    parser.add_argument("--blender", type=Path)


def read_inspection(folder: Path, source: Path, labels: Path) -> dict:
    """The inspection's report, once everything it rests on is as it was. Raises ValueError."""
    try:
        report = json.loads((folder / INSPECTION_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"No inspection in {folder}; run `inspect` first.") from error
    if report["status"] == "failed" or not report["regions"]:
        raise ValueError(f"There is nothing to repair: the inspection ended "
                         f"{report['status']} with {len(report['regions'])} regions.")
    if not source.is_file() or sha256_file(source) != report["source"]["sha256"]:
        raise ValueError(f"{source.name} is not the asset that was inspected.")
    if not labels.is_file() or sha256_file(labels) != report["labels"]["sha256"]:
        raise ValueError(f"{labels.name} is not the label file the inspection used.")
    for name, digest in report["files"].items():
        if not (folder / name).is_file() or sha256_file(folder / name) != digest:
            raise ValueError(f"{name} is not as `inspect` left it.")
    return report


def repair(args: argparse.Namespace) -> int:
    folder, source = (path.expanduser().resolve() for path in (args.folder, args.source))
    labels = args.labels.expanduser().resolve()
    if labels.is_dir():
        labels = labels / "labels-refined.json"
    try:
        found = read_inspection(folder, source, labels)
        known = {region["id"] for region in found["regions"]}
        unknown = sorted(set(args.regions or ()) - known)
        if unknown:
            raise ValueError(f"There is no region {', '.join(map(str, unknown))}.")
        blender = find_blender(args.blender)
    except (ValueError, OSError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = folder / FOLDER
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    judging = JudgeParameters()
    entries = [{
        "id": region["id"], "type": region["type"], "lies_on": region["lies_on"],
        "action": "left_alone", "reasons": left_alone(
            region, None if args.regions is None else region["id"] in args.regions, judging),
        "area_ratio": region["area_ratio"], "donor": None, "maps": [], "quality": None,
        "review_reasons": [], "picture": None} for region in found["regions"]]
    chosen = [entry["id"] for entry in entries if not entry["reasons"]]
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "asset_id": found["asset_id"], "method": "surface_clone",
        "source": {**found["source"], "unchanged": None}, "object": found["object"],
        "inspection": {"sha256": sha256_file(folder / INSPECTION_NAME),
                       "labels_sha256": found["labels"]["sha256"]},
        "chosen_by_person": args.regions is not None, "reviewer": args.reviewer,
        "status": "failed", "review_required": True, "review_reasons": [], "messages": [],
        "parameters": {"judge": asdict(judging), "clone": None}, "regions": entries,
        "textures": [], "normal_maps_unchanged": [], "preservation": None, "result": None,
        "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        report["source"]["unchanged"] = sha256_file(source) == found["source"]["sha256"]
        if not report["source"]["unchanged"]:
            status, messages = "failed", ["The source file changed during the run."]
        if status == "failed":   # nothing half made is left to be taken for a result
            for path in (*out.glob("*.blend"), *out.rglob("*.png")):
                path.unlink()
            report["result"] = None
            for entry in entries:
                entry["picture"] = None
        for path in (*out.glob("*.npz"), *out.rglob("*.npy.gz")):
            path.unlink()
        report.update(status=status, review_required=status != "completed", messages=messages)
        report["files"] = {path.relative_to(out).as_posix(): sha256_file(path)
                           for path in sorted(out.rglob("*"))
                           if path.is_file() and not path.name.startswith(".")}
        write_json(out / REPORT_NAME, report)
        print(f"Texture repair: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {out / REPORT_NAME}")
        return 0 if status == "completed" else 1

    def run(job: dict) -> dict:
        job_path, result_path = out / ".job.json", out / ".result.json"
        try:
            job_path.write_text(json.dumps({
                "object": found["object"], "labels": str(labels), "output_dir": str(out),
                "blend": str(out / BLEND_NAME), "parameters": found["parameters"]["search"],
                "directions": [[label, other] for label, (other, _) in DIRECTIONS.items()],
                **job}), encoding="utf-8")
            run_blender_script(blender, script_path("blender_contamination_repair.py"), [
                "--output", str(result_path), "--job", str(job_path)], timeout_seconds=3600)
            return json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

    if not chosen:
        report["review_reasons"] = ["regions_left"]
        return finish("needs_review", ["No region can be repaired without a person: see the "
                                       "reasons of each."])
    by_id = {entry["id"]: entry for entry in entries}
    try:
        made = run({"action": "repair", "source": str(source), "regions": chosen,
                    "expected_faces": [region["faces"] for region in found["regions"]]})
        if made["status"] == "refused":
            return finish("failed", [made["reason"]])
        report["parameters"]["clone"] = made["parameters"]
        report["normal_maps_unchanged"] = made["normal_maps"]
        done = []
        for one in made["regions"]:
            entry = by_id[one["id"]]
            entry["donor"], entry["maps"] = one["donor"], one["maps"]
            if one["refused"]:
                entry["reasons"] = ["refused: " + one["refused"]]
            else:
                entry["action"] = "repaired"
                done.append(one["id"])
        report["textures"] = [{key: value for key, value in texture.items()
                               if key != "rest_sha256"} for texture in made["textures"]]
        if not done:
            report["review_reasons"] = ["regions_left"]
            return finish("needs_review", ["No region could be repaired."])
        pictures = {region["id"]: (region["picture"] or {}).get("view")
                    for region in found["regions"]}
        seen = run({"action": "check", "before": made["before"], "regions": done,
                    "images_before": made["images_before"], "textures": made["textures"],
                    "views": found["views"], "inspection": str(folder),
                    "best_view": {number: pictures[number] for number in done}})
    except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
        return finish("failed", [f"The repair could not be made: {error}"])
    if "reason" in seen:
        return finish("failed", [seen["reason"]])
    report["preservation"] = {"checked": len(made["before"]) + len(made["images_before"]),
                              **{key: seen[key] for key in ("changed_beside_textures",
                                                            "texture_problems")}}
    broken = seen["changed_beside_textures"] + seen["texture_problems"]
    if broken:
        return finish("failed", ["The copy differs from the asset in more than the repair: "
                                 + "; ".join(broken)])
    for one in seen["regions"]:
        entry = by_id[one["id"]]
        entry["quality"] = {
            "still_found": one["still_found"],
            "misfit": round(entry["donor"]["misfit"], 3),
            **{key: None if one[key] is None else round(one[key], 3)
               for key in ("seam", "detail")}}
        entry["review_reasons"] = judge_repair(entry["quality"], judging)
        if any(item["step"] is not None and not item["repaired"] and "reason" in item
               for item in entry["maps"]):
            entry["review_reasons"].append("other_map_not_repaired")
        entry["picture"] = one["picture"]
    report["result"] = BLEND_NAME
    report["review_reasons"] = [name for name, met in (
        ("not_reviewed", not args.reviewer),
        ("quality", any(entry["review_reasons"] for entry in entries)),
        ("regions_left", any(entry["action"] == "left_alone" and entry["reasons"]
                             != ["not_chosen"] for entry in entries)),
        ("new_regions", seen["new_regions"] > 0)) if met]
    messages = [f"repaired: {len(done)}, left alone: {len(entries) - len(done)}", *made["notes"]]
    if report["review_reasons"]:
        messages.append("A person has to look: " + ", ".join(report["review_reasons"]))
    return finish("needs_review" if report["review_reasons"] else "completed", messages)
