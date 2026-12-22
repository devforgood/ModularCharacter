"""CLI for local Blender material inventory and profile-based PBR refinement."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.materials.profiles import (
    MaterialProfileError, load_profile, profile_path,
)
from modularcharacter.adapters.comfyui.client import (
    DEFAULT_URL, ComfyUIClient, ComfyUIError, ComfyUIUnavailable,
)
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.materials.workflow import (
    WorkflowError, fill_workflow, load_workflow, models_used,
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter material")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("inspect", "refine", "validate"):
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
            command.add_argument("--workflow", type=Path, help=(
                "Full mode: a ComfyUI workflow in API format with {{image}} and {{mask}} inputs."))
            command.add_argument("--comfyui-url", default=DEFAULT_URL)
            command.add_argument("--allow-remote-comfyui", action="store_true", help=(
                "Send the textures to a ComfyUI server that is not on this machine."))
            command.add_argument("--comfyui-timeout", type=float, default=1800.0,
                                 help="Seconds to wait for one texture.")
            command.add_argument("--prompt", help="Full mode: overrides the profile's prompt.")
            command.add_argument("--negative-prompt")
            command.add_argument("--seed", type=int, default=0)
            command.add_argument("--mask-expand", type=int, default=4, help=(
                "Texels by which the mask reaches past the material's UV islands."))
            command.add_argument("--mask-feather", type=int, default=4,
                                 help="Texels over which the mask's edge fades.")
            command.add_argument("--bake", action="store_true", help=(
                "Bake base colour, roughness and normal of each refined material to files."))
            command.add_argument("--bake-size", type=int, help=(
                "Side of the baked textures in texels. Default: the material's largest image."))
    return parser


MANIFEST_SCHEMA_VERSION = "1.3"
VALIDATION_SCHEMA_VERSION = "1.0"
BAKE_DIR = "textures"
AI_DIR = "ai"


def generate_textures(client: ComfyUIClient, workflow: dict, entries: list[dict],
                      directory: Path, asset_id: str, values: dict, timeout: float) -> None:
    """Have ComfyUI repaint the base colour of every entry that has an input for it.

    Adds entry["ai_job"] with what was asked and what came back.
    """
    for entry in entries:
        made = entry.get("ai_input")
        if not made:
            continue
        stem = made["base_color_file"].split("_")[0]
        uploaded = {
            "{{image}}": client.upload_image(directory / made["base_color_file"],
                                             f"{asset_id}_{made['base_color_file']}"),
            "{{mask}}": client.upload_image(directory / made["mask_file"],
                                            f"{asset_id}_{made['mask_file']}"),
        }
        prompt_id = client.queue(fill_workflow(workflow, {**values, **uploaded}))
        images = client.output_images(client.wait(prompt_id, timeout_seconds=timeout))
        if len(images) != 1:
            raise ComfyUIError(f"The workflow saved {len(images)} images for "
                               f"{entry['source_material']}; exactly one is needed.")
        generated = client.download(images[0], directory / f"{stem}_generated.png")
        entry["ai_job"] = {"prompt_id": prompt_id, "generated_file": generated.name,
                           "composite_file": f"{stem}_composite.png"}


def validate_refinement(args) -> int:
    """Check a finished refinement against its source and its manifest.

    Exit codes: 0 every check passed, 1 a check failed, 2 there is nothing to check.
    """
    try:
        source = args.input.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Input file not found: {source}")
        source_hash = _sha256(source)
        workspace = (args.output_root.expanduser().resolve() / ("asset-" + source_hash[:16])
                     / "materials")
        manifest_path = workspace / "material-manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(
                f"No material manifest in {workspace}; run `material refine` on this file first.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("operation") != "refine" or not manifest.get("output"):
            raise ValueError("The last material run in this workspace kept no refined file "
                             f"(operation {manifest.get('operation')}, status "
                             f"{manifest.get('status')}); there is nothing to validate.")
        blender = find_blender(args.blender)
        script = script_path("blender_material.py")
    except (FileNotFoundError, ValueError, json.JSONDecodeError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    checks: dict = {}
    recorded = manifest["source"]["sha256"]
    checks["source_unchanged"] = _check(
        [] if recorded == source_hash else ["the source file is not the file that was refined"])
    wrong = [f"{name} is missing" if not (workspace / name).is_file()
             else f"{name} has changed since the run"
             for name, sha256 in (manifest.get("files") or {}).items()
             if not (workspace / name).is_file() or _sha256(workspace / name) != sha256]
    checks["files_unchanged"] = _check(wrong)
    job_path, result_path = workspace / ".validate-job.json", workspace / ".validate-result.json"
    blender_version = None
    if not (workspace / manifest["output"]).is_file():
        checks["refined_file"] = _check([f"{manifest['output']} is missing"])
    else:
        job_path.write_text(json.dumps({
            "manifest": manifest, "workspace": str(workspace),
            "refined": str(workspace / manifest["output"])}), encoding="utf-8")
        try:
            run_blender_script(blender, script, ["--input", str(source), "--action", "validate",
                                                 "--job", str(job_path),
                                                 "--output", str(result_path)],
                               timeout_seconds=1800)
            measured = json.loads(result_path.read_text(encoding="utf-8"))
            checks.update(measured["checks"])
            blender_version = measured["blender"]
        except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
            checks["refined_file"] = _check([f"it could not be checked in Blender: {error}"])
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)
    status = "failed" if any(c["result"] == "failed" for c in checks.values()) else "passed"
    report = {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {"file_name": source.name, "sha256": source_hash},
        "manifest_sha256": _sha256(manifest_path),
        "refinement_status": manifest["status"], "ai_stage": manifest["ai_stage"],
        "blender_version": blender_version,
        "status": status, "checks": checks,
        # Passing says the files are what the manifest says. It says nothing of how they look.
        "review_required": status != "passed" or bool(manifest.get("review_required")),
    }
    report_path = workspace / "validation.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    print(f"Material validate: {status}")
    for name, outcome in checks.items():
        for finding in outcome["findings"]:
            print(f"  {outcome['result']} {name}: {finding}")
    print(f"Report: {report_path}")
    return 0 if status == "passed" else 1


def _check(findings: list[str]) -> dict:
    return {"result": "failed" if findings else "passed", "findings": findings}


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 done, 1 the run failed or was not done in full, 2 bad input."""
    args = build_parser().parse_args(argv)
    if args.action == "validate":
        return validate_refinement(args)
    workflow = workflow_hash = client = None
    try:
        source = args.input.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Input file not found: {source}")
        if source.suffix.lower() not in IMPORT_EXTENSIONS and source.suffix.lower() != ".blend":
            raise ValueError(f"Unsupported input format: {source.suffix}")
        refining = args.action == "refine"
        full = refining and args.mode == "full"
        profile = load_profile(args.profile) if refining else None
        if full:
            if args.workflow is None:
                raise ValueError("Full mode needs --workflow: a ComfyUI workflow in API format. "
                                 "See config/comfyui/inpaint_base_color.example.json.")
        if refining and args.bake_size is not None and not 16 <= args.bake_size <= 8192:
            raise ValueError("--bake-size must be between 16 and 8192.")
        if full:
            if args.mask_expand < 0 or args.mask_feather < 0:
                raise ValueError("--mask-expand and --mask-feather cannot be negative.")
            workflow, workflow_hash = load_workflow(args.workflow.expanduser().resolve())
            client = ComfyUIClient(args.comfyui_url, allow_remote=args.allow_remote_comfyui)
        blender = find_blender(args.blender)
        script = script_path("blender_material.py")
    except (FileNotFoundError, ValueError, MaterialProfileError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    source_hash = _sha256(source)
    asset_id = "asset-" + source_hash[:16]
    workspace = args.output_root.expanduser().resolve() / asset_id / "materials"
    workspace.mkdir(parents=True, exist_ok=True)
    output_file = workspace / "refined.blend"
    ai_dir = workspace / AI_DIR
    bake_dir = workspace / BAKE_DIR
    # Blender writes the report of a refinement beside the refined file.
    report_path = workspace / ("refined.json" if refining else "inventory.json")
    manifest: dict = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source": {"file_name": source.name, "sha256": source_hash},
        "operation": args.action,
        "profile_id": profile["profile_id"] if profile else None,
        "profile_version": profile["schema_version"] if profile else None,
        "mode": args.mode if refining else "inspect",
        "status": "failed", "report": report_path.name, "output": None,
        "ai_stage": "not_requested", "review_required": True, "warnings": [],
        "preservation": None, "materials": [], "files": {},
    }

    def finish(status: str, messages: list[str]) -> int:
        kept = refining and status != "failed" and output_file.is_file()
        if not kept:
            output_file.unlink(missing_ok=True)
        manifest.update(status=status, review_required=status != "completed",
                        output=output_file.name if kept else None)
        if not kept:
            manifest["materials"] = []
        names = [report_path, *([output_file] if kept else []),
                 *(sorted(ai_dir.glob("*.png")) if ai_dir.is_dir() else []),
                 *(sorted(bake_dir.glob("*.png")) if kept and bake_dir.is_dir() else [])]
        manifest["files"] = {path.relative_to(workspace).as_posix(): _sha256(path)
                             for path in names if path.is_file()}
        (workspace / "material-manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Material {args.action}: {status}")
        for message in messages:
            print(f"  {message}")
        for warning in manifest["warnings"]:
            print(f"  warning: {warning}")
        if report_path.is_file():
            print(f"Report: {report_path}")
        if kept:
            print(f"Derived Blender file: {output_file}")
        return 0 if status == "completed" else 1

    if refining:
        for old in (output_file, report_path):  # an earlier result does not describe this run
            old.unlink(missing_ok=True)
        shutil.rmtree(ai_dir, ignore_errors=True)
        shutil.rmtree(bake_dir, ignore_errors=True)
        (workspace / "validation.json").unlink(missing_ok=True)  # it described the old result
    values: dict = {}
    if full:
        defaults = profile.get("ai") or {}
        values = {"{{prompt}}": args.prompt or defaults.get("prompt", ""),
                  "{{negative_prompt}}": args.negative_prompt
                  or defaults.get("negative_prompt", ""),
                  "{{seed}}": args.seed}
        manifest["ai"] = {
            "url": client.url,
            "workflow": {"file": args.workflow.name, "sha256": workflow_hash},
            "models": models_used(workflow),
            "prompt": values["{{prompt}}"], "negative_prompt": values["{{negative_prompt}}"],
            "seed": args.seed, "mask_expand_texels": args.mask_expand,
            "mask_feather_texels": args.mask_feather,
        }
        # Asked before any work: a full refinement without the AI stage is not one.
        try:
            stats = client.system_stats()
        except ComfyUIError as error:
            manifest["ai_stage"] = "unavailable"
            print(f"error: {error}", file=sys.stderr)
            return finish("failed", ["Full mode needs a running ComfyUI. Nothing was refined; "
                                     "use --mode parameters for the numbers alone."])
        manifest["ai"]["server"] = stats.get("system") or {}
        manifest["ai_stage"] = "not_applicable"  # until a texture has been repainted

    script_args = ["--input", str(source), "--action", args.action,
                   "--output", str(output_file if refining else report_path)]
    if refining:
        script_args += ["--profile", str(profile_path(args.profile))]
        if args.all_materials:
            script_args.append("--all-materials")
        for name in args.material:
            script_args += ["--material", name]
        if full:
            script_args += ["--ai-dir", str(ai_dir), "--mask-expand", str(args.mask_expand),
                            "--mask-feather", str(args.mask_feather)]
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
    entries = refinement.get("changes", [])
    manifest["preservation"] = refinement.get("preservation")
    manifest["warnings"] = list(refinement.get("warnings", [])) + [
        f"{entry['source_material']}: {key} not set, {reason}"
        for entry in entries for key, reason in entry.get("skipped", {}).items()]
    messages = []
    if status == "needs_review":
        messages.append(refinement.get("reason", "Nothing was refined."))
    if status == "failed":
        messages.append(failed_checks(refinement["preservation"]))

    if full and status == "completed":
        manifest["ai_stage"] = "failed"
        try:
            generate_textures(client, workflow, entries, ai_dir, asset_id, values,
                              args.comfyui_timeout)
            jobs = [entry for entry in entries if "ai_job" in entry]
            if jobs:
                job_path, result_path = workspace / ".ai-job.json", workspace / ".ai-result.json"
                job_path.write_text(json.dumps({"directory": str(ai_dir), "materials": [
                    {"refined_material": entry["refined_material"],
                     "image": entry["ai_input"]["image"],
                     "mask_file": entry["ai_input"]["mask_file"], **{
                         key: entry["ai_job"][key] for key in ("generated_file",
                                                               "composite_file")}}
                    for entry in jobs]}), encoding="utf-8")
                try:
                    run_blender_script(
                        blender, script,
                        ["--action", "apply-ai", "--job", str(job_path),
                         "--output", str(result_path)],
                        startup_file=output_file, timeout_seconds=1800)
                    applied = json.loads(result_path.read_text(encoding="utf-8"))
                finally:
                    job_path.unlink(missing_ok=True)
                    result_path.unlink(missing_ok=True)
                for entry, made in zip(jobs, applied["applied"], strict=True):
                    entry["ai_job"].update(made)
                manifest["ai"]["preservation"] = applied["preservation"]
                if applied["preservation"]["status"] == "failed":
                    status = "failed"
                    messages.append(failed_checks(applied["preservation"]))
            if _sha256(source) != source_hash:
                raise RuntimeError("Source asset hash changed during the AI stage.")
            skipped = [entry for entry in entries if "ai_job" not in entry]
            for entry in skipped:
                manifest["warnings"].append(
                    f"{entry['source_material']}: base colour not repainted, "
                    + entry.get("ai_skipped", "no input was made for it"))
            if status != "failed":
                manifest["ai_stage"] = ("completed" if not skipped else
                                        "partial" if jobs else "not_applicable")
                if skipped:  # asked for in full, done in part: say so, and keep what was done
                    status = "needs_review"
                    messages.append("The AI stage was not done for every refined material.")
        except (ComfyUIError, WorkflowError, BlenderRunError, OSError, json.JSONDecodeError,
                RuntimeError, KeyError, ValueError) as error:
            if isinstance(error, ComfyUIUnavailable):
                manifest["ai_stage"] = "unavailable"
            status = "failed"
            messages.append(f"The AI stage failed: {error}")

    if refining and args.bake and status != "failed" and output_file.is_file():
        job_path, result_path = workspace / ".bake-job.json", workspace / ".bake-result.json"
        job_path.write_text(json.dumps({
            "directory": str(bake_dir), "size": args.bake_size,
            "materials": [entry["refined_material"] for entry in entries]}), encoding="utf-8")
        try:
            run_blender_script(blender, script, ["--action", "bake", "--job", str(job_path),
                                                 "--output", str(result_path)],
                               startup_file=output_file, timeout_seconds=3600)
            baked = json.loads(result_path.read_text(encoding="utf-8"))["baked"]
            for entry in entries:
                entry["baked"] = baked[entry["refined_material"]]
                if "skipped" in entry["baked"]:
                    status = "needs_review"
                    manifest["warnings"].append(
                        f"{entry['source_material']}: not baked, {entry['baked']['skipped']}")
        except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
            status = "failed"
            shutil.rmtree(bake_dir, ignore_errors=True)
            messages.append(f"Baking failed: {error}")
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

    manifest["materials"] = [
        {**{key: entry[key] for key in (
            "source_material", "refined_material", "material_type",
            "classification_confidence", "classification_method", "changes", "skipped")},
         **({"ai": {**entry.get("ai_input", {}), **entry.get("ai_job", {}),
                    **({"skipped": entry["ai_skipped"]} if "ai_skipped" in entry else {})}}
            if full else {}),
         **({"baked": entry["baked"]} if "baked" in entry else {})}
        for entry in entries]
    return finish(status, messages)


def failed_checks(result: dict) -> str:
    failed = [kind for kind, outcome in result["checks"].items() if outcome == "failed"]
    return ("The refined file changed what it must keep: " + ", ".join(failed)
            + ". It was not kept.")
