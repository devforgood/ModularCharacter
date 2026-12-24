"""`python -m modularcharacter face repair <face folder>`: paint what a diagnosed face lacks.

Takes the folder `face diagnose` wrote. Parts without fine detail are painted anew by an
image model on a ComfyUI of this machine, in the close-up picture of the face's colours,
inside an outline of each part. The result is a picture, `repair/repaired.png`: it is not
put into the asset's texture, and a person has to look at it. See docs/FACE_REPAIR.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.comfyui.client import (
    DEFAULT_URL, ComfyUIClient, ComfyUIError, ComfyUIUnavailable,
)
from modularcharacter.adapters.vision import face_landmarks
from modularcharacter.core.face_repair.plan import (
    MAX_IRIS_CHANGE, PlanError, drift, judge, plan_repair,
)
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.materials.registry import RegistryError, check_models, load_registry
from modularcharacter.core.materials.workflow import (
    WorkflowError, fill_workflow, load_workflow, models_used,
)

REPORT_NAME = "face-repair.json"
SCHEMA_VERSION = "1.0"
CONFIG = Path(__file__).resolve().parents[2] / "config" / "comfyui"
MODELS_VARIABLE = "COMFYUI_MODELS"
MAX_ATTEMPTS = 8
SETTINGS = {"version", "file", "size", "steps", "cfg", "denoise", "grain"}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the folder `face diagnose` wrote")
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--comfyui-url", default=DEFAULT_URL,
                        help="a ComfyUI on this machine; another is refused")
    parser.add_argument("--comfyui-models", type=Path,
                        help="its models folder, to check the model files' hashes "
                             f"(or {MODELS_VARIABLE})")
    parser.add_argument("--workflows", type=Path, default=CONFIG / "face_workflows.json")
    parser.add_argument("--registry", type=Path, default=CONFIG / "models.json")
    parser.add_argument("--allow-unapproved-model", action="store_true",
                        help="a trial with a model whose license nobody approved yet")
    parser.add_argument("--describe", default="", metavar="WORDS",
                        help='who this is, added to every prompt: "a bearded old sailor"')
    parser.add_argument("--part", action="append", choices=["skin", "eyes", "lips"],
                        help="only this job of those the diagnosis asks for; repeatable")
    parser.add_argument("--denoise", action="append", default=[], metavar="JOB=VALUE", help=(
        "how freely to paint a job (skin, eyes, lips), instead of the workflow's own: "
        "lower keeps more of what is there, such as the colour of an eye"))
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--attempts", type=int, default=2,
                        help="paintings per job, with the next seed each, until one has "
                             "the detail of a face")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per painting")
    parser.add_argument("--landmarker-python", type=Path)
    parser.add_argument("--landmarker-model", type=Path)


def read_denoise(given: list[str]) -> dict[str, float]:
    found = {}
    for entry in given:
        name, _, value = entry.partition("=")
        try:
            found[name] = float(value)
        except ValueError:
            found[name] = 0.0
        if name not in ("skin", "eyes", "lips") or not 0.0 < found[name] <= 1.0:
            raise ValueError(f"--denoise {entry}: expected skin, eyes or lips, =, and a number "
                             "above 0 and at most 1.")
    return found


def read_diagnosis(folder: Path) -> dict:
    """What `face diagnose` left, checked to be what it wrote. Raises ValueError."""
    try:
        regions = json.loads((folder / "face-regions.json").read_text(encoding="utf-8"))
        if not (folder / "face-diagnosis.json").is_file():
            raise ValueError(f"{folder} holds no diagnosis; run `face diagnose` first.")
        diagnosis = json.loads((folder / "face-diagnosis.json").read_text(encoding="utf-8"))
        labels = json.loads((folder / "face-region-labels.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"{folder} is not a folder `face diagnose` wrote: {error}") from error
    view = diagnosis["view"]
    names = {"picture": f"closeup/{view}_albedo.png", "faces": f"closeup/{view}_faces.npy.gz"}
    for name in (*names.values(), "face-diagnosis.json", "face-region-labels.json"):
        path = folder / name
        if not path.is_file() or sha256_file(path) != regions["files"].get(name):
            raise ValueError(f"{name} is not as `face diagnose` left it; run it again.")
    return {"regions": regions, "diagnosis": diagnosis, "labels": labels["regions"],
            **{key: folder / name for key, name in names.items()}}


def load_contract(path: Path, prompts: tuple[str, ...] = ("eyes", "lips", "skin")
                  ) -> tuple[dict, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for name, entry in data["workflows"].items():
            if missing := SETTINGS - set(entry):
                raise WorkflowError(f"{name} in {path.name} lacks {', '.join(sorted(missing))}.")
            if not 0.0 < entry["denoise"] <= 1.0 or entry["size"] % 8:
                raise WorkflowError(f"{name}: denoise is above 0 and at most 1, size a "
                                    "multiple of 8.")
        if lacking := set(prompts) - set(data["prompts"]):
            raise WorkflowError(f"{path.name} needs prompts for {', '.join(sorted(lacking))}.")
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise WorkflowError(f"Cannot use {path}: {error}") from error
    return data, sha256_file(path)


def hashes_of(names, folder: Path | None) -> dict[str, str | None]:
    """SHA-256 of model files found under a models folder; None for one not found."""
    found: dict[str, str | None] = {}
    for name in names:
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        path = next((path for path in sorted(folder.rglob(base)) if path.is_file()),
                    None) if folder else None
        found[name] = sha256_file(path) if path else None
    return found


def repair(args: argparse.Namespace) -> int:
    folder = args.folder.expanduser().resolve()
    try:
        if not 1 <= args.attempts <= MAX_ATTEMPTS:
            raise ValueError(f"--attempts must be from 1 to {MAX_ATTEMPTS}.")
        denoise = read_denoise(args.denoise)
        if args.timeout <= 0 or args.seed < 0:
            raise ValueError("--timeout must be positive and --seed not negative.")
        given = read_diagnosis(folder)
        blender = find_blender(args.blender)
        client = ComfyUIClient(args.comfyui_url)
        contract, contract_hash = load_contract(args.workflows)
        registry = load_registry(args.registry)
    except (ValueError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    out = folder / "repair"
    shutil.rmtree(out, ignore_errors=True)
    shutil.rmtree(folder / "applied", ignore_errors=True)   # made from an earlier painting
    out.mkdir()
    logs = LogFolder(out, blender, out.parents[2])
    diagnosis = given["diagnosis"]
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "asset_id": diagnosis["asset_id"], "source": diagnosis["source"],
        "object": diagnosis["object"], "view": diagnosis["view"], "status": "failed",
        "ai_stage": "not_run", "review_required": True, "review_reasons": [],
        "workflows": {"file": args.workflows.name, "sha256": contract_hash},
        "server": None, "models": [], "jobs": [], "left": [], "landmarks": None,
        "result": None, "applied_to_asset": False, "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        report["status"] = status
        report["review_required"] = status != "nothing_to_repair"
        report["files"] = {path.relative_to(out).as_posix(): sha256_file(path)
                           for path in sorted(out.rglob("*"))
                           if path.is_file() and not path.name.startswith(".")}
        write_json(out / REPORT_NAME, report)
        print(f"Face repair: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {out / REPORT_NAME}")
        return 0 if status == "nothing_to_repair" else 1

    def patch(action: str, job: dict, picture: Path, **more) -> dict:
        job_path, result_path = out / ".job.json", out / ".result.json"
        try:
            job_path.write_text(json.dumps({
                "action": action, "picture": str(picture),
                "original": str(given["picture"]), "faces": str(given["faces"]),
                "regions": given["labels"], "groups": job["groups"], "keep": job["keep"],
                **{key: str(value) if isinstance(value, Path) else value
                   for key, value in more.items()}}), encoding="utf-8")
            run_blender_script(blender, script_path("blender_face_patch.py"),
                               ["--output", str(result_path), "--job", str(job_path)],
                               **logs.keep(action))
            return json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

    try:
        plan = plan_repair(diagnosis, given["regions"]["review_reasons"])
    except PlanError as error:
        report["review_reasons"].append("regions_not_trusted")
        return finish("failed", [str(error)])
    report["left"] = plan["left"]
    jobs = [job for job in plan["jobs"] if not args.part or job["name"] in args.part]
    if not jobs:
        return finish("nothing_to_repair", ["No part of this face lacks fine detail."
                                            if not plan["jobs"] else
                                            "None of the parts asked for lacks fine detail."])
    picture, messages = given["picture"], []
    try:
        report["server"] = client.system_stats().get("system", {})
        workflows = {name: load_workflow(args.workflows.parent / contract["workflows"][name]["file"])
                     for name in {job["workflow"] for job in jobs}}
        used = [entry for workflow, _ in workflows.values() for entry in models_used(workflow)]
        models = args.comfyui_models or (Path(os.environ[MODELS_VARIABLE])
                                         if os.environ.get(MODELS_VARIABLE) else None)
        report["models"] = check_models(
            used, registry, hashes_of({entry["name"] for entry in used}, models),
            allow_pending=args.allow_unapproved_model)
        for workflow, _ in workflows.values():
            if lacking := client.lacking(workflow):
                raise ComfyUIError("This ComfyUI lacks " + ", ".join(lacking) + ".")
        report["ai_stage"] = "failed"
        for job in jobs:
            settings = dict(contract["workflows"][job["workflow"]])
            settings["denoise"] = denoise.get(job["name"], settings["denoise"])
            workflow, workflow_hash = workflows[job["workflow"]]
            words = contract["prompts"][job["name"]]
            prompt = ", ".join(part for part in (args.describe.strip(), words["positive"]) if part)
            image, mask = (out / f"{job['name']}_{kind}.png" for kind in ("input", "mask"))
            made = {"name": job["name"], "parts": job["parts"], "workflow": job["workflow"],
                    "workflow_version": settings["version"], "workflow_sha256": workflow_hash,
                    "size": settings["size"], "steps": settings["steps"], "cfg": settings["cfg"],
                    "denoise": settings["denoise"], "grain": settings["grain"], "prompt": prompt,
                    "negative_prompt": words["negative"], "painted_share": 0.0, "window": None,
                    "covered": [],
                    "accepted": None, "attempts": []}
            report["jobs"].append(made)
            cut = patch("prepare", job, picture, size=settings["size"],
                        grain=settings["grain"], image=image, mask=mask)
            made.update(painted_share=cut["painted_share"], window=cut.get("window"),
                        covered=cut["covered"])
            if cut["covered"]:
                messages.append("Left out, something covers it: " + ", ".join(cut["covered"]))
            if not cut["painted_share"]:
                messages.append(f"{job['name']}: its outline is too small to paint in.")
                continue
            sent = [client.upload_image(path, f"{report['asset_id']}_{path.name}")
                    for path in (image, mask)]
            for number in range(args.attempts):
                seed, started = args.seed + number, time.monotonic()
                prompt_id = client.queue(fill_workflow(workflow, {
                    "{{image}}": sent[0], "{{mask}}": sent[1], "{{prompt}}": prompt,
                    "{{negative_prompt}}": words["negative"], "{{seed}}": seed,
                    "{{denoise}}": settings["denoise"], "{{steps}}": settings["steps"],
                    "{{cfg}}": settings["cfg"]}))
                images = client.output_images(client.wait(prompt_id,
                                                          timeout_seconds=args.timeout))
                if len(images) != 1:
                    raise ComfyUIError(f"The workflow saved {len(images)} images, not one.")
                painted = client.download(images[0], out / f"{job['name']}_{seed}_painted.png")
                candidate = out / f"{job['name']}_{seed}_composite.png"
                laid = patch("composite", job, picture, size=settings["size"], painted=painted,
                             result=candidate)
                if laid["max_change_outside_mask"] > 0.5 / 255:
                    raise ComfyUIError("The composite differs from the picture outside the mask.")
                passed = judge(job["name"], laid["fine_after"])
                made["attempts"].append({
                    "seed": seed, "prompt_id": prompt_id,
                    "seconds": round(time.monotonic() - started, 1),
                    "painted_file": painted.name, "composite_file": candidate.name,
                    "painted_size": laid["painted_size"],
                    "max_change_outside_mask": laid["max_change_outside_mask"],
                    "mean_change_inside_mask": laid["mean_change_inside_mask"],
                    **{key: laid[key] for key in ("fine_before", "fine_after", "colour_before",
                                                  "colour_after", "iris_hue_change")},
                    "passed": passed})
                if passed:
                    made["accepted"], picture = seed, candidate
                    break
            messages.append(f"{job['name']}: " + (
                f"painted with seed {made['accepted']}." if made["accepted"] is not None
                else f"no painting of {args.attempts} had the detail of a face; left as it was."))
    except ComfyUIUnavailable as error:
        report["ai_stage"] = "unavailable"
        return finish("unavailable", [str(error), "Nothing was painted."])
    except RegistryError as error:
        report["ai_stage"] = "blocked"
        report["review_reasons"].append("model_not_approved")
        return finish("failed", [str(error)])
    except (ComfyUIError, WorkflowError, BlenderRunError, OSError, json.JSONDecodeError,
            KeyError, ValueError) as error:
        return finish("failed", [f"The repair failed: {error}"])
    done = [job for job in report["jobs"] if job["accepted"] is not None]
    if not done:
        return finish("failed", messages)
    report["ai_stage"] = "completed" if len(done) == len(report["jobs"]) else "partial"
    shutil.copyfile(picture, out / "repaired.png")
    report["result"] = "repaired.png"
    report["landmarks"], note = compare_landmarks(args, given["picture"], picture, out,
                                                   logs)
    if note:
        messages.append(note)
    report["review_reasons"] = [name for name, met in (
        ("painted_by_an_image_model", True),
        ("regions_need_review", bool(given["regions"]["review_reasons"])),
        ("not_every_part_repaired", report["ai_stage"] == "partial"),
        ("artifacts_left", bool(report["left"])),
        ("iris_colour_changed", any(
            (one["iris_hue_change"] or 0.0) > MAX_IRIS_CHANGE for job in done
            for one in job["attempts"] if one["passed"])),
        ("face_moved", report["landmarks"]["passed"] is False),
        ("face_not_compared", report["landmarks"]["passed"] is None),
        ("model_not_approved", any(entry["status"] != "approved" for entry in report["models"])),
        ("model_file_not_verified", any(not entry["file_verified"]
                                        for entry in report["models"]))) if met]
    messages.append("A person has to look at repaired.png: " + ", ".join(report["review_reasons"]))
    return finish("needs_review", messages)


def compare_landmarks(args, before: Path, after: Path, out: Path,
                      logs: LogFolder) -> tuple[dict, str | None]:
    """Whether the face is still the same shape, by the model that found it."""
    views = out / ".views"
    try:
        python = face_landmarks.find(args.landmarker_python, face_landmarks.PYTHON_VARIABLE,
                                     "a Python that has mediapipe", "--landmarker-python")
        model = face_landmarks.find(args.landmarker_model, face_landmarks.MODEL_VARIABLE,
                                    "a model file", "--landmarker-model")
        views.mkdir()
        for name, path in (("before", before), ("after", after)):
            shutil.copyfile(path, views / f"{name}_color.png")
        found = face_landmarks.run_landmarker(python, script_path("face_landmarks.py"), {
            "view_dir": str(views), "output_dir": str(views / "masks"),
            "views": ["before", "after"], "size": 1024, "model": str(model),
            "min_detection_confidence": 0.5, "min_presence_confidence": 0.5},
            out / ".job.json", out / ".result.json",
            **logs.keep("landmarks", (python.parent, "<python>"), (model.parent, "<model>")))
        points = [view["points"] for view in found["views"]]
        return {**drift(*points), "found_before": points[0] is not None,
                "found_after": points[1] is not None}, None
    except (face_landmarks.LandmarkError, OSError) as error:
        return {**drift(None, None), "found_before": None, "found_after": None}, (
            f"The face was not compared with what it was: {error}")
    finally:
        shutil.rmtree(views, ignore_errors=True)
