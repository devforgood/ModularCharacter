"""CLI for topology-only segmentation of a single mesh into body and clothing labels.

Phase 1 of issue #13: no model takes part and no mesh is cut. The labels are
given, by a file or by vertex groups; this smooths them over the face graph and
measures the boundary before and after.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.labels import (
    LABEL_FILE_VERSION, LABELS, LabelError, check_labels, parse_label_data, read_label_file,
)
from modularcharacter.core.segmentation.pipeline import (
    ReviewThresholds, analyze_mesh, segment_mesh,
)
from modularcharacter.core.segmentation.refinement import SOLVERS, RefinementParameters

REPORT_SCHEMA_VERSION = "1.0"
REPORT_NAME = "segmentation-report.json"
NOT_IMPLEMENTED = ("multi_view_rendering", "vision", "boundary_reconstruction", "separation")
_DEFAULTS = RefinementParameters()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter segment",
        description="Analyse a mesh and smooth body/clothing face labels given for it. "
                    "Without labels only the analysis is written.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("data/output/segmentation"))
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--object", help="The mesh object the labels are for. Needed when the "
                                         "asset has several and the labels do not say.")
    parser.add_argument("--labels", type=Path, help="A label file; see docs/SEGMENTATION.md.")
    parser.add_argument(
        "--vertex-group", action="append", default=[], metavar="GROUP=LABEL",
        help="Faces whose vertices are all in GROUP get LABEL. May be repeated.")
    parser.add_argument("--default-label", choices=LABELS, default="unknown",
                        help="With --vertex-group: the label of faces no group claims.")
    parser.add_argument("--solver", choices=[name.replace("_", "-") for name in SOLVERS],
                        default=_DEFAULTS.solver)
    parser.add_argument("--smoothness", type=float, default=_DEFAULTS.smoothness,
                        help="Weight of boundary length against the labels given.")
    parser.add_argument("--max-shift", type=int, default=_DEFAULTS.max_shift,
                        help="Rings of faces a boundary may move.")
    parser.add_argument("--max-island-faces", type=int, default=_DEFAULTS.max_island_faces,
                        help="Islands of at most this many faces are relabelled; 0 keeps all.")
    parser.add_argument("--weld-tolerance", type=float, default=1e-5,
                        help="Distance below which vertices count as one place.")
    return parser


def _write(path: Path, data: object, *, indent: int | None = 2) -> None:
    path.write_text(json.dumps(data, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")


def vertex_group_labels(pairs: list[str]) -> dict[str, str]:
    wanted = {}
    for text in pairs:
        name, separator, label = text.rpartition("=")
        if not separator or not name or label not in LABELS:
            raise ValueError(f"--vertex-group {text}: write GROUP=LABEL with LABEL one of "
                             f"{', '.join(LABELS)}.")
        if name in wanted:
            raise ValueError(f"--vertex-group names {name} twice.")
        wanted[name] = label
    return wanted


def choose_object(objects: list[dict], asked: str | None, from_file: str | None,
                  groups: dict[str, str]) -> dict:
    """The object the labels are for. Raises ValueError when that cannot be told."""
    names = [entry["name"] for entry in objects]
    wanted = asked or from_file
    if wanted is not None:
        if wanted not in names:
            raise ValueError(f"No mesh object named {wanted}. Found: {', '.join(names)}.")
        return objects[names.index(wanted)]
    candidates = [entry for entry in objects if entry["group_labels"]] if groups else objects
    if len(candidates) == 1:
        return candidates[0]
    if groups and not candidates:
        raise ValueError(f"No mesh object has a vertex group named {', '.join(groups)}.")
    raise ValueError("Several mesh objects could be meant; say which with --object. "
                     f"Found: {', '.join(entry['name'] for entry in candidates)}.")


def face_features(target: dict, graph) -> dict:
    """Per-face measurements of the target object, one list per measurement."""
    return {
        "object": target["name"],
        "face_count": graph.face_count,
        "area": [round(value, 8) for value in graph.areas],
        "center": [[round(value, 6) for value in center] for center in graph.centers],
        "normal": [[round(value, 6) for value in normal] for normal in graph.normals],
        "curvature_degrees": [round(value, 4) for value in graph.curvature],
        "material_index": target["material_indices"],
        "dominant_vertex_group": target["dominant_groups"],
        "uv_area": target["uv_areas"],
        "component": graph.components(),
        "raw_component": graph.components(raw_only=True),
        # first face, second face, shared edge length, angle between normals, shares vertices
        "links": [[link.first, link.second, round(link.length, 6), round(link.dihedral, 4),
                   link.raw] for link in graph.links],
    }


def main(argv: list[str] | None = None) -> int:
    """Exit codes: 0 analysed or completed, 1 failed or a person must look, 2 bad input."""
    args = build_parser().parse_args(argv)
    try:
        source = args.input.expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Input file not found: {source}")
        if source.suffix.lower() not in IMPORT_EXTENSIONS and source.suffix.lower() != ".blend":
            raise ValueError(f"Unsupported input format: {source.suffix}")
        groups = vertex_group_labels(args.vertex_group)
        if groups and args.labels:
            raise ValueError("Give the labels by --labels or by --vertex-group, not both.")
        label_path = args.labels.expanduser().resolve() if args.labels else None
        # Read now: the file may be one an earlier run left in the workspace, which is cleared.
        label_data = read_label_file(label_path) if label_path else None
        label_hash = sha256_file(label_path) if label_path else None
        named_in_file = label_data.get("object") if isinstance(label_data, dict) else None
        if not isinstance(named_in_file, str):
            named_in_file = None
        parameters = RefinementParameters(
            solver=args.solver.replace("-", "_"), smoothness=args.smoothness,
            max_shift=args.max_shift, max_island_faces=args.max_island_faces)
        if parameters.problems():
            raise ValueError("; ".join(parameters.problems()))
        if args.weld_tolerance < 0:
            raise ValueError("--weld-tolerance cannot be negative.")
        blender = find_blender(args.blender)
        script = script_path("blender_segment.py")
    except (FileNotFoundError, ValueError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    source_hash = sha256_file(source)
    asset_id = "asset-" + source_hash[:16]
    workspace = args.output_root.expanduser().resolve() / asset_id / "segmentation"
    workspace.mkdir(parents=True, exist_ok=True)
    names = {"features": "face-features.json", "input": "labels-input.json",
             "refined": "labels-refined.json"}
    for name in (REPORT_NAME, *names.values()):   # an earlier result does not describe this run
        (workspace / name).unlink(missing_ok=True)
    labelled = bool(groups or label_path)
    report: dict = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "environment": {"blender_version": None, "blender_python_version": None,
                        "python_version": platform.python_version()},
        "asset_id": asset_id,
        "source": {"file_name": source.name, "sha256": source_hash, "unchanged": None},
        "method": "topology_only", "model": None,
        "status": "failed",
        "stages": {"mesh_analysis": "failed",
                   "label_input": "pending" if labelled else "not_requested",
                   "refinement": "pending" if labelled else "not_requested",
                   "boundary_measurement": "pending" if labelled else "not_requested",
                   **dict.fromkeys(NOT_IMPLEMENTED, "not_implemented")},
        "weld_tolerance": args.weld_tolerance,
        "objects": [], "target_object": None, "label_source": None,
        "label_counts": None, "components": None, "refinement": None, "boundary": None,
        "review_thresholds": None,
        # Phase 1 has nothing to base a confidence on; none is made up.
        "confidence": None,
        "review_required": True, "review_reasons": [], "warnings": [], "files": {},
    }

    def finish(status: str, messages: list[str], code: int | None = None) -> int:
        report["status"] = status
        report["review_required"] = status not in ("analyzed", "completed")
        for stage, state in report["stages"].items():
            if state == "pending":
                report["stages"][stage] = "not_run"
        report["files"] = {name: sha256_file(workspace / name) for name in names.values()
                           if (workspace / name).is_file()}
        _write(workspace / REPORT_NAME, report)
        print(f"Segment: {status}")
        for message in messages:
            print(f"  {message}")
        for warning in report["warnings"]:
            print(f"  warning: {warning}")
        print(f"Report: {workspace / REPORT_NAME}")
        return code if code is not None else (0 if not report["review_required"] else 1)

    dump_path, job_path = workspace / ".mesh-dump.json", workspace / ".job.json"
    try:
        job_path.write_text(json.dumps({"vertex_groups": groups,
                                        "default_label": args.default_label}), encoding="utf-8")
        run_blender_script(blender, script, ["--input", str(source), "--output", str(dump_path),
                                             "--job", str(job_path)])
        dump = json.loads(dump_path.read_text(encoding="utf-8"))
    except (BlenderRunError, OSError, json.JSONDecodeError) as error:
        return finish("failed", [f"The mesh could not be read in Blender: {error}"])
    finally:
        job_path.unlink(missing_ok=True)
        dump_path.unlink(missing_ok=True)

    report["environment"].update(blender_version=dump["blender"],
                                 blender_python_version=dump["python"])
    if dump.get("import_note"):
        report["warnings"].append(dump["import_note"])
    report["source"]["unchanged"] = sha256_file(source) == source_hash
    if not report["source"]["unchanged"]:
        return finish("failed", ["The source file changed while it was read."])
    if not dump["objects"]:
        return finish("failed", ["The asset has no mesh with faces."])

    graphs = {}
    for entry in dump["objects"]:
        graphs[entry["name"]], analysis = analyze_mesh(entry, args.weld_tolerance)
        report["objects"].append({
            **{key: entry[key] for key in ("name", "vertex_count", "edge_count", "polygon_count",
                                           "loop_count", "materials", "attributes", "armature")},
            "analysis": analysis})
        if analysis["degenerate_face_count"]:
            report["warnings"].append(
                f"{entry['name']}: {analysis['degenerate_face_count']} faces have no area.")
    report["stages"]["mesh_analysis"] = "completed"
    if not labelled:
        single = [entry["name"] for entry in report["objects"]
                  if entry["analysis"]["single_connected_surface"]]
        return finish("analyzed", [
            f"{len(report['objects'])} mesh objects; {len(single)} are one connected surface.",
            "No labels were given, so nothing was refined."])

    try:
        target = choose_object(dump["objects"], args.object, named_in_file, groups)
        graph = graphs[target["name"]]
        if label_path:
            given = parse_label_data(label_data, graph.face_count)
            report["label_source"] = {
                "kind": "file", "file_name": label_path.name, "sha256": label_hash,
                "has_probabilities": given["probabilities"] is not None,
                "vertex_groups": None, "default_label": None, "conflicting_face_count": None}
        else:
            found = target["group_labels"]
            if not found:
                raise LabelError(f"{target['name']} has no vertex group named "
                                 f"{', '.join(groups)}.")
            given = {"labels": check_labels(found["labels"], graph.face_count),
                     "probabilities": None}
            report["label_source"] = {
                "kind": "vertex_groups", "file_name": None, "sha256": None,
                "has_probabilities": False,
                "vertex_groups": {name: groups[name] for name in found["groups_found"]},
                "default_label": args.default_label,
                "conflicting_face_count": found["conflicting_face_count"]}
            missing = sorted(set(groups) - set(found["groups_found"]))
            if missing:
                report["warnings"].append(
                    f"{target['name']} has no vertex group named {', '.join(missing)}.")
            if found["conflicting_face_count"]:
                report["warnings"].append(
                    f"{found['conflicting_face_count']} faces are in the groups of two labels "
                    "and were left unknown.")
    except (LabelError, ValueError) as error:
        report["stages"]["label_input"] = "failed"
        print(f"error: {error}", file=sys.stderr)
        return finish("failed", [str(error)], code=2)

    report["target_object"] = target["name"]
    report["stages"]["label_input"] = "completed"
    _write(workspace / names["features"], face_features(target, graph), indent=None)
    _write(workspace / names["input"], {
        "schema_version": LABEL_FILE_VERSION, "object": target["name"],
        "face_count": graph.face_count, "labels": given["labels"]}, indent=None)

    result = segment_mesh(graph, given["labels"], given["probabilities"],
                          target["material_indices"], parameters, ReviewThresholds())
    refined = result.pop("labels")
    report.update({key: result[key] for key in ("label_counts", "components", "refinement",
                                                "boundary", "review_thresholds",
                                                "review_reasons")})
    status = result["refinement"]["status"]
    report["stages"]["refinement"] = {"kept_original": "failed", "no_labels": "not_run"}.get(
        status, "completed")
    report["stages"]["boundary_measurement"] = "completed"
    _write(workspace / names["refined"], {
        "schema_version": LABEL_FILE_VERSION, "object": target["name"],
        "face_count": graph.face_count, "labels": refined}, indent=None)

    record, boundary = result["refinement"], result["boundary"]
    messages = [
        f"Object {target['name']}: {graph.face_count} faces, "
        f"{record['changed_face_count']} relabelled, {record['inferred_face_count']} filled in, "
        f"{record['islands_removed']} islands removed ({record['solver']}).",
        f"Boundary irregularity {boundary['before']['irregularity']} -> "
        f"{boundary['after']['irregularity']} degrees per vertex; "
        f"{boundary['before']['edge_count']} -> {boundary['after']['edge_count']} edges.",
    ]
    if record["error"]:
        messages.append(f"The given labels were kept: {record['error']}")
    if result["review_reasons"]:
        messages.append("Needs review: " + ", ".join(result["review_reasons"]))
    return finish("needs_review" if result["review_reasons"] else "completed", messages)
