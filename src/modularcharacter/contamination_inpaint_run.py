"""`python -m modularcharacter texture-contamination inpaint <folder> --source <asset>`.

Asks an image model on a ComfyUI of this machine to paint the regions `repair` had no clean
place to copy for. Each is painted in a close-up in which its stain is already covered. The
paintings are kept in `<folder>/inpaint/`; nothing is put into the asset. `repair
--inpainted` lays those on the surface that fitted, always the same ones, so that what a
person accepts is what they looked at. Optional: everything else works without a model.
See docs/TEXTURE_CONTAMINATION.md.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from dataclasses import asdict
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
from modularcharacter.contamination_repair_run import (
    FOLDER as REPAIR_FOLDER, INSPECTION_NAME, PAINT_FOLDER, PAINT_REPORT_NAME,
    REPORT_NAME as REPAIR_REPORT_NAME, inputs_of, region_numbers, search_job,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.materials.registry import RegistryError, check_models, load_registry
from modularcharacter.core.materials.workflow import (
    WorkflowError, fill_workflow, load_workflow, models_used,
)
from modularcharacter.core.texture_contamination import (
    JudgeParameters, judge_painting, to_paint,
)
from modularcharacter.face_repair_run import (
    CONFIG, MAX_ATTEMPTS, MODELS_VARIABLE, hashes_of, load_contract,
)

SCHEMA_VERSION = "1.0"
WORKFLOW = "contamination_inpaint"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the folder `inspect` wrote")
    parser.add_argument("--source", type=Path, required=True,
                        help="the asset that was inspected; only read")
    parser.add_argument("--labels", type=Path, required=True,
                        help="the label file `inspect` was given, or the folder of `segment`")
    parser.add_argument("--regions", type=region_numbers, metavar="ID,ID",
                        help="only these, whether or not `repair` could fill them; without "
                             "it those it had no clean place for")
    parser.add_argument("--describe", default="", metavar="WORDS",
                        help='what the material is, added to every prompt: "red velvet cape"')
    parser.add_argument("--denoise", type=float, help="how freely to paint, above 0 and at "
                        "most 1, instead of the workflow's own")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--attempts", type=int, default=2,
                        help="paintings per region, with the next seed each, until one fits")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per painting")
    parser.add_argument("--comfyui-url", default=DEFAULT_URL,
                        help="a ComfyUI on this machine; another is refused")
    parser.add_argument("--comfyui-models", type=Path,
                        help="its models folder, to check the model files' hashes "
                             f"(or {MODELS_VARIABLE})")
    parser.add_argument("--workflows", type=Path,
                        default=CONFIG / "contamination_workflows.json")
    parser.add_argument("--registry", type=Path, default=CONFIG / "models.json")
    parser.add_argument("--allow-unapproved-model", action="store_true",
                        help="a trial with a model whose license nobody approved yet")
    parser.add_argument("--blender", type=Path)


def wanted(folder: Path, inspection: dict, chosen: list[int] | None,
           parameters: JudgeParameters) -> list[dict]:
    """The regions to paint. Raises ValueError when no repair says which those are."""
    said = {region["id"]: {"reasons": []} for region in inspection["regions"]}
    if chosen is None:
        path = folder / REPAIR_FOLDER / REPAIR_REPORT_NAME
        try:
            repaired = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Run `repair` first: it says which regions have no clean place "
                             "to copy from. Or name them with --regions.") from error
        if repaired["inspection"]["sha256"] != sha256_file(folder / INSPECTION_NAME):
            raise ValueError("The repair is of another inspection; run `repair` again.")
        said = {region["id"]: region for region in repaired["regions"]}
    return [region for region in inspection["regions"] if to_paint(
        region, said[region["id"]], None if chosen is None else region["id"] in chosen,
        parameters)]


def inpaint(args: argparse.Namespace) -> int:
    judging = JudgeParameters()
    try:
        if not 1 <= args.attempts <= MAX_ATTEMPTS:
            raise ValueError(f"--attempts must be from 1 to {MAX_ATTEMPTS}.")
        if args.timeout <= 0 or args.seed < 0:
            raise ValueError("--timeout must be positive and --seed not negative.")
        if args.denoise is not None and not 0.0 < args.denoise <= 1.0:
            raise ValueError("--denoise must be above 0 and at most 1.")
        folder, source, labels, found = inputs_of(args)
        regions = wanted(folder, found, args.regions, judging)
        client = ComfyUIClient(args.comfyui_url)
        contract, contract_hash = load_contract(args.workflows, ("clothing", "body"))
        settings = dict(contract["workflows"][WORKFLOW])
        registry = load_registry(args.registry)
        blender = find_blender(args.blender)
    except KeyError as error:
        print(f"error: {args.workflows.name} has no workflow {error}.", file=sys.stderr)
        return 2
    except (ValueError, OSError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    settings["denoise"] = args.denoise or settings["denoise"]
    out = folder / PAINT_FOLDER
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    logs = LogFolder(out, blender, out.parents[2], (source.parent, "<source>"))
    entries = [{"id": region["id"], "lies_on": region["lies_on"],
                "area_ratio": region["area_ratio"], "refused": None, "closeup": None,
                "prompt": None, "negative_prompt": None, "attempts": [], "accepted": None,
                "file": None} for region in regions]
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "asset_id": found["asset_id"], "source": {**found["source"], "unchanged": None},
        "object": found["object"],
        "inspection": {"sha256": sha256_file(folder / INSPECTION_NAME),
                       "labels_sha256": found["labels"]["sha256"]},
        "status": "failed", "ai_stage": "not_run", "messages": [],
        "workflow": {"name": WORKFLOW, "file": args.workflows.name, "sha256": contract_hash,
                     "graph": settings["file"], "graph_sha256": None,
                     **{key: settings[key] for key in ("version", "size", "steps", "cfg",
                                                       "denoise", "grain")}},
        "server": None, "models": [], "parameters": {"judge": asdict(judging)},
        "regions": entries, "applied_to_asset": False, "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        report["source"]["unchanged"] = sha256_file(source) == found["source"]["sha256"]
        if not report["source"]["unchanged"]:
            status, messages = "failed", ["The source file changed during the run."]
        if status != "painted":      # nothing of a broken run is laid on the asset later
            for entry in entries:
                entry.update(accepted=None, file=None)
        report.update(status=status, messages=messages)
        report["files"] = {path.relative_to(out).as_posix(): sha256_file(path)
                           for path in sorted(out.rglob("*"))
                           if path.is_file() and not path.name.startswith(".")}
        write_json(out / PAINT_REPORT_NAME, report)
        print(f"Texture inpainting: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {out / PAINT_REPORT_NAME}")
        return 0 if status in ("painted", "nothing_to_paint") else 1

    def run(job: dict) -> dict:
        job_path, result_path = out / ".job.json", out / ".result.json"
        try:
            job_path.write_text(json.dumps({
                **search_job(found, source, labels, out), "size": settings["size"], **job}),
                encoding="utf-8")
            run_blender_script(blender, script_path("blender_contamination_paint.py"), [
                "--output", str(result_path), "--job", str(job_path)], timeout_seconds=3600,
                **logs.keep(job["action"]))
            made = json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)
        if made["status"] == "refused":
            raise ValueError(made["reason"])
        return made

    if not entries:
        return finish("nothing_to_paint", ["No region needs an image model, or none it could "
                                           "paint safely was chosen."])
    try:
        # Asked first: without a server or an approved model nothing else is worth doing.
        report["server"] = client.system_stats().get("system", {})
        workflow, report["workflow"]["graph_sha256"] = load_workflow(
            args.workflows.parent / settings["file"])
        used = models_used(workflow)
        models = args.comfyui_models or (Path(os.environ[MODELS_VARIABLE])
                                         if os.environ.get(MODELS_VARIABLE) else None)
        report["models"] = check_models(
            used, registry, hashes_of({entry["name"] for entry in used}, models),
            allow_pending=args.allow_unapproved_model)
        if lacking := client.lacking(workflow):
            raise ComfyUIError("This ComfyUI lacks " + ", ".join(lacking) + ".")
        report["ai_stage"] = "failed"
        by_id = {entry["id"]: entry for entry in entries}
        for made in run({"action": "prepare", "regions": list(by_id),
                         "grain": settings["grain"]})["regions"]:
            entry = by_id[made["id"]]
            entry["refused"] = made["refused"]
            if not made["refused"]:
                entry["closeup"] = {key: made[key] for key in ("center", "direction", "width",
                                                               "painted_share")}
        sent = {}
        for number in range(args.attempts):
            left = [entry for entry in entries
                    if not entry["refused"] and entry["accepted"] is None]
            for entry in left:
                name = f"region_{entry['id']:03d}"
                if entry["id"] not in sent:
                    words = contract["prompts"][entry["lies_on"]]
                    entry["prompt"] = ", ".join(part for part in (
                        args.describe.strip(), words["positive"]) if part)
                    entry["negative_prompt"] = words["negative"]
                    sent[entry["id"]] = [client.upload_image(
                        out / f"{name}_{kind}.png", f"{report['asset_id']}_{name}_{kind}.png")
                        for kind in ("input", "mask")]
                seed, started = args.seed + number, time.monotonic()
                image, mask = sent[entry["id"]]
                prompt_id = client.queue(fill_workflow(workflow, {
                    "{{image}}": image, "{{mask}}": mask, "{{prompt}}": entry["prompt"],
                    "{{negative_prompt}}": entry["negative_prompt"], "{{seed}}": seed,
                    "{{denoise}}": settings["denoise"], "{{steps}}": settings["steps"],
                    "{{cfg}}": settings["cfg"]}))
                images = client.output_images(client.wait(prompt_id,
                                                          timeout_seconds=args.timeout))
                if len(images) != 1:
                    raise ComfyUIError(f"The workflow saved {len(images)} images, not one.")
                painted = client.download(images[0], out / f"{name}_{seed}.png")
                entry["attempts"].append({
                    "seed": seed, "prompt_id": prompt_id, "file": painted.name,
                    "seconds": round(time.monotonic() - started, 1), "fit": None,
                    "rejected": []})
            if not left:
                break
            weighed = run({"action": "weigh", "paintings": [
                {"id": entry["id"], "file": str(out / entry["attempts"][-1]["file"])}
                for entry in left]})["paintings"]
            for entry, result in zip(left, weighed, strict=True):
                attempt = entry["attempts"][-1]
                attempt["fit"] = result["fit"]
                attempt["rejected"] = (["unusable: " + result["refused"]] if result["refused"]
                                       else judge_painting(result["fit"], judging))
                if not attempt["rejected"]:
                    entry.update(accepted=attempt["seed"], file=attempt["file"])
    except ComfyUIUnavailable as error:
        report["ai_stage"] = "unavailable"
        return finish("unavailable", [str(error), "Nothing was painted."])
    except RegistryError as error:
        report["ai_stage"] = "blocked"
        return finish("failed", [str(error)])
    except (ComfyUIError, WorkflowError, BlenderRunError, OSError, json.JSONDecodeError,
            KeyError, ValueError) as error:
        return finish("failed", [f"The inpainting failed: {error}"])
    done = [entry["id"] for entry in entries if entry["accepted"] is not None]
    report["ai_stage"] = "completed" if len(done) == len(entries) else "partial"
    messages = [f"painted: {len(done)}, not: {len(entries) - len(done)}"]
    for entry in entries:
        if entry["refused"]:
            messages.append(f"region {entry['id']}: {entry['refused']}")
        elif entry["accepted"] is None:
            messages.append(f"region {entry['id']}: no painting fitted ("
                            + "; ".join(", ".join(one["rejected"]) for one in entry["attempts"])
                            + ")")
    if not done:
        return finish("failed", messages)
    messages.append("Lay them on a copy with `repair --inpainted`, then look at its pictures.")
    return finish("painted", messages)
