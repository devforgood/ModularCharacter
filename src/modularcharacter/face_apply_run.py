"""`python -m modularcharacter face apply <face folder> --source <asset>`: the painting on the asset.

Carries what `face repair` painted from the close-up to the asset's own texture, in a copy:
new PNG textures and a .blend that uses them. The copy is opened again in another Blender
and compared with the asset, and drawn again to see whether the face now looks like the
painting. See docs/FACE_REPAIR.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.face_repair import closeup
from modularcharacter.core.face_repair.plan import judge_applied
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.fusion import DIRECTIONS
from modularcharacter.face_repair_run import read_diagnosis

REPORT_NAME = "face-apply.json"
SCHEMA_VERSION = "1.0"
BLEND_NAME = "repaired.blend"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the folder of `face diagnose` and `repair`")
    parser.add_argument("--source", type=Path, required=True,
                        help="the asset that was diagnosed; only read")
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--texture-scale", type=int, choices=[1, 2, 4], default=1,
                        help="enlarge the texture so that it can hold the painting's detail; "
                             "1 keeps its size")
    parser.add_argument("--reviewer", metavar="NAME",
                        help="who looked at repair/repaired.png and wants it on the asset")


def read_painting(folder: Path) -> dict:
    """The diagnosis with the painting made for it. Raises ValueError."""
    given = read_diagnosis(folder)
    path = folder / "repair" / "face-repair.json"
    try:
        painted = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"No painting in {folder}; run `face repair` first.") from error
    if not painted["result"]:
        raise ValueError(f"`face repair` left no painting: it ended {painted['status']}.")
    painting = folder / "repair" / painted["result"]
    if not painting.is_file() or sha256_file(painting) != painted["files"].get(painted["result"]):
        raise ValueError(f"{painted['result']} is not as `face repair` left it.")
    view = given["regions"]["head"].get("closeup")
    depth = f"closeup/{given['diagnosis']['view']}_depth.npy.gz"
    if view is None or not (folder / depth).is_file() \
            or sha256_file(folder / depth) != given["regions"]["files"].get(depth):
        raise ValueError("The close-up's camera or depth is missing; run `face diagnose` again.")
    return {**given, "painted": painted, "painting": painting, "view": view,
            "depth": folder / depth}


def view_directions(regions: dict) -> dict[str, list[float]]:
    """The close-up's view, the front and both three-quarter sides of the character."""
    head = regions["head"]
    found = {head["closeup"]["view"]: head["closeup"]["direction"]}
    for name in ("front", "front_left", "front_right"):
        x, y, z = DIRECTIONS[name]
        found.setdefault(name, [-x, -y, z] if head.get("faces") == "+Y" else [x, y, z])
    return found


def apply(args: argparse.Namespace) -> int:
    folder, source = args.folder.expanduser().resolve(), args.source.expanduser().resolve()
    try:
        given = read_painting(folder)
        if not source.is_file():
            raise ValueError(f"Input file not found: {source}")
        source_hash = sha256_file(source)
        if source_hash != given["diagnosis"]["source"]["sha256"]:
            raise ValueError(f"{source.name} is not the asset that was diagnosed.")
        blender = find_blender(args.blender)
    except (ValueError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = folder / "applied"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    logs = LogFolder(out, blender, out.parents[2], (source.parent, "<source>"))
    diagnosis = given["diagnosis"]
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "asset_id": diagnosis["asset_id"],
        "source": {**diagnosis["source"], "unchanged": None}, "object": diagnosis["object"],
        "status": "failed", "review_required": True, "review_reasons": [],
        "painting": {"sha256": sha256_file(given["painting"]), "reviewer": args.reviewer,
                     "reasons": given["painted"]["review_reasons"]},
        "textures": [], "preservation": None, "shown": None, "result": None, "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        report["source"]["unchanged"] = sha256_file(source) == source_hash
        if not report["source"]["unchanged"]:
            status, messages = "failed", ["The source file changed during the run."]
        if status == "failed":   # nothing half made is left to be taken for a result
            for path in (*out.glob("*.blend"), *out.glob("*.png")):
                path.unlink()
            report["result"] = None
        for path in out.glob("*_changed.npz"):
            path.unlink()
        report["status"], report["review_required"] = status, status != "completed"
        report["files"] = {path.relative_to(out).as_posix(): sha256_file(path)
                           for path in sorted(out.rglob("*"))
                           if path.is_file() and not path.name.startswith(".")}
        write_json(out / REPORT_NAME, report)
        print(f"Face apply: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {out / REPORT_NAME}")
        return 1

    def run(script: str, job: dict, *arguments: str) -> dict:
        job_path, result_path = out / ".job.json", out / ".result.json"
        try:
            job_path.write_text(json.dumps({key: str(value) if isinstance(value, Path) else value
                                            for key, value in job.items()}), encoding="utf-8")
            run_blender_script(blender, script_path(script), [
                *arguments, "--output", str(result_path), "--job", str(job_path)],
                timeout_seconds=3600, **logs.keep(job.get("action", "views")))
            return json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

    blend = out / BLEND_NAME
    pictures = {"picture": given["picture"], "painting": given["painting"]}
    view = given["view"]
    try:
        made = run("blender_face_apply.py", {
            "action": "apply", "source": source, "object": diagnosis["object"], "view": view,
            "depth": given["depth"], "output_dir": out, "blend": blend,
            "texture_scale": args.texture_scale, **pictures})
        if made["status"] == "refused":
            report["review_reasons"].append("not_applicable")
            return finish("failed", [made["reason"]])
        report["textures"] = [{key: value for key, value in texture.items()
                               if key != "rest_sha256"} for texture in made["textures"]]
        kept = run("blender_face_apply.py", {
            "action": "check", "blend": blend, "output_dir": out, "before": made["before"],
            "textures": made["textures"]})
        if "reason" in kept:
            return finish("failed", [kept["reason"]])
        report["preservation"] = {"checked": len(made["before"]), **kept}
        if kept["changed_beside_textures"] or kept["texture_problems"]:
            return finish("failed", ["The copy differs from the asset in more than the painting: "
                                     + "; ".join(kept["changed_beside_textures"]
                                                 + kept["texture_problems"])])
        # The face as the diagnosis saw it, and from both sides for a person to look at.
        directions = view_directions(given["regions"])
        run("blender_segment.py", {
            "object": diagnosis["object"], "directions": list(directions.items()),
            "size": view["picture_size"], "samples": closeup.SAMPLES, "output_dir": out / "views", "masks": [],
            "frame": view["frame"], "opaque": "everything", "albedo": True},
            "--action", "views", "--input", str(blend))
        for path in (out / "views").glob("*.npy.gz"):
            path.unlink()
        report["shown"] = {"view": view["view"], **run("blender_face_apply.py", {
            "action": "compare", "textures": report["textures"], **pictures,
            "shown": out / "views" / f"{view['view']}_albedo.png"})}
    except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
        return finish("failed", [f"The painting could not be applied: {error}"])
    report["result"] = BLEND_NAME
    report["review_reasons"] = [
        *([] if args.reviewer else ["painting_not_reviewed"]), *judge_applied(report["shown"])]
    shown = report["shown"]
    messages = [f"{texture['image']}: {texture['changed_texels']} texels painted, "
                f"{texture['pixels_per_texel']} pixels of the painting each"
                for texture in report["textures"]]
    messages.append(f"{shown['shown_share']:.0%} of the painting shows on the copy.")
    if report["review_reasons"]:
        messages.append("Look at views/: " + ", ".join(report["review_reasons"]))
    finish("needs_review" if report["review_reasons"] else "completed", messages)
    return 1 if report["review_required"] else 0
