"""`python -m modularcharacter face regions`: where the parts of a face are on the mesh.

Draws the head from five directions, asks a local MediaPipe Face Landmarker where
the brows, eyes, irises and lips are in each picture, and projects that onto the
mesh faces the pictures show. Nothing is repaired and the asset is not changed.
See docs/FACE_REPAIR.md.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.vision import face_landmarks
from modularcharacter.core.face_repair.regions import (
    FACE_VIEWS, RegionParameters, fuse_regions, summarize_regions,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.features import face_geometry
from modularcharacter.core.segmentation.fusion import DIRECTIONS

REPORT_NAME = "face-regions.json"
LABELS_NAME = "face-region-labels.json"
SCHEMA_VERSION = "1.0"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter face", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    regions = commands.add_parser("regions", help="find brows, eyes, irises, lips and skin")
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
    regions.add_argument("--view-size", type=int, default=768)
    regions.add_argument("--render-samples", type=int, default=8)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
    for directory in (view_dir, mask_dir):
        shutil.rmtree(directory, ignore_errors=True)
    workspace.mkdir(parents=True, exist_ok=True)
    for name in (REPORT_NAME, LABELS_NAME):   # an earlier result does not describe this run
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
        (workspace / REPORT_NAME).write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Face regions: {status}")
        for message in messages:
            print(f"  {message}")
        print(f"Report: {workspace / REPORT_NAME}")
        return 0 if status == "completed" else 1

    def in_blender(script: str, *arguments: str, job: dict | None = None) -> dict:
        if job is not None:
            job_path.write_text(json.dumps(job), encoding="utf-8")
            arguments = (*arguments, "--job", str(job_path))
        try:
            run_blender_script(blender, script_path(script), [
                *arguments, "--input", str(source), "--output", str(result_path)],
                timeout_seconds=3600)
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
        head = in_blender("blender_face.py")
        report["head"] = {"frame": head["frame"], "candidates": head["candidates"]}
        if head["status"] != "completed":
            return finish("failed", [f"The head was not placed: {head['reason']}."])
        target = args.object or head["object"]
        dump = in_blender("blender_segment.py",
                          job={"vertex_groups": {}, "default_label": "unknown"})
        meshes = {entry["name"]: entry for entry in dump["objects"]}
        if target not in meshes:
            return finish("failed", [f"No mesh object named {target}."])
        report["stages"].update(head="completed", views="failed")
        job = {"object": target, "size": args.view_size, "samples": args.render_samples,
               "directions": [[name, DIRECTIONS[name]] for name in FACE_VIEWS],
               "output_dir": str(view_dir), "masks": [], "frame": head["frame"],
               "positions": True}
        drawn = in_blender("blender_segment.py", "--action", "views", job=job)
        report["stages"].update(views="completed", landmarks="failed")
        found = face_landmarks.run_landmarker(python, script_path("face_landmarks.py"), {
            "view_dir": str(view_dir), "output_dir": str(mask_dir), "views": list(FACE_VIEWS),
            "size": args.view_size, "model": str(model),
            "min_detection_confidence": args.min_detection,
            "min_presence_confidence": args.min_detection}, job_path, result_path)
        report["landmarker"] = {key: found[key] for key in (
            "adapter", "model", "versions", "thresholds", "seconds")}
        report["stages"].update(landmarks="completed", fusion="failed")
        seen_in = next((view for view in found["views"] if view["detected"]), None)
        if seen_in and not args.object and len(head["candidates"]) > 1:
            # Hair often has the most vertices at a head. What the face box shows is the face.
            hits = in_blender("blender_face.py", job={
                "frame": head["frame"], "direction": DIRECTIONS[seen_in["view"]],
                "size": args.view_size, "box": seen_in["face_box"]})["hits"]
            report["head"]["objects_in_face_box"] = hits
            if hits and next(iter(hits)) != target:
                target = next(iter(hits))
                # The pictures stay as they are; which face a pixel shows is drawn anew.
                drawn = in_blender("blender_segment.py", "--action", "views",
                                   job={**job, "object": target})
        mesh = meshes[target]
        centers, _, areas = face_geometry(drawn["positions"], mesh["polygons"])
        report.update(object=target, face_count=len(areas))
        job["object"] = target
        masks = [{"file": mask["file"], "path": str(mask_dir / mask["file"]),
                  "view": view["view"], "label": mask["region"], "confidence": 1.0}
                 for view in found["views"] for mask in view["masks"]]
        counted = in_blender("blender_segment.py", "--action", "views", job={
            **job, "masks": masks, "count_only": True}) if masks else {"views": []}
        faces_of = {view["name"]: view["masks"] for view in counted["views"]}
        views = [{"name": shown["name"], "detected": answer["detected"],
                  "visible": shown["visible"],
                  "masks": [{"region": mask["label"], "faces": mask["faces"]}
                            for mask in faces_of.get(shown["name"], [])]}
                 for shown, answer in zip(drawn["views"], found["views"], strict=True)]
        parameters = RegionParameters()
        fused = fuse_regions(len(areas), views, parameters)
        report["result"] = summarize_regions(fused, areas, centers, views, parameters)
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
    (workspace / LABELS_NAME).write_text(json.dumps({
        "schema_version": SCHEMA_VERSION, "object": target, "face_count": len(areas),
        "regions": fused["labels"],
        "agreement": [round(share, 4) for share in fused["shares"]]}) + "\n", encoding="utf-8")
    result = report["result"]
    messages = [f"A face was found in {len(result['detected_views'])} of {len(FACE_VIEWS)} "
                f"views; {result['labelled_face_count']} mesh faces have a region."]
    if report["review_reasons"]:
        messages.append("Needs review: " + ", ".join(report["review_reasons"]))
    return finish("needs_review" if report["review_reasons"] else "completed", messages)
