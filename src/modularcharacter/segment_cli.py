"""CLI for segmentation of a single mesh into body and clothing labels.

Phases 1 to 4 of issue #13. The labels are given by a file, by vertex groups, or
by masks drawn over renders of the asset from several directions; this smooths
them over the face graph and measures the boundary before and after. On request
the faces along the boundary are cut, in a copy of the asset, so that it runs
smoother than the mesh's edges allow, and the mesh is written as one part file
per label, each checked against the source on being read again. No model runs
here: the masks come from outside.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.adapters.process_log import LogFolder
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, find_blender, run_blender_script, script_path,
)
from modularcharacter.adapters.vision import sam2
from modularcharacter.core.segmentation.shells import (
    SHELL_UNITS, VoteParameters, labels_from_shells, list_shells, shell_evidence,
    shell_label_template, shell_vote,
)
from modularcharacter.adapters.vision.mask_files import ADAPTER, MaskError, load_masks
from modularcharacter.core.extraction.parts import build_part_record, make_part_id
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.confidence import (
    ConfidenceParameters, mean_margin, score_segmentation,
)
from modularcharacter.core.segmentation.labels import (
    LABEL_FILE_VERSION, LABELS, UNKNOWN, LabelError, check_labels, parse_label_data, read_label_file,
)
from modularcharacter.core.segmentation.fusion import (
    VIEW_SETS, FusionParameters, fuse_views, refinement_evidence, view_directions,
)
from modularcharacter.core.segmentation.viewpoints import (
    CANDIDATE_COUNT, MIN_GAIN, observed_share,
)
from modularcharacter.core.segmentation.pipeline import (
    ReviewThresholds, analyze_mesh, evidence_review_reasons, segment_mesh,
)
from modularcharacter.core.segmentation.reconstruction import plan_cut
from modularcharacter.core.pose.profile import part_pose
from modularcharacter.core.rigging.fingerprint import profiles_from_report
from modularcharacter.core.segmentation.refinement import SOLVERS, RefinementParameters
from modularcharacter.adapters.blender.baseline import measure_parts
from modularcharacter.core.validation.baseline import BASELINE_NAME, make_baseline
from modularcharacter.core.segmentation.separation import (
    EXTRACTION_METHOD, finish_part_record, part_segmentation,
)

REPORT_SCHEMA_VERSION = "1.14"
MAX_EXTRA_VIEWS = 16
VIEW_SIZE, VIEW_SAMPLES = 768, 4
VIEW_DIR = "views"
PARTS_DIR = "parts"
SHELL_DIR = "shells"
SKIN_THRESHOLD = 6.25   # chi-squared, three degrees of freedom, 90 %
MANIFEST_NAME = "manifest.json"
POSE_PROFILE_NAME = "pose-profile.json"   # as modularcharacter.cli names it
MANIFEST_SCHEMA_VERSION = "1.4"   # the one modularcharacter.cli writes
MASK_OFF_TARGET_WARNING = 0.2   # share of a mask's pixels that show nothing of the object
REPORT_NAME = "segmentation-report.json"
PLAN_SUMMARY = ("parameters", "pairs", "boundary", "label_counts", "faces_cut",
                "faces_relabelled", "vertices_added", "max_displacement")
_DEFAULTS = RefinementParameters()


def with_rules_file(grounding: dict | None, record: dict | None) -> dict | None:
    """The detector's report with the file its rules came from beside the rules."""
    if not grounding or not grounding.get("rules"):
        return grounding
    return {**grounding, "rules": {**(record or {}), **grounding["rules"]}}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter segment",
        description="Analyse a mesh and smooth body/clothing face labels given for it. "
                    "Without labels only the analysis is written.")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-root", type=Path, default=Path("data/output/segmentation"))
    parser.add_argument("--job-workspace", type=Path, help=(
        "The job workspace `extract` made for this very file. The result goes into "
        "its segmentation folder and the parts take the pose profile recorded there, "
        "which assembly requires. Overrides --output-root."))
    parser.add_argument("--converted-from", type=Path, help=(
        "With --job-workspace and --separate, when the input is the copy a pose "
        "conversion made: the file as it was given. The parts' crossings are then "
        "also measured as they were before the conversion (docs/VALIDATION.md)."))
    parser.add_argument("--blender", type=Path)
    parser.add_argument("--object", help="The mesh object the labels are for. Needed when the "
                                         "asset has several and the labels do not say.")
    parser.add_argument("--labels", type=Path, help="A label file; see docs/SEGMENTATION.md.")
    parser.add_argument(
        "--vertex-group", action="append", default=[], metavar="GROUP=LABEL",
        help="Faces whose vertices are all in GROUP get LABEL. May be repeated.")
    parser.add_argument("--default-label", choices=LABELS, default="unknown",
                        help="With --vertex-group: the label of faces no group claims.")
    parser.add_argument("--render-views", action="store_true", help=(
        "Draw the asset from several directions and map every pixel to a face. "
        "Implied by --masks."))
    parser.add_argument("--masks", type=Path, help=(
        "A directory of mask PNGs drawn over the view renders, named <view>_<label>.png."))
    parser.add_argument("--sam2-prompts", type=Path, help=(
        "Have a local SAM 2 draw the masks, from points and boxes given per view in "
        "this file."))
    parser.add_argument("--sam2-seeds", type=Path, help=(
        "Have a local SAM 2 draw the masks, from the faces labelled in this label "
        "file; its other faces are `unknown`."))
    parser.add_argument("--sam2-text", type=Path, help=(
        "Have a local Grounding DINO find things by the words in this file, given per "
        "label, and a local SAM 2 draw a mask in every box it finds."))
    parser.add_argument("--grounding-model", type=Path, help=(
        f"The Grounding DINO model folder. Default: ${sam2.GROUNDING_VARIABLE}."))
    parser.add_argument("--grounding-rules", type=Path, help=(
        "With --sam2-text: a file of rules a person wrote for the boxes of each word "
        "(largest size, where on the figure, one only). Without it no such rule applies."))
    parser.add_argument("--grounding-threshold", type=float,
                        default=sam2.GROUNDING_THRESHOLD, help=(
        "Score a box needs to be used, above 0 and at most 1. "
        f"Default: {sam2.GROUNDING_THRESHOLD}."))
    parser.add_argument("--skin-colour", action="store_true", help=(
        "With --sam2-text: learn this character's skin colour from the masks of the "
        "body words in --skin-phrases, and add, in every view, a body mask of the pixels "
        "of that colour. Such pixels are taken out of the masks of other labels."))
    parser.add_argument("--skin-phrases", default="face,hand,bare skin", help=(
        "Comma-separated body words of the --sam2-text file whose masks show skin."))
    parser.add_argument("--skin-threshold", type=float, default=SKIN_THRESHOLD, help=(
        "Squared Mahalanobis distance in L*a*b* within which a pixel is the skin colour "
        f"(default {SKIN_THRESHOLD}, the 90%% point for three dimensions)."))
    parser.add_argument("--hair", action="store_true", help=(
        "With --sam2-text: have a local CLIPSeg tell hair from face, hats and clothes, pixel "
        "by pixel, in a picture of the head of every view, and add a body mask of the hair. "
        "Such pixels are taken out of the masks of other labels."))
    parser.add_argument("--hair-model", type=Path, help=(
        f"The CLIPSeg model folder. Default: ${sam2.HAIR_VARIABLE}."))
    parser.add_argument("--sam2-python", type=Path, help=(
        f"Python of an environment with PyTorch and sam2. Default: ${sam2.PYTHON_VARIABLE}."))
    parser.add_argument("--sam2-checkpoint", type=Path, help=(
        f"The SAM 2 checkpoint file. Default: ${sam2.CHECKPOINT_VARIABLE}."))
    parser.add_argument("--sam2-config", help=(
        "The model configuration; by default the one that goes with the checkpoint's name."))
    parser.add_argument("--sam2-device", choices=sam2.DEVICES, default="auto")
    parser.add_argument("--views", type=int, choices=sorted(VIEW_SETS), default=8,
                        help="Directions to draw from; 10 adds top and bottom.")
    parser.add_argument("--extra-views", type=int, default=0, metavar="N", help=(
        "Draw from up to N more directions, chosen one at a time for the surface the "
        "fixed directions do not show. Not with --masks: masks are drawn per view, and "
        "which views there will be is not known beforehand. Default: 0."))
    parser.add_argument("--view-size", type=int, default=VIEW_SIZE,
                        help="Side of the square renders in pixels.")
    parser.add_argument("--render-samples", type=int, default=VIEW_SAMPLES)
    parser.add_argument("--list-shells", action="store_true", help=(
        "Write a list of the mesh's shells, a picture of each and a shell label file "
        "to fill in. Implies --render-views."))
    parser.add_argument("--shell-labels", type=Path, help=(
        "A label per shell, as in the file --list-shells writes."))
    parser.add_argument("--shell-vote", action="store_true", help=(
        "For a mesh of which every shell is one thing: give each shell the label most "
        "of its masked area has, and leave a shell unknown when the masks say too "
        "little or disagree. Writes the result as a shell label file to complete."))
    parser.add_argument("--vote-min-decided", type=float,
                        default=VoteParameters.min_decided_share, help=(
        "With --shell-vote: the share of a shell's area the views must have labelled."))
    parser.add_argument("--vote-min-agreement", type=float,
                        default=VoteParameters.min_agreement, help=(
        "With --shell-vote: the share of that labelled area that must carry one label."))
    parser.add_argument("--shell-evidence", action="store_true", help=(
        "Give the faces no view decided the label of their shell, where what the views "
        "show of that shell is nearly all labelled alike. An inference, off by default."))
    parser.add_argument("--shell-unit", choices=SHELL_UNITS, default="welded", help=(
        "What a shell is for --list-shells, --shell-labels, --shell-vote and "
        "--shell-evidence: 'welded' joins pieces that touch at the same positions, "
        "'raw' keeps the pieces the mesh's own faces connect. Pieces modelled apart "
        "and placed against each other (a suit on a body) are one welded shell."))
    parser.add_argument("--unmasked-label", choices=LABELS, default="body", help=(
        "With --masks: what a visible pixel outside every mask of its view says."))
    parser.add_argument("--solver", choices=[name.replace("_", "-") for name in SOLVERS],
                        default=_DEFAULTS.solver)
    parser.add_argument("--smoothness", type=float, default=_DEFAULTS.smoothness,
                        help="Weight of boundary length against the labels given.")
    parser.add_argument("--max-shift", type=int, default=_DEFAULTS.max_shift,
                        help="Rings of faces a boundary may move.")
    parser.add_argument("--max-island-faces", type=int, default=_DEFAULTS.max_island_faces,
                        help="Islands of at most this many faces are relabelled; 0 keeps all.")
    parser.add_argument("--boundary-refine", choices=["none", "cut"], default="none", help=(
        "cut: in a copy of the asset, split the faces along the label boundaries so "
        "that the boundaries run smoother. No vertex is moved."))
    parser.add_argument("--cut-shape-keys", action="store_true", help=(
        "Allow --boundary-refine cut on a mesh that has shape keys."))
    parser.add_argument("--confidence-threshold", type=float,
                        default=ConfidenceParameters().threshold, help=(
        "A result whose confidence score is below this needs review. The score "
        "never clears what another check has stopped."))
    parser.add_argument("--separate", action="store_true", help=(
        "Write one part file per label, from the cut copy when there is one, and "
        "check each against the source. Open edges are left open."))
    parser.add_argument("--weld-tolerance", type=float, default=1e-5,
                        help="Distance below which vertices count as one place.")
    return parser


def _write(path: Path, data: object, *, indent: int | None = 2) -> None:
    write_json(path, data, indent=indent)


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


def job_of(directory: Path, source_hash: str) -> tuple[str, dict | None]:
    """The asset ID a job workspace has for a file, and what its pose profile says
    for a part. Raises ValueError when the workspace is not that file's."""
    try:
        manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
        recorded = manifest["source"]["sha256"]
        asset_id, stages = manifest["asset_id"], manifest["stages"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError(f"Not a job workspace: {directory} ({error})") from error
    if recorded != source_hash:
        raise ValueError(f"{directory} is the workspace of another file. Give the file "
                         "`extract` worked on: for a converted pose, the one under derived/.")
    try:
        profile = json.loads((directory / POSE_PROFILE_NAME).read_text(encoding="utf-8"))
        current = stages["pose_normalization"]["pose_profile_id"] == profile["pose_profile_id"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return asset_id, None
    return asset_id, part_pose(profile) if current else None


def record_in_manifest(workspace: Path, report: dict) -> bool:
    """Note this run in the manifest of the job workspace around `workspace`, if
    there is one for the same asset. Returns whether there was."""
    path = workspace.parent / MANIFEST_NAME
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if manifest.get("asset_id") != report["asset_id"] or not isinstance(
                manifest.get("stages"), dict) or not isinstance(manifest.get("files"), dict):
            return False
    except (OSError, json.JSONDecodeError):
        return False
    prefix = workspace.name + "/"
    files = {prefix + path.relative_to(workspace).as_posix(): sha256_file(path)
             for path in sorted(workspace.rglob("*")) if path.is_file()}
    separation = report["separation"] or {}
    manifest["schema_version"] = MANIFEST_SCHEMA_VERSION
    manifest["stages"]["segmentation"] = {
        "status": "failed" if report["status"] == "failed" else "completed",
        "completed_at": report["created_at"], "result": report["status"],
        "review_required": report["review_required"],
        "blender_version": report["environment"]["blender_version"],
        "report": prefix + REPORT_NAME,
        "target_object": report["target_object"],
        "part_count": len(separation.get("parts") or []),
        "files": sorted(files)}
    manifest["files"] = dict(sorted({
        **{name: digest for name, digest in manifest["files"].items()
           if not name.startswith(prefix)}, **files}.items()))
    manifest["updated_at"] = report["created_at"]
    _write(path, manifest)
    return True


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
        with_model = bool(args.sam2_prompts or args.sam2_seeds or args.sam2_text)
        if sum(map(bool, (groups, args.labels, args.shell_labels, args.masks,
                          with_model))) > 1:
            raise ValueError("Give the labels by one of --labels, --shell-labels, "
                             "--vertex-group, --masks and a model (--sam2-text, --sam2-seeds, --sam2-prompts, "
                             "which go together).")
        problems = VoteParameters(min_decided_share=args.vote_min_decided,
                                  min_agreement=args.vote_min_agreement).problems()
        if problems:
            raise ValueError("; ".join(problems).replace("min_decided_share", "--vote-min-decided")
                             .replace("min_agreement", "--vote-min-agreement"))
        if args.shell_vote and args.shell_evidence:
            raise ValueError("Give one of --shell-vote and --shell-evidence.")
        if not 0.0 < args.grounding_threshold <= 1.0:
            raise ValueError("--grounding-threshold must be above 0 and at most 1.")
        if not 64 <= args.view_size <= 4096 or not 1 <= args.render_samples <= 1024:
            raise ValueError("--view-size must be from 64 to 4096 and --render-samples "
                             "from 1 to 1024.")
        directions = view_directions(args.views)
        model = None   # how SAM 2 is to be run, when it is
        if with_model:
            checkpoint = sam2.find_file(args.sam2_checkpoint, sam2.CHECKPOINT_VARIABLE,
                                        "a checkpoint", "--sam2-checkpoint")
            model = {
                "python": sam2.find_file(args.sam2_python, sam2.PYTHON_VARIABLE,
                                         "the Python of an environment that has it",
                                         "--sam2-python"),
                "checkpoint": checkpoint, "config": sam2.config_for(checkpoint, args.sam2_config),
                # Every way of saying where to look that was given; they add up.
                "sources": {}, "grounding": None}
            for kind, asked in (("text", args.sam2_text), ("seeds", args.sam2_seeds),
                                ("prompts", args.sam2_prompts)):
                if not asked:
                    continue
                asked = asked.expanduser().resolve()
                # Read now: the file may lie in the workspace, which is cleared.
                if kind == "seeds":
                    data = read_label_file(asked)
                else:
                    try:
                        data = json.loads(asked.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as error:
                        raise ValueError(f"Cannot read {asked}: {error}") from error
                    if kind == "text":
                        data = sam2.parse_phrases(data)
                        model["grounding"] = sam2.find_model_directory(args.grounding_model)
                    else:
                        data = sam2.parse_prompts(
                            data, [name for name, _ in directions], args.view_size)
                model["sources"][kind] = {"data": data, "record": {
                    "kind": kind, "file_name": asked.name, "sha256": sha256_file(asked)}}
        rules = None
        if args.grounding_rules:
            if model is None or "text" not in model["sources"]:
                raise ValueError("--grounding-rules are rules for the boxes of words; "
                                 "give --sam2-text.")
            asked = args.grounding_rules.expanduser().resolve()
            try:
                rules = sam2.parse_rules(json.loads(asked.read_text(encoding="utf-8")),
                                         model["sources"]["text"]["data"])
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(f"Cannot read {asked}: {error}") from error
            # Which rules judged the boxes: the file's name and hash go into the report.
            model["rules"] = {"file_name": asked.name, "sha256": sha256_file(asked)}
        skin = None
        if args.skin_colour:
            if model is None or "text" not in model["sources"]:
                raise ValueError("--skin-colour learns the colour from word masks; "
                                 "give --sam2-text.")
            if not 0.0 < args.skin_threshold <= 100.0:
                raise ValueError("--skin-threshold must be above 0 and at most 100.")
            words = model["sources"]["text"]["data"]
            asked = [phrase.strip() for phrase in args.skin_phrases.split(",") if phrase.strip()]
            chosen = [phrase for phrase in asked if words.get(phrase) == "body"]
            if not chosen:
                raise ValueError("None of --skin-phrases is a body word of the --sam2-text "
                                 f"file ({', '.join(asked)}).")
            skin = {"phrases": chosen, "threshold": args.skin_threshold,
                    "adjacent": bool(rules and rules["skin_adjacent"])}
        hair_model = None
        if args.hair:
            if model is None or "text" not in model["sources"]:
                raise ValueError("--hair adds to the masks of words; give --sam2-text.")
            hair_model = sam2.find_model_directory(
                args.hair_model, sam2.HAIR_VARIABLE, "--hair needs a CLIPSeg", "--hair-model")
        rendering = (args.render_views or args.list_shells or bool(args.masks)
                     or model is not None)
        fusion = FusionParameters(unmasked_label=args.unmasked_label)
        label_path = args.labels or args.shell_labels
        label_path = label_path.expanduser().resolve() if label_path else None
        # Read now: the file may be one an earlier run left in the workspace, which is cleared.
        label_data = read_label_file(label_path) if label_path else None
        label_hash = sha256_file(label_path) if label_path else None
        named_in_file = label_data.get("object") if isinstance(label_data, dict) else None
        seed_data = model["sources"].get("seeds", {}).get("data") if model else None
        if isinstance(seed_data, dict):
            named_in_file = seed_data.get("object")
        if not isinstance(named_in_file, str):
            named_in_file = None
        parameters = RefinementParameters(
            solver=args.solver.replace("-", "_"), smoothness=args.smoothness,
            max_shift=args.max_shift, max_island_faces=args.max_island_faces)
        if parameters.problems():
            raise ValueError("; ".join(parameters.problems()))
        if args.weld_tolerance < 0:
            raise ValueError("--weld-tolerance cannot be negative.")
        scoring = ConfidenceParameters(threshold=args.confidence_threshold)
        if scoring.problems():
            raise ValueError("; ".join(scoring.problems()))
        blender = find_blender(args.blender)
        script = script_path("blender_segment.py")
    except (FileNotFoundError, ValueError, LabelError, BlenderNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    source_hash = sha256_file(source)
    asset_id, pose = "asset-" + source_hash[:16], None
    workspace = args.output_root.expanduser().resolve() / asset_id / "segmentation"
    if args.job_workspace:
        try:
            job_directory = args.job_workspace.expanduser().resolve()
            asset_id, pose = job_of(job_directory, source_hash)
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        workspace = job_directory / "segmentation"
    converted_from = None
    if args.converted_from:
        try:
            derived_from = json.loads((job_directory / MANIFEST_NAME).read_text(
                encoding="utf-8")).get("derived_from") if args.job_workspace else None
            original = args.converted_from.expanduser().resolve()
            if not derived_from:
                raise ValueError("--converted-from needs --job-workspace, of a copy a pose "
                                 "conversion made.")
            if not original.is_file() or sha256_file(original) != derived_from["sha256"]:
                raise ValueError(f"{original} is not the file the input was converted from.")
            converted_from = (original, derived_from)
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    view_dir, parts_dir = workspace / VIEW_DIR, workspace / PARTS_DIR
    shell_dir = workspace / SHELL_DIR
    mask_dir = workspace / sam2.MASK_DIR
    masks: list[dict] = []
    if args.extra_views < 0 or args.extra_views > MAX_EXTRA_VIEWS or (
            args.extra_views and args.masks):
        print(f"error: --extra-views takes 0 to {MAX_EXTRA_VIEWS} and cannot be used with "
              "--masks.", file=sys.stderr)
        return 2
    if args.masks:
        try:
            given = args.masks.expanduser().resolve()
            # Both folders are cleared on every run; masks someone drew must not be in them.
            for cleared in (view_dir, mask_dir.resolve()):
                if given == cleared or cleared in given.parents:
                    raise MaskError(
                        f"Keep the masks outside {cleared}: it is cleared on every run.")
            masks = load_masks(given, [name for name, _ in directions], args.view_size)
        except MaskError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    workspace.mkdir(parents=True, exist_ok=True)
    logs = LogFolder(workspace, blender, workspace.parents[1], (source.parent, "<source>"))
    shutil.rmtree(view_dir, ignore_errors=True)
    shutil.rmtree(parts_dir, ignore_errors=True)
    shutil.rmtree(mask_dir, ignore_errors=True)
    shutil.rmtree(shell_dir, ignore_errors=True)
    names = {"features": "face-features.json", "input": "labels-input.json",
             "shells": "shells.json", "shell_labels": "shell-labels.json",
             "voted": "shell-labels-voted.json",
             "refined": "labels-refined.json", "cut": "segmented.blend",
             "cut_labels": "labels-segmented.json", "baseline": BASELINE_NAME}
    for name in (REPORT_NAME, *names.values()):   # an earlier result does not describe this run
        (workspace / name).unlink(missing_ok=True)
    labelled = bool(groups or label_path or masks or model)
    cutting = labelled and args.boundary_refine == "cut"
    separating = labelled and args.separate
    report: dict = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "environment": {"blender_version": None, "blender_python_version": None,
                        "python_version": platform.python_version()},
        "asset_id": asset_id,
        "source": {"file_name": source.name, "sha256": source_hash, "unchanged": None},
        "method": "multi_view_masks" if masks or model else "topology_only", "model": None,
        "status": "failed",
        "stages": {"mesh_analysis": "failed",
                   "multi_view_rendering": "pending" if rendering else "not_requested",
                   "vision": "pending" if masks or model else "not_requested",
                   "evidence_fusion": "pending" if masks or model else "not_requested",
                   "label_input": "pending" if labelled else "not_requested",
                   "refinement": "pending" if labelled else "not_requested",
                   "boundary_measurement": "pending" if labelled else "not_requested",
                   "boundary_reconstruction": "pending" if cutting else "not_requested",
                   "separation": "pending" if separating else "not_requested"},
        "weld_tolerance": args.weld_tolerance,
        "shell_unit": args.shell_unit,
        "objects": [], "target_object": None, "label_source": None,
        "label_counts": None, "components": None, "refinement": None, "boundary": None,
        "review_thresholds": None, "views": None, "vision": None, "evidence": None,
        "reconstruction": None, "separation": None,
        # Scored once there are labels to score; none is made up before.
        "confidence": None, "confidence_details": None,
        "review_required": True, "review_reasons": [], "warnings": [], "files": {},
    }

    def finish(status: str, messages: list[str], code: int | None = None) -> int:
        report["status"] = status
        report["review_required"] = status not in ("analyzed", "rendered", "completed")
        for stage, state in report["stages"].items():
            if state == "pending":
                report["stages"][stage] = "not_run"
        report["files"] = {name: sha256_file(workspace / name) for name in names.values()
                           if (workspace / name).is_file()}
        for directory in (view_dir, mask_dir, shell_dir, parts_dir, logs.folder):
            if directory.is_dir():
                report["files"].update({
                    f"{directory.name}/{path.name}": sha256_file(path)
                    for path in sorted(directory.iterdir()) if path.is_file()})
        _write(workspace / REPORT_NAME, report)
        record_in_manifest(workspace, report)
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
                                             "--job", str(job_path)], **logs.keep("read"))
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
    if not labelled and not rendering:
        single = [entry["name"] for entry in report["objects"]
                  if entry["analysis"]["single_connected_surface"]]
        return finish("analyzed", [
            f"{len(report['objects'])} mesh objects; {len(single)} are one connected surface.",
            "No labels were given, so nothing was refined."])

    try:
        target = choose_object(dump["objects"], args.object, named_in_file, groups)
        graph = graphs[target["name"]]
        shell_components = graph.components(raw_only=args.shell_unit == "raw")
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return finish("failed", [str(error)], code=2)
    report["target_object"] = target["name"]

    evidence = None
    held = None   # faces that must stay unknown through refinement
    if rendering:
        result_path = workspace / ".views.json"
        try:
            job_path.write_text(json.dumps({
                "object": target["name"], "directions": directions, "size": args.view_size,
                "samples": args.render_samples, "output_dir": str(view_dir),
                "masks": masks, "albedo": skin is not None or hair_model is not None,
                **({"extra_views": {"count": args.extra_views, "candidates": CANDIDATE_COUNT,
                                    "min_gain": MIN_GAIN}} if args.extra_views else {}),
                }), encoding="utf-8")
            run_blender_script(blender, script, [
                "--action", "views", "--input", str(source), "--output", str(result_path),
                "--job", str(job_path)], timeout_seconds=3600, **logs.keep("views"))
            evidence = json.loads(result_path.read_text(encoding="utf-8"))
        except (BlenderRunError, OSError, json.JSONDecodeError) as error:
            report["stages"]["multi_view_rendering"] = "failed"
            shutil.rmtree(view_dir, ignore_errors=True)
            return finish("failed", [f"The views could not be drawn: {error}"])
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)
        if evidence["face_count"] != graph.face_count:
            report["stages"]["multi_view_rendering"] = "failed"
            return finish("failed", ["The mesh had another number of faces when it was drawn."])
        report["stages"]["multi_view_rendering"] = "completed"
        fixed = [name for name, _ in directions]
        chosen = evidence.get("extra_views")
        if chosen is not None:
            # Drawn like the others from here on: asked of the model, counted, fused.
            directions = directions + [(entry["name"], tuple(entry["direction"]))
                                       for entry in chosen["added"]]
            pixels = FusionParameters().min_view_pixels
            chosen = {**chosen, "min_view_pixels": pixels,
                      # Of the surface, what some view shows in that many pixels or more.
                      "observed_area_before": observed_share(
                          evidence["views"], graph.areas, pixels, fixed),
                      "observed_area_after": observed_share(
                          evidence["views"], graph.areas, pixels)}
        report["views"] = {
            **{key: evidence[key] for key in ("size", "samples", "engine", "camera", "lighting",
                                              "ortho_scale", "center", "background")},
            "views": [{key: view[key] for key in (
                "name", "direction", "files", "target_pixel_count", "other_object_pixel_count",
                "visible_face_count", "silhouette_mismatch")} for view in evidence["views"]],
            **({"extra_views": chosen} if chosen is not None else {})}
        if model:
            # The model looks at the renders; what it draws is then counted face by face.
            try:
                given = {kind: source["data"] for kind, source in model["sources"].items()}
                if "seeds" in given:
                    given["seeds"] = sam2.seeds_from_labels(
                        parse_label_data(given["seeds"], graph.face_count)["labels"])
                ran = sam2.run_sam2(model["python"], script_path("sam2_masks.py"), {
                    "view_dir": str(view_dir), "output_dir": str(mask_dir),
                    "views": [name for name, _ in directions], "size": args.view_size,
                    "checkpoint": str(model["checkpoint"]), "config": model["config"],
                    "device": args.sam2_device,
                    "prompts": given.get("prompts"), "seeds": given.get("seeds"),
                    "grounding": None if "text" not in given else {
                        "model_dir": str(model["grounding"]), "phrases": given["text"],
                        "threshold": args.grounding_threshold,
                        "max_figure_fraction": sam2.MAX_FIGURE_FRACTION, "rules": rules},
                    "skin_colour": skin,
                    "hair_model": str(hair_model) if hair_model else None,
                }, workspace / ".sam2-job.json", workspace / ".sam2-result.json",
                    **logs.keep("sam2", (model["python"].parent, "<python>"),
                                (model["checkpoint"].parent, "<model>")))
                masks = load_masks(mask_dir, [name for name, _ in directions], args.view_size)
                job_path.write_text(json.dumps({
                    "object": target["name"], "directions": directions, "size": args.view_size,
                    "output_dir": str(view_dir), "masks": masks, "count_only": True}),
                    encoding="utf-8")
                run_blender_script(blender, script, [
                    "--action", "views", "--input", str(source), "--output", str(result_path),
                    "--job", str(job_path)], **logs.keep("masks"))
                counted = json.loads(result_path.read_text(encoding="utf-8"))
                for view, found in zip(evidence["views"], counted["views"], strict=True):
                    view["masks"] = found["masks"]
            except (sam2.Sam2Error, MaskError, LabelError, BlenderRunError, OSError,
                    json.JSONDecodeError, KeyError, ValueError) as error:
                # No masks is not "no clothing": without the model's answer there is none.
                report["stages"]["vision"] = "failed"
                shutil.rmtree(mask_dir, ignore_errors=True)
                return finish("failed", [f"SAM 2 gave no masks: {error}"])
            finally:
                job_path.unlink(missing_ok=True)
                result_path.unlink(missing_ok=True)
            report["model"] = model["checkpoint"].stem
        if args.list_shells:
            try:
                components = shell_components
                job_path.write_text(json.dumps({
                    "shell_pictures": True, "view_dir": str(view_dir),
                    "output_dir": str(shell_dir), "size": args.view_size,
                    "views": [name for name, _ in directions], "components": components}),
                    encoding="utf-8")
                run_blender_script(blender, script, [
                    "--action", "views", "--input", str(source), "--output", str(result_path),
                    "--job", str(job_path)], **logs.keep("shells"))
                pictured = {entry["shell"]: entry for entry in json.loads(
                    result_path.read_text(encoding="utf-8"))["shells"]}
            except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
                shutil.rmtree(shell_dir, ignore_errors=True)
                return finish("failed", [f"The shells could not be pictured: {error}"])
            finally:
                job_path.unlink(missing_ok=True)
                result_path.unlink(missing_ok=True)
            listed = [{**entry, **{key: pictured[entry["shell"]][key] for key in (
                "view", "pixel_count", "picture")}} for entry in list_shells(
                components, graph.areas, graph.centers, target["dominant_groups"])]
            _write(workspace / names["shells"], {
                "object": target["name"], "face_count": graph.face_count,
                "source_sha256": source_hash, "shell_count": len(listed),
                "picture_directory": SHELL_DIR, "shells": listed})
            _write(workspace / names["shell_labels"],
                   shell_label_template(target["name"], components, args.shell_unit))
            report["shell_listing"] = {
                "file": names["shells"], "label_template": names["shell_labels"],
                "picture_directory": SHELL_DIR, "shell_count": len(listed),
                "pictured_shell_count": sum(entry["picture"] is not None for entry in listed)}
        if not masks:
            return finish("rendered", [
                f"{len(evidence['views'])} views of {target['name']} in {view_dir}.",
                *([f"{len(listed)} shells listed in {workspace / names['shells']}; copy "
                   f"{names['shell_labels']}, fill it in and give it with --shell-labels."]
                  if args.list_shells else
                  ["Draw masks over the *_color.png files and give them with --masks."])])

    try:
        if masks:
            by_file = {mask["file"]: mask for mask in masks}
            records = [source["record"] for source in model["sources"].values()] if model else []
            report["vision"] = {
                "adapter": sam2.ADAPTER if model else ADAPTER,
                "model": None if not model else {
                    "name": model["checkpoint"].stem, "config": ran["config"],
                    "checkpoint": ran["checkpoint"], "versions": ran["versions"],
                    "device": ran["device"], "device_name": ran["device_name"],
                    "seconds": ran["seconds"],
                    "prompt_source": records[0],
                    **({"additional_prompt_sources": records[1:]} if records[1:] else {}),
                    "views_without_prompts": ran["views_without_prompts"],
                    "grounding": with_rules_file(ran.get("grounding"), model.get("rules")),
                    "skin_colour": ran.get("skin_colour"),
                    "hair": ran.get("hair"),
                    "prompts": [{**{key: made[key] for key in (
                        "file", "points", "box", "seed_pixel_count")},
                        "source": made.get("source"),
                        "phrase": made.get("phrase"),
                        "detection_score": made.get("detection_score")}
                        for made in ran["masks"]]},
                "directory": sam2.MASK_DIR if model else args.masks.name,
                "masks": [{**{key: by_file[found["file"]][key]
                              for key in ("file", "view", "label", "confidence", "sha256")},
                           "pixel_count": found["pixel_count"],
                           "pixels_off_target": found["pixels_off_target"]}
                          for view in evidence["views"] for found in view["masks"]]}
            for found in report["vision"]["masks"]:
                if not found["pixel_count"]:
                    report["warnings"].append(f"Mask {found['file']} is empty.")
                elif found["pixels_off_target"] > MASK_OFF_TARGET_WARNING * found["pixel_count"]:
                    report["warnings"].append(
                        f"{found['pixels_off_target']} of {found['pixel_count']} pixels of mask "
                        f"{found['file']} show nothing of {target['name']}.")
            report["stages"]["vision"] = "completed"
            # A view nobody drew a mask for says nothing; it does not vote for the
            # unmasked label.
            voting = [view for view in evidence["views"] if view["masks"]]
            silent = [view["name"] for view in evidence["views"] if not view["masks"]]
            fused = fuse_views(graph.face_count, voting, graph.areas, fusion)
            report["evidence"] = {**fused["summary"], "views_without_masks": silent}
            if args.shell_vote:
                # The person who asked says every shell is one thing; the views say which.
                voted = shell_vote(fused, shell_components, graph.areas, VoteParameters(
                    min_decided_share=args.vote_min_decided,
                    min_agreement=args.vote_min_agreement))
                fused = {**fused, "labels": voted["labels"],
                         "probabilities": voted["probabilities"]}
                report["evidence"]["shell_vote"] = {
                    **voted["summary"], "label_file": names["voted"]}
                _write(workspace / names["voted"], {
                    **shell_label_template(target["name"], shell_components, args.shell_unit),
                    "shells": {str(number): label
                               for number, label in voted["by_shell"].items()}})
                left = (voted["summary"]["shell_count"]
                        - voted["summary"]["shells_by_outcome"]["decided"])
                if left:
                    report["warnings"].append(
                        f"{left} of {voted['summary']['shell_count']} shells were left "
                        f"unknown; complete {names['voted']} and give it with --shell-labels.")
            if args.shell_evidence:
                # Not an observation: what the views say of a shell, said of all of it.
                by_shell = shell_evidence(fused, shell_components, graph.areas)
                fused = {**fused, "labels": by_shell["labels"],
                         "probabilities": by_shell["probabilities"]}
                report["evidence"]["shells"] = by_shell["summary"]
                if by_shell["supported"]:
                    report["warnings"].append(
                        f"{len(by_shell['supported'])} faces "
                        f"({by_shell['summary']['supported_area_ratio']:.1%} of the area) "
                        "have their label from their shell, not from a view.")
            report["stages"]["evidence_fusion"] = "completed"
            given = {"labels": fused["labels"], "probabilities": refinement_evidence(fused)}
            if args.shell_vote:
                # A shell the vote left open stays open: refinement does not fill it.
                held = [label == UNKNOWN for label in fused["labels"]]
            raw_probabilities = fused["probabilities"]
            report["label_source"] = {
                "kind": "views", "file_name": None, "sha256": None, "has_probabilities": True,
                "vertex_groups": None, "default_label": None, "conflicting_face_count": None}
        elif args.shell_labels:
            by_shell = labels_from_shells(label_data, shell_components, args.shell_unit)
            given = {"labels": by_shell["labels"], "probabilities": None}
            held = [label == UNKNOWN for label in by_shell["labels"]]
            report["label_source"] = {
                "kind": "shells", "file_name": label_path.name, "sha256": label_hash,
                "has_probabilities": False, "vertex_groups": None, "default_label": None,
                "conflicting_face_count": None,
                "labelled_shell_count": by_shell["labelled_shell_count"]}
        elif label_path:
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

    if not masks:
        raw_probabilities = given["probabilities"]
    report["stages"]["label_input"] = "completed"
    _write(workspace / names["features"], face_features(target, graph), indent=None)
    _write(workspace / names["input"], {
        "schema_version": LABEL_FILE_VERSION, "object": target["name"],
        "face_count": graph.face_count, "labels": given["labels"],
        **({"probabilities": given["probabilities"]} if masks else {})}, indent=None)

    result = segment_mesh(graph, given["labels"], given["probabilities"],
                          target["material_indices"], parameters, ReviewThresholds(), held)
    refined = result.pop("labels")
    report.update({key: result[key] for key in ("label_counts", "components", "refinement",
                                                "boundary", "review_thresholds",
                                                "review_reasons", "non_manifold_edges")})
    if masks:
        result["review_reasons"] += evidence_review_reasons(
            evidence["views"], report["evidence"], ReviewThresholds())
    status = result["refinement"]["status"]
    report["stages"]["refinement"] = {"kept_original": "failed", "no_labels": "not_run"}.get(
        status, "completed")
    report["stages"]["boundary_measurement"] = "completed"
    _write(workspace / names["refined"], {
        "schema_version": LABEL_FILE_VERSION, "object": target["name"],
        "face_count": graph.face_count, "labels": refined}, indent=None)

    cut_message, cut_labels = None, None
    if cutting:
        plan = plan_cut(target["positions"], target["polygons"], refined, args.weld_tolerance)
        outcome = {"method": "cut", "status": plan["status"], "reasons": list(plan["reasons"]),
                   **{key: plan[key] for key in PLAN_SUMMARY},
                   "output": None, "polygon_count": None, "vertex_count": None,
                   "checks": None, "not_checked": None}
        report["reconstruction"] = outcome
        if plan["status"] == "planned" and target["attributes"]["shape_keys"] \
                and not args.cut_shape_keys:
            outcome.update(status="skipped", reasons=["shape_keys_present"])
        elif plan["status"] == "planned":
            result_path = workspace / ".cut.json"
            try:
                job_path.write_text(json.dumps({
                    "object": target["name"], "output": str(workspace / names["cut"]),
                    "plan": {**{key: plan[key] for key in ("edge_splits", "face_splits",
                                                           "polygons", "labels", "source_faces")},
                             "source_face_count": graph.face_count}}), encoding="utf-8")
                run_blender_script(blender, script, [
                    "--action", "cut", "--input", str(source), "--output", str(result_path),
                    "--job", str(job_path)], **logs.keep("cut"))
                applied = json.loads(result_path.read_text(encoding="utf-8"))
                outcome.update(status=applied["status"], reasons=applied["failed_checks"],
                               checks=applied["checks"], not_checked=applied["not_checked"])
                if applied["status"] == "applied":
                    outcome.update(output=names["cut"], polygon_count=applied["polygon_count"],
                                   vertex_count=applied["vertex_count"])
                    cut_labels = applied["labels"]
                    _write(workspace / names["cut_labels"], {
                        "schema_version": LABEL_FILE_VERSION, "object": target["name"],
                        "face_count": len(applied["labels"]), "labels": applied["labels"],
                        "source_faces": applied["source_faces"]}, indent=None)
            except (BlenderRunError, OSError, json.JSONDecodeError, KeyError) as error:
                (workspace / names["cut"]).unlink(missing_ok=True)
                outcome.update(status="failed", reasons=["blender_error"])
                report["warnings"].append(f"The cut could not be applied: {error}")
            finally:
                job_path.unlink(missing_ok=True)
                result_path.unlink(missing_ok=True)
            if sha256_file(source) != source_hash:
                report["source"]["unchanged"] = False
                return finish("failed", ["The source file changed while it was cut."])
        report["stages"]["boundary_reconstruction"] = {
            "applied": "completed", "unchanged": "completed", "skipped": "not_run"}.get(
                outcome["status"], "failed")
        if outcome["status"] not in ("applied", "unchanged"):
            # Asked for and not delivered: the labels stand, the cut does not.
            result["review_reasons"].append("boundary_cut_not_applied")
        after_cut = outcome["boundary"]["after"]["irregularity"]
        cut_message = {
            "applied": f"Boundary cut: {outcome['faces_cut']} faces divided, "
                       f"{outcome['vertices_added']} vertices added, irregularity now "
                       f"{after_cut}. Derived file: {workspace / names['cut']}",
            "unchanged": "Boundary cut: nothing to gain; no file written.",
        }.get(outcome["status"], f"Boundary cut {outcome['status']}: "
                                 + ", ".join(outcome["reasons"]))

    def judge(*kept: bool) -> None:
        """Score the result as it stands; `kept` says of every derived file that
        was checked against the source whether it passed. Runs once."""
        if report["confidence_details"] is not None or \
                result["refinement"]["status"] == "no_labels":
            return
        cut = report["reconstruction"]
        applied_cut = cut is not None and cut["status"] == "applied"
        if cut is not None and cut["status"] == "rolled_back":
            kept = (False, *kept)
        found = score_segmentation(
            unknown_area_ratio=result["label_counts"]["after"]["unknown"]["area_ratio"],
            inferred_area_ratio=result["refinement"]["inferred_area_ratio"],
            changed_area_ratio=result["refinement"]["changed_area_ratio"],
            boundary=cut["boundary"]["after"] if applied_cut else result["boundary"]["after"],
            non_manifold_edge_count=graph.non_manifold_edge_count,
            evidence=report["evidence"], margin=mean_margin(raw_probabilities, graph.areas),
            preservation=(True, *kept) if applied_cut else kept, parameters=scoring)
        report["confidence"], report["confidence_details"] = found["score"], found
        if not found["meets_threshold"]:
            result["review_reasons"].append("low_confidence")

    separation_message = None
    if separating:
        base = names["cut"] if cut_labels is not None else "source"
        outcome = {"status": "failed", "reasons": [], "base": base, "base_face_count": None,
                   "part_polygon_count": None, "parts": [], "not_checked": None}
        report["separation"] = outcome
        base_path = workspace / names["cut"] if cut_labels is not None else source
        part_ids = {label: make_part_id(asset_id, EXTRACTION_METHOD, target["name"], label)
                    for label in LABELS}
        staging = workspace / ".parts"
        shutil.rmtree(staging, ignore_errors=True)
        result_path, inspection_path = workspace / ".parts.json", workspace / ".inspection.json"
        try:
            # The part records name the skeleton by its fingerprints, as extraction's do.
            run_blender_script(
                blender, script_path("blender_inspect.py"),
                [*([] if source.suffix.lower() == ".blend" else ["--input", str(source)]),
                 "--output", str(inspection_path), "--weld-tolerance", repr(args.weld_tolerance)],
                startup_file=source if source.suffix.lower() == ".blend" else None,
                **logs.keep("inspect"))
            inspection = json.loads(inspection_path.read_text(encoding="utf-8"))
            job_path.write_text(json.dumps({
                "object": target["name"], "labels": cut_labels or refined,
                "output_dir": str(staging), "part_ids": part_ids,
                "weld_tolerance": args.weld_tolerance}), encoding="utf-8")
            run_blender_script(blender, script, [
                "--action", "separate", "--input", str(base_path), "--output", str(result_path),
                "--job", str(job_path)], **logs.keep("separate"))
            separated = json.loads(result_path.read_text(encoding="utf-8"))
            polygons = sum(part["geometry"]["polygon_count"] for part in separated["parts"])
            outcome.update(status=separated["status"], reasons=separated["failed_checks"],
                           base_face_count=separated["base_face_count"],
                           part_polygon_count=polygons, not_checked=separated["not_checked"])
            if separated["status"] == "separated" and polygons != separated["base_face_count"]:
                outcome.update(status="rolled_back", reasons=["faces_lost"])
            if outcome["status"] != "separated":
                result["review_reasons"].append("separation_not_completed")
            elif any(part["label"] == "unknown" for part in separated["parts"]):
                # Faces nobody could name were set apart, not approved.
                result["review_reasons"].append("unknown_part")
            judge(outcome["status"] == "separated")
            textures = {material["name"]: material.get("textures", [])
                        for entry in inspection["objects"] for material in entry["materials"]
                        if material}
            profiles = profiles_from_report(inspection, asset_id)
            records = []
            for part in separated["parts"]:
                file_name = part["file"]["name"]
                listed = {key: part[key] for key in ("label", "part_id", "object_name")}
                listed.update(
                    file=None, record=None, polygon_count=part["geometry"]["polygon_count"],
                    vertex_count=part["geometry"]["vertex_count"],
                    cut_boundary_edge_count=part["geometry"]["cut_boundary_edge_count"],
                    source_boundary_edge_count=part["source_boundary_edge_count"],
                    checks=part["checks"])
                outcome["parts"].append(listed)
                if outcome["status"] != "separated":
                    continue
                listed.update(file=f"{PARTS_DIR}/{file_name}",
                              record=f"{PARTS_DIR}/{part['part_id']}.json")
                # In a part record the path is from the asset's folder, as extraction's is.
                part["file"] = {"path": f"{workspace.name}/{listed['file']}",
                                "format": part["file"]["format"]}
                records.append(finish_part_record(
                    build_part_record(
                        part, asset_id=asset_id, source=inspection["source"],
                        unit_scale=inspection["scene"].get("scale_length"),
                        material_textures=textures, skeleton_profiles=profiles, pose=pose,
                        file_sha256=sha256_file(staging / file_name)),
                    part_segmentation(
                        label=part["label"], method=report["method"], model=report["model"],
                        source_object=target["name"], label_source=report["label_source"]["kind"],
                        boundary_refinement="cut" if cut_labels is not None else "none",
                        base=base, source_boundary_edge_count=part["source_boundary_edge_count"],
                        review_reasons=result["review_reasons"], checks=part["checks"],
                        confidence=report["confidence"],
                        not_checked=separated["not_checked"])))
            if records:
                parts_dir.mkdir(parents=True, exist_ok=True)
                for found in records:
                    name = Path(found["file"]["path"]).name
                    (staging / name).replace(parts_dir / name)
                    _write(parts_dir / f"{found['part_id']}.json", found)
                # Where the parts of this one mesh cut into each other, before anything
                # is assembled. Without it validation reviews every crossing, as before.
                try:
                    changed_first = cut_labels is not None or bool(args.job_workspace and json.loads(
                        (job_directory / MANIFEST_NAME).read_text(encoding="utf-8")
                    ).get("derived_from"))
                    _write(workspace / names["baseline"], make_baseline(
                        asset_id=asset_id,
                        measured_on="derived_copy" if changed_first else "source",
                        part_files={found["part_id"]: found["file"]["sha256"]
                                    for found in records},
                        measured=measure_parts(
                            blender, [(found["part_id"],
                                       parts_dir / Path(found["file"]["path"]).name)
                                      for found in records], timeout_seconds=3600,
                            converted=(converted_from[0], source) if converted_from else None,
                            asset=None if changed_first else source,
                            weld_tolerance=args.weld_tolerance,
                            **logs.keep("crossing_baseline")),
                        measured_at=report["created_at"], tool_version=__version__,
                        converted_from=converted_from[1] if converted_from else None))
                except (BlenderRunError, OSError, json.JSONDecodeError, KeyError,
                        ValueError) as error:
                    report["warnings"].append(
                        f"The parts' crossings were not measured: {error}")
        except (BlenderRunError, OSError, json.JSONDecodeError, KeyError, ValueError) as error:
            shutil.rmtree(parts_dir, ignore_errors=True)
            outcome.update(status="failed", reasons=["blender_error"], parts=[])
            if "separation_not_completed" not in result["review_reasons"]:
                result["review_reasons"].append("separation_not_completed")
            report["warnings"].append(f"The mesh could not be separated: {error}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            for path in (job_path, result_path, inspection_path):
                path.unlink(missing_ok=True)
        if sha256_file(source) != source_hash:
            report["source"]["unchanged"] = False
            shutil.rmtree(parts_dir, ignore_errors=True)
            return finish("failed", ["The source file changed while it was separated."])
        report["stages"]["separation"] = (
            "completed" if outcome["status"] == "separated" else "failed")
        separation_message = (
            "Parts: " + ", ".join(f"{part['label']} {part['polygon_count']} faces "
                                  f"({part['cut_boundary_edge_count']} edges opened)"
                                  for part in outcome["parts"]) + f". In {parts_dir}"
            if outcome["status"] == "separated" else
            f"Separation {outcome['status']}: " + ", ".join(outcome["reasons"]))

    judge()
    record, boundary = result["refinement"], result["boundary"]
    messages = [
        f"Object {target['name']}: {graph.face_count} faces, "
        f"{record['changed_face_count']} relabelled, {record['inferred_face_count']} filled in, "
        f"{record['islands_removed']} islands removed ({record['solver']}).",
        f"Boundary irregularity {boundary['before']['irregularity']} -> "
        f"{boundary['after']['irregularity']} degrees per vertex; "
        f"{boundary['before']['edge_count']} -> {boundary['after']['edge_count']} edges.",
    ]
    if cut_message:
        messages.append(cut_message)
    if separation_message:
        messages.append(separation_message)
    if report["confidence_details"]:
        scored = report["confidence_details"]
        messages.append(f"Confidence {scored['score']} ({scored['band']}); weakest: "
                        f"{scored['weakest_factor']}.")
    if record["error"]:
        messages.append(f"The given labels were kept: {record['error']}")
    if result["review_reasons"]:
        messages.append("Needs review: " + ", ".join(result["review_reasons"]))
    return finish("needs_review" if result["review_reasons"] else "completed", messages)
