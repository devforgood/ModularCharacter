"""`python -m modularcharacter face regions|diagnose|repair|apply|run|validate`: a face on a mesh.

Draws the head from five directions, asks a local MediaPipe Face Landmarker where
the brows, eyes, irises and lips are in each picture, and projects that onto the
mesh faces the pictures show. `diagnose` then measures the textures, materials and
UVs of those parts. Nothing is repaired and the asset is not changed.
See docs/FACE_REPAIR.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__, face_apply_run, face_repair_run, face_run
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.vision import face_landmarks
from modularcharacter.core.face_repair import closeup
from modularcharacter.core.face_repair.detectors import diagnose
from modularcharacter.core.face_repair.regions import (
    FACE_VIEWS, RegionParameters, fill_unseen, fuse_regions, summarize_regions,
)
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.features import face_geometry
from modularcharacter.core.segmentation.fusion import DIRECTIONS

REPORT_NAME = "face-regions.json"
LABELS_NAME = "face-region-labels.json"
DIAGNOSIS_NAME = "face-diagnosis.json"
SCHEMA_VERSION = "1.0"
VIEW_SIZE, VIEW_SAMPLES = 768, 8


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter face", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, summary in (("regions", "find brows, eyes, irises, lips and skin"),
                          ("diagnose", "find them, and what is wrong with their textures")):
        _arguments(commands.add_parser(name, help=summary))
    face_repair_run.add_arguments(commands.add_parser(
        "repair", help="paint the parts a diagnosis found without detail, in a picture"))
    face_apply_run.add_arguments(commands.add_parser(
        "apply", help="put that painting into the textures of a copy of the asset"))
    face_run.add_arguments(commands.add_parser(
        "run", help="all of it: diagnose, paint, apply, and check the copy"))
    face_run.add_validate_arguments(commands.add_parser(
        "validate", help="check a run's folder, and accept its result as a person"))
    return parser


def _arguments(regions: argparse.ArgumentParser) -> None:
    regions.add_argument("input", type=Path)
    regions.add_argument("--output-root", type=Path, default=Path("data/output/face"))
    regions.add_argument("--blender", type=Path)
    regions.add_argument("--object", help="the mesh object that holds the face; by default the "
                                          "one with most vertices at the head")
    regions.add_argument("--landmarker-python", type=Path,
                         help=f"a Python that has mediapipe (or {face_landmarks.PYTHON_VARIABLE})")
    regions.add_argument("--landmarker-model", type=Path,
                         help=f"face_landmarker.task (or {face_landmarks.MODEL_VARIABLE})")
    regions.add_argument("--min-detection", type=float, default=0.5,
                         help="score a face needs to count as found (MediaPipe's default)")
    regions.add_argument("--view-size", type=int, default=VIEW_SIZE)
    regions.add_argument("--render-samples", type=int, default=VIEW_SAMPLES)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.action == "repair":
        return face_repair_run.repair(args)
    if args.action == "apply":
        return face_apply_run.apply(args)
    if args.action == "run":
        return face_run.run(args, main)
    if args.action == "validate":
        return face_run.validate(args)
    source = args.input.expanduser().resolve()
    try:
        if not source.is_file():
            raise ValueError(f"Input file not found: {source}")
        if not 0.0 < args.min_detection <= 1.0:
            raise ValueError("--min-detection must be above 0 and at most 1.")
        if not 64 <= args.view_size <= 4096 or not 1 <= args.render_samples <= 1024:
            raise ValueError("--view-size must be from 64 to 4096 and --render-samples "
                             "from 1 to 1024.")
        blender = find_blender(args.blender)
    except (ValueError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    source_hash = sha256_file(source)
    asset_id = "asset-" + source_hash[:16]
    workspace = args.output_root.expanduser().resolve() / asset_id / "face"
    view_dir, mask_dir = workspace / "views", workspace / "masks"
    for directory in (view_dir, mask_dir, workspace / "closeup", workspace / "repair",
                      workspace / "applied", workspace / "before", workspace / "recheck"):
        shutil.rmtree(directory, ignore_errors=True)
    workspace.mkdir(parents=True, exist_ok=True)
    logs = LogFolder(workspace, blender, workspace.parents[1], (source.parent, "<source>"))
    # An earlier result does not describe this run.
    for name in (REPORT_NAME, LABELS_NAME, DIAGNOSIS_NAME, face_run.REPORT_NAME,
                 face_run.SHEET_NAME):
        (workspace / name).unlink(missing_ok=True)
    job_path, result_path = workspace / ".job.json", workspace / ".result.json"
    report: dict = {
        "schema_version": SCHEMA_VERSION, "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__}, "asset_id": asset_id,
        "source": {"file_name": source.name, "sha256": source_hash, "unchanged": None},
        "status": "failed", "stages": {"head": "failed", "views": "not_run",
                                       "landmarks": "not_run", "fusion": "not_run"},
        "object": None, "face_count": None, "head": None, "views": [], "landmarker": None,
        "result": None, "review_required": True, "review_reasons": [], "files": {}}

    def finish(status: str, messages: list[str]) -> int:
        unchanged = sha256_file(source) == source_hash
        report["source"]["unchanged"] = unchanged
        if not unchanged:
            status, messages = "failed", ["The source file changed during the run."]
        report["status"] = status
        report["review_required"] = status != "completed"
        report["files"] = {path.relative_to(workspace).as_posix(): sha256_file(path)
                           for path in sorted(workspace.rglob("*"))
                           if path.is_file() and not path.name.startswith(".")}
        write_json(workspace / REPORT_NAME, report)
        print(f"Face regions: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {workspace / REPORT_NAME}")
        return 0 if status == "completed" else 1

    def in_blender(log: str, script: str, *arguments: str, job: dict | None = None) -> dict:
        if job is not None:
            job_path.write_text(json.dumps(job), encoding="utf-8")
            arguments = (*arguments, "--job", str(job_path))
        try:
            run_blender_script(blender, script_path(script), [
                *arguments, "--input", str(source), "--output", str(result_path)],
                timeout_seconds=3600, **logs.keep(log))
            return json.loads(result_path.read_text(encoding="utf-8"))
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

    try:
        # Known before anything is drawn: without the model there is no answer to give.
        python = face_landmarks.find(args.landmarker_python, face_landmarks.PYTHON_VARIABLE,
                                     "a Python that has mediapipe", "--landmarker-python")
        model = face_landmarks.find(args.landmarker_model, face_landmarks.MODEL_VARIABLE,
                                    "a model file", "--landmarker-model")
    except face_landmarks.LandmarkerUnavailable as error:
        report["stages"].update(head="not_run", landmarks="unavailable")
        return finish("unavailable", [str(error)])
    try:
        head = in_blender("head", "blender_face.py")
        report["head"] = {"frame": head["frame"], "candidates": head["candidates"]}
        if head["status"] != "completed":
            return finish("failed", [f"The head was not placed: {head['reason']}."])
        target = args.object or head["object"]
        report["stages"].update(head="completed", views="failed")
        facing = {name: DIRECTIONS[name] for name in FACE_VIEWS}
        job = {"object": target, "size": args.view_size, "samples": args.render_samples,
               "directions": [[name, facing[name]] for name in FACE_VIEWS],
               "output_dir": str(view_dir), "masks": [], "frame": head["frame"],
               "positions": True}
        def look() -> tuple[dict, dict]:
            for directory in (view_dir, mask_dir):
                shutil.rmtree(directory, ignore_errors=True)
            pictures = in_blender("views", "blender_segment.py", "--action", "views", job=job)
            report["stages"].update(views="completed", landmarks="failed")
            return pictures, face_landmarks.run_landmarker(
                python, script_path("face_landmarks.py"), {
                    "view_dir": str(view_dir), "output_dir": str(mask_dir),
                    "views": list(FACE_VIEWS), "size": args.view_size, "model": str(model),
                    "min_detection_confidence": args.min_detection,
                    "min_presence_confidence": args.min_detection}, job_path, result_path,
                **logs.keep("landmarks", (python.parent, "<python>"), (model.parent, "<model>")))

        drawn, found = look()
        if not any(view["detected"] for view in found["views"]):
            # A material drawn see-through by mistake hides a face as surely as a helmet.
            job["opaque"] = True
            drawn, found = look()
            report["head"]["drawn_opaque"] = drawn["drawn_opaque"]
        turned = not any(view["detected"] for view in found["views"])
        if turned:   # most characters face -Y in Blender; some face the other way
            facing = {name: (-x, -y, z) for name, (x, y, z) in facing.items()}
            job["directions"] = [[name, facing[name]] for name in FACE_VIEWS]
            drawn, found = look()
        report["head"]["faces"] = (None if not any(view["detected"] for view in found["views"])
                                   else "+Y" if turned else "-Y")
        report["landmarker"] = {key: found[key] for key in (
            "adapter", "model", "versions", "thresholds", "seconds")}
        report["stages"].update(landmarks="completed", fusion="failed")
        seen_in = next((view for view in found["views"] if view["detected"]), None)
        if seen_in:
            # Hair often has the most vertices at a head: what the box shows is the face.
            # And from closer, fewer mesh faces fall between two pixels.
            shown = in_blender("face_box", "blender_face.py", job={
                "frame": head["frame"], "direction": facing[seen_in["view"]],
                "size": args.view_size, "box": seen_in["face_box"]})
            report["head"]["objects_in_face_box"] = shown["hits"]
            if shown["hits"] and not args.object:
                target = next(iter(shown["hits"]))
            job["object"] = target
            close = shown["frame"] or head["frame"]
            wide, first = dict(job), found
            job["frame"] = close
            drawn, found = look()
            if (sum(view["detected"] for view in found["views"])
                    < sum(view["detected"] for view in first["views"])):
                job = wide   # too close to be recognised: the first view stands
                drawn, found = look()
            report["head"]["frame"] = job["frame"]
        centers, _, areas = face_geometry(drawn["positions"], drawn["polygons"])
        report.update(object=target, face_count=len(areas))
        masks = [{"file": mask["file"], "path": str(mask_dir / mask["file"]),
                  "view": view["view"], "label": mask["region"], "confidence": 1.0}
                 for view in found["views"] for mask in view["masks"]]
        counted = in_blender("masks", "blender_segment.py", "--action", "views", job={
            **job, "masks": masks, "count_only": True}) if masks else {"views": []}
        faces_of = {view["name"]: view["masks"] for view in counted["views"]}
        views = [{"name": shown["name"], "detected": answer["detected"],
                  "visible": shown["visible"],
                  "masks": [{"region": mask["label"], "faces": mask["faces"]}
                            for mask in faces_of.get(shown["name"], [])]}
                 for shown, answer in zip(drawn["views"], found["views"], strict=True)]
        parameters = RegionParameters()
        fused = fill_unseen(fuse_regions(len(areas), views, parameters), drawn["polygons"],
                            parameters.fill_rounds)
        if turned:   # as if it had been turned to face -Y, where its left is +X
            centers = [(-x, -y, z) for x, y, z in centers]
        report["result"] = summarize_regions(fused, areas, centers, views, parameters)
        if seen_in:
            # One picture to measure the textures in, the same size for every face: the
            # colours alone, and solid, as the pixel-to-face map has the surface.
            in_blender("closeup", "blender_segment.py", "--action", "views", job={
                **job, "frame": close, "size": closeup.SIZE, "samples": closeup.SAMPLES,
                "directions": [[seen_in["view"], facing[seen_in["view"]]]],
                "output_dir": str(workspace / "closeup"), "opaque": "everything",
                "albedo": True})
            report["head"]["closeup"] = {
                "view": seen_in["view"], "frame": {key: close[key] for key in ("center", "size")},
                "direction": list(facing[seen_in["view"]]), "picture_size": closeup.SIZE}
    except (BlenderRunError, face_landmarks.LandmarkError, OSError, json.JSONDecodeError,
            KeyError, ValueError) as error:
        return finish("failed", [str(error)])
    report["views"] = [{
        "name": shown["name"], "direction": shown["direction"], "files": shown["files"],
        "visible_face_count": shown["visible_face_count"],
        "silhouette_mismatch": shown["silhouette_mismatch"], "detected": answer["detected"],
        "landmark_count": answer["landmark_count"], "face_box": answer["face_box"],
        "masks": answer["masks"]}
        for shown, answer in zip(drawn["views"], found["views"], strict=True)]
    report["review_reasons"] = list(report["result"].pop("review_reasons"))
    if any(shown["silhouette_mismatch"] > 0.01 for shown in drawn["views"]):
        report["review_reasons"].append("face_map_mismatch")
    report["stages"]["fusion"] = "completed"
    write_json(workspace / LABELS_NAME, {
        "schema_version": SCHEMA_VERSION, "object": target, "face_count": len(areas),
        "regions": fused["labels"],
        "agreement": [round(share, 4) for share in fused["shares"]]}, indent=None)
    result = report["result"]
    messages = [f"A face was found in {len(result['detected_views'])} of {len(FACE_VIEWS)} "
                f"views; {result['labelled_face_count']} mesh faces have a region."]
    if report["review_reasons"]:
        messages.append("Needs review: " + ", ".join(report["review_reasons"]))
    clean = True
    if args.action == "diagnose":
        if not seen_in:
            messages.append("Nothing was diagnosed: no face was found.")
            return finish("needs_review", messages)
        try:
            view = seen_in["view"]
            measured = in_blender("texture", "blender_face_texture.py", job={
                "object": target, "regions": fused["labels"],
                "picture": str(workspace / "closeup" / f"{view}_albedo.png"),
                "faces": str(workspace / "closeup" / f"{view}_faces.npy.gz")})
        except (BlenderRunError, OSError, json.JSONDecodeError) as error:
            return finish("failed", [f"The textures could not be measured: {error}"])
        judged = diagnose(measured)
        kinds = {entry["kind"] for entry in judged["findings"]}
        reasons = [name for name, met in (
            ("regions_need_review", bool(report["review_reasons"])),
            ("artifacts_found", "artifact" in kinds), ("repair_blocked", "blocker" in kinds),
            ("parts_not_judged", bool(judged["not_judged"]))) if met]
        clean = not reasons
        write_json(workspace / DIAGNOSIS_NAME, {
            "schema_version": SCHEMA_VERSION, "asset_id": asset_id,
            "source": {"file_name": source.name, "sha256": source_hash}, "object": target,
            "view": view, "status": "needs_review" if reasons else "completed",
            "review_required": bool(reasons), "review_reasons": reasons, **judged,
            "measured": measured})
        messages += [f"{entry['kind']}: {entry['finding']} ({entry['where']}"
                     + (f", {entry['value']}; limit {entry['limit']})"
                        if entry["value"] is not None else ")") for entry in judged["findings"]]
        if judged["not_judged"]:
            messages.append("Too small to judge: " + ", ".join(judged["not_judged"]))
        messages.append(f"Diagnosis: {workspace / DIAGNOSIS_NAME}")
    code = finish("needs_review" if report["review_reasons"] else "completed", messages)
    return code if clean else 1
