"""`python -m modularcharacter face run <asset>`: diagnose, paint, apply and check, in one go.

Runs the commands `face diagnose`, `face repair` and `face apply` with bounded retries,
draws the face before and after under the same light from three sides, diagnoses the
repaired copy anew and says what it came to. A painted face ends `review_required`:
`face validate <folder> --reviewer NAME` is how a person accepts it. See docs/FACE_REPAIR.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__, face_apply_run
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.comfyui.client import DEFAULT_URL
from modularcharacter.adapters.vision import face_landmarks
from modularcharacter.core.face_repair import closeup
from modularcharacter.core.face_repair.plan import drift
from modularcharacter.core.face_repair.verdict import verdict
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.inspection.files import sha256_file

REPORT_NAME = "face-run.json"
SCHEMA_VERSION = "1.0"
SHEET_NAME = "review.png"
SCALES = (1, 2, 4)
LOWER_DENOISE = 0.8      # of the workflow's own, when a painting changed the iris
# Stage -> where its report lies in the face folder.
REPORTS = {"regions": "face-regions.json", "diagnosis": "face-diagnosis.json",
           "repair": "repair/face-repair.json", "applied": "applied/face-apply.json",
           "again": "recheck/face-diagnosis.json"}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("data/output/face"))
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--object", help="the mesh object that holds the face")
    parser.add_argument("--ai-mode", choices=["off", "optional", "required"], default="required",
                        help="off: only diagnose; optional: end `skipped` instead of `failed` "
                             "when no ComfyUI answers")
    parser.add_argument("--max-retries", type=int, default=1, choices=range(4),
                        help="how often to paint again, less freely, when the irises changed "
                             "colour")
    parser.add_argument("--texture-scale", choices=["auto", "1", "2", "4"], default="auto",
                        help="auto: enlarge the texture only when it loses the detail")
    parser.add_argument("--comfyui-url", default=DEFAULT_URL)
    parser.add_argument("--comfyui-models", type=Path)
    parser.add_argument("--workflows", type=Path)
    parser.add_argument("--registry", type=Path)
    parser.add_argument("--allow-unapproved-model", action="store_true")
    parser.add_argument("--describe", default="")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--attempts", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=900.0)
    parser.add_argument("--landmarker-python", type=Path)
    parser.add_argument("--landmarker-model", type=Path)


def add_validate_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the face folder `face run` wrote")
    parser.add_argument("--reviewer", metavar="NAME",
                        help="who looked at review.png and accepts the repair")
    parser.add_argument("--note", default="")


def read(folder: Path, stage: str) -> dict | None:
    path = folder / REPORTS[stage]
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def options(args: argparse.Namespace, *names: str) -> list[str]:
    found = []
    for name in names:
        value = getattr(args, name.replace("-", "_"))
        if value is True:
            found.append(f"--{name}")
        elif value not in (None, False, ""):
            found += [f"--{name}", str(value)]
    return found


def run(args: argparse.Namespace, face_main) -> int:
    source = args.input.expanduser().resolve()
    if not source.is_file():
        print(f"error: Input file not found: {source}", file=sys.stderr)
        return 2
    try:
        blender = find_blender(args.blender)
    except BlenderNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    asset_id = "asset-" + sha256_file(source)[:16]
    folder = args.output_root.expanduser().resolve() / asset_id / "face"
    steps: list[dict] = []

    def step(name: str, *arguments: str, **why) -> int:
        started = datetime.now(timezone.utc)
        code = face_main([name, *arguments])
        steps.append({"command": name, "arguments": [
            "<asset>" if value == str(source) else "<folder>" if value == str(folder) else value
            for value in arguments], "exit_code": code, "seconds": round(
                (datetime.now(timezone.utc) - started).total_seconds(), 1), **why})
        return code
    machine = options(args, "blender", "landmarker-python", "landmarker-model")
    code = step("diagnose", str(source), "--output-root", str(args.output_root), *machine,
                *options(args, "object"))
    if code == 2:
        return 2
    diagnosis = read(folder, "diagnosis")
    paint = diagnosis is not None and args.ai_mode != "off" and any(
        entry["finding"] == "lacks_fine_detail" for entry in diagnosis["findings"])
    if paint:
        code = paint_face(args, folder, step, machine)
        if code == 2:
            return 2
    repair = read(folder, "repair")
    views: list[dict] = []
    if repair is not None and repair["result"]:
        code = apply_painting(args, source, folder, step)
        if code == 2:
            return 2
        applied = read(folder, "applied")
        if applied["result"]:
            views = compare_views(args, blender, source, folder)
            recheck(args, folder, step, machine)
    report = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__}, "asset_id": asset_id,
        "source": {"file_name": source.name, "sha256": sha256_file(source)},
        "ai_mode": args.ai_mode, "steps": steps, "views": views, "approval": None}
    return conclude(folder, report, None)


def paint_face(args: argparse.Namespace, folder: Path, step, machine: list[str]) -> int:
    """`face repair`, and again when the irises came out in another colour: less freely and
    with other seeds, a bounded number of times. The one that changed them least is kept."""
    common = [str(folder), *machine, *options(
        args, "comfyui-url", "comfyui-models", "workflows", "registry",
        "allow-unapproved-model", "describe", "attempts", "timeout")]
    code = step("repair", *common, "--seed", str(args.seed), reason="detail is lacking")
    kept, denoise = folder / "repair", None
    for number in range(1, args.max_retries + 1):
        report = read(folder, "repair")
        if code == 2 or "iris_colour_changed" not in (report or {}).get("review_reasons", ()):
            break
        eyes = next(job for job in report["jobs"] if job["name"] == "eyes")
        denoise = round((denoise or eyes["denoise"]) * LOWER_DENOISE, 3)
        earlier = folder / "repair_before"
        shutil.rmtree(earlier, ignore_errors=True)
        kept.rename(earlier)
        code = step("repair", *common, "--seed", str(args.seed + number * args.attempts),
                    "--denoise", f"eyes={denoise}", reason="the irises changed colour")
        after = read(folder, "repair")
        if code == 2 or not after["result"] or iris_change(after) >= iris_change(report):
            shutil.rmtree(kept, ignore_errors=True)
            earlier.rename(kept)
            return 2 if code == 2 else 1
        shutil.rmtree(earlier)
    return code


def iris_change(report: dict) -> float:
    return max((one["iris_hue_change"] or 0.0 for job in report["jobs"]
                for one in job["attempts"] if one["passed"]), default=0.0)


def apply_painting(args: argparse.Namespace, source: Path, folder: Path, step) -> int:
    """`face apply`, with a larger texture only when the detail does not survive."""
    scales = SCALES if args.texture_scale == "auto" else (int(args.texture_scale),)
    code, reason = 1, "a painting was kept"
    for scale in scales:
        earlier = folder / "applied_before"
        shutil.rmtree(earlier, ignore_errors=True)
        if (folder / "applied").is_dir():
            (folder / "applied").rename(earlier)
        code = step("apply", str(folder), "--source", str(source), "--texture-scale", str(scale),
                    *options(args, "blender"), reason=reason)
        report = read(folder, "applied")
        if earlier.is_dir():
            if code == 2 or not report["result"]:     # too large: the smaller one stands
                shutil.rmtree(folder / "applied", ignore_errors=True)
                earlier.rename(folder / "applied")
                return 1
            shutil.rmtree(earlier)
        if code == 2 or "detail_lost_in_texture" not in report["review_reasons"]:
            break
        reason = "the texture was too coarse for the detail"
    return code


def compare_views(args: argparse.Namespace, blender: Path, source: Path, folder: Path) -> list:
    """The asset drawn as the copy was, the face's landmarks in both, and one picture of
    all for a person. A view that cannot be compared says so."""
    close = read(folder, "regions")["head"]["closeup"]
    before, after = folder / "before", folder / "applied" / "views"
    names = sorted(path.name[:-len("_color.png")] for path in after.glob("*_color.png"))
    names.sort(key=lambda name: name != close["view"])
    directions = face_apply_run.view_directions(read(folder, "regions"))
    job_path, result_path = folder / ".job.json", folder / ".result.json"
    # Beside the logs of `diagnose`, which works in the same folder.
    logs = LogFolder(folder, blender, folder.parents[1], (source.parent, "<source>"), clear=False)
    try:
        job_path.write_text(json.dumps({
            "object": read(folder, "applied")["object"], "size": close["picture_size"],
            "samples": closeup.SAMPLES, "directions": [[name, directions[name]] for name in names],
            "output_dir": str(before), "masks": [], "frame": close["frame"],
            "opaque": "everything"}), encoding="utf-8")
        run_blender_script(blender, script_path("blender_segment.py"), [
            "--action", "views", "--input", str(source), "--output", str(result_path),
            "--job", str(job_path)], timeout_seconds=3600, **logs.keep("before"))
        for path in before.glob("*.npy.gz"):
            path.unlink()
        job_path.write_text(json.dumps({"action": "sheet", "rows": [
            [str(before / f"{name}_color.png") for name in names],
            [str(after / f"{name}_color.png") for name in names]],
            "result": str(folder / SHEET_NAME)}), encoding="utf-8")
        run_blender_script(blender, script_path("blender_face_patch.py"), [
            "--output", str(result_path), "--job", str(job_path)], **logs.keep("sheet"))
    except (BlenderRunError, OSError) as error:
        return [{"view": name, "moved": None, "found_before": None, "found_after": None,
                 "problem": str(error)[-400:]} for name in names]
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    points: dict[str, dict] = {}
    try:
        python = face_landmarks.find(args.landmarker_python, face_landmarks.PYTHON_VARIABLE,
                                     "a Python that has mediapipe", "--landmarker-python")
        model = face_landmarks.find(args.landmarker_model, face_landmarks.MODEL_VARIABLE,
                                    "a model file", "--landmarker-model")
        for key, directory in (("before", before), ("after", after)):
            found = face_landmarks.run_landmarker(python, script_path("face_landmarks.py"), {
                "view_dir": str(directory), "output_dir": str(folder / ".masks"),
                "views": names, "size": close["picture_size"], "model": str(model),
                "min_detection_confidence": 0.5, "min_presence_confidence": 0.5},
                job_path, result_path, **logs.keep(
                    f"landmarks_{key}", (python.parent, "<python>"), (model.parent, "<model>")))
            points[key] = {view["view"]: view["points"] for view in found["views"]}
    except face_landmarks.LandmarkError as error:
        return [{"view": name, "moved": None, "found_before": None, "found_after": None,
                 "problem": str(error)} for name in names]
    finally:
        shutil.rmtree(folder / ".masks", ignore_errors=True)
    return [{"view": name, "moved": drift(points["before"][name], points["after"][name])["moved"],
             "found_before": points["before"][name] is not None,
             "found_after": points["after"][name] is not None, "problem": None}
            for name in names]


def recheck(args: argparse.Namespace, folder: Path, step, machine: list[str]) -> None:
    """The repaired copy, diagnosed as if it were any other asset."""
    out = folder / ".recheck"
    shutil.rmtree(out, ignore_errors=True)
    step("diagnose", str(folder / "applied" / face_apply_run.BLEND_NAME), "--output-root",
         str(out), *machine, "--object", read(folder, "applied")["object"],
         reason="the repaired copy is diagnosed anew")
    (folder / "recheck").mkdir(exist_ok=True)
    for path in out.glob("*/face/face-*.json"):
        shutil.copyfile(path, folder / "recheck" / path.name)
    for path in out.glob("*/face/logs"):
        shutil.copytree(path, folder / "recheck" / path.name, dirs_exist_ok=True)
    shutil.rmtree(out, ignore_errors=True)


def files_of(folder: Path) -> dict[str, str]:
    return {path.relative_to(folder).as_posix(): sha256_file(path)
            for path in sorted(folder.rglob("*"))
            if path.is_file() and path.name != REPORT_NAME and not path.name.startswith(".")}


def conclude(folder: Path, report: dict, reviewer: str | None) -> int:
    reports = {stage: read(folder, stage) for stage in REPORTS}
    found = verdict(reports["regions"], reports["diagnosis"], reports["repair"],
                    reports["applied"], report["views"], reports["again"], report["ai_mode"],
                    reviewer)
    good = found["status"] in ("succeeded", "partially_succeeded")
    applied = reports["applied"] or {}
    report.update(found, result=f"applied/{applied['result']}" if applied.get("result")
                  and found["status"] != "failed" else None,
                  review_sheet=SHEET_NAME if (folder / SHEET_NAME).is_file() else None,
                  review_required=not good, files=files_of(folder))
    write_json(folder / REPORT_NAME, report)
    print(f"Face run: {found['status']}")
    for title, key in (("Failed", "hard_fails"), ("Cannot succeed yet", "blocked_by"),
                       ("Look at", "review_reasons")):
        if found[key]:
            print(f"  {title}: {', '.join(found[key])}")
    if found["status"] == "review_required" and report["review_sheet"]:
        print(f"  Before above, after below: {folder / SHEET_NAME}")
    print(f"Report: {folder / REPORT_NAME}")
    return 0 if good else 1


def validate(args: argparse.Namespace) -> int:
    """Check that a run's folder is as it was left, judge it again, and take a person's word
    for what only a person can see."""
    folder = args.folder.expanduser().resolve()
    try:
        report = json.loads((folder / REPORT_NAME).read_text(encoding="utf-8"))
        files = files_of(folder)
    except (OSError, json.JSONDecodeError) as error:
        print(f"error: {folder} is not a folder `face run` wrote: {error}", file=sys.stderr)
        return 2
    if files != report["files"]:
        changed = sorted(name for name in files.keys() | report["files"].keys()
                         if files.get(name) != report["files"].get(name))
        print(f"error: Changed since the run: {', '.join(changed[:8])}. Run it again.",
              file=sys.stderr)
        return 2
    reviewer = (args.reviewer or "").strip() or None
    if reviewer:
        report["approval"] = {"reviewer": reviewer, "note": args.note,
                              "at": datetime.now(timezone.utc).isoformat(),
                              "result_sha256": files.get(report["result"] or "")}
    elif report["approval"]:
        reviewer = report["approval"]["reviewer"]
    return conclude(folder, report, reviewer)

