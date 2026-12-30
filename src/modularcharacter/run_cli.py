"""`python -m modularcharacter run`: take assets from extraction to export in one command.

Runs the stages one after another, each as its own command would: `extract`
(which inspects and normalizes the pose), `segment --separate` when labels are
given for a mesh that holds body and clothing in one object, `convert` for the
garments named with `--convert`, `plan`, `assemble`, `validate`, `export`. It stops at the first stage that does not pass and writes one
report, `run-report.json`, that says how far it came, what every stage wrote
(with hashes) and what a person can do next.

An optional `--body-reconstruction` binding attaches an already-generated schema 1.1 body report and its exact artifacts to the plan; it does not generate that report.

It adds no judgement of its own and takes no shortcut: the pose requirement of
the gate and the refusal to export an unvalidated plan are always on here,
whatever the configuration file says. A result that needs review stops the
run; after `approve`, running again goes on from the approved state.

The report records how the run was given, so `modularcharacter resume <run>`
gives it again; that is this command with the same arguments. While a run
works, `running.json` in its folder says so, and the same run is not started a
second time. `modularcharacter stop <run>` asks a run that is going to stop
before its next stage; it then ends `cancelled`, and `resume` gives it again.
See docs/RUN.md.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter import cli, convert_cli, material_cli, segment_cli
from modularcharacter.adapters.process_log import logs_written
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError, BlenderRunError, run_blender_script, script_path,
)
from modularcharacter.config import ConfigError, PipelineConfig, load_config
from modularcharacter.core import running
from modularcharacter.core.compatibility.gate import difference_text
from modularcharacter.core.approval.body_reconstruction_store import (
    body_region_open_items, current_artifact_hashes, list_body_region_reviews,
)
from modularcharacter.core.approval.records import ApprovalError
from modularcharacter.core.approval.validation import CHECKS as APPROVABLE, open_reviews, results_of
from modularcharacter.core.review.page import PAGE_NAME, review_page
from modularcharacter.core.review.requests import GATE_REASONS as REVIEWABLE
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.materials.profiles import MaterialProfileError, load_profile

REPORT_NAME = "run-report.json"
SCHEMA_VERSION = "1.13"
STAGES = ("materials", "extract", "segment", "convert", "plan", "assemble", "validate", "export")
SEGMENTATION_DIR = "segmentation"
SEGMENTATION_REPORT = "segmentation-report.json"


class Stopped(Exception):
    """A stage did not pass; the run ends here."""

    def __init__(self, status: str, findings: list[str], next_steps: list[str] | None = None,
                 outputs: list[Path] | None = None) -> None:
        super().__init__(findings[0] if findings else status)
        self.status, self.findings = status, findings
        self.next_steps, self.outputs = next_steps or [], outputs or []


def run_id(hashes: list[str], name: str | None, mode: str | None,
           labels: tuple[str, str] | None = None,
           materials: dict[str, str] | None = None, anchors: str | None = None,
           parts: list[str] | None = None,
           body_binding_fingerprint: str | None = None,
           conversions: dict[str, str] | None = None,
           mappings: Sequence[str] = ()) -> str:
    key = "|".join(["run-v1", *hashes, name or "", mode or "", *(labels or ()),
                    *(f"material:{material}={profile}"
                      for material, profile in sorted((materials or {}).items())),
                    *((f"anchors:{anchors}",) if anchors else ()),
                    *((f"body-reconstruction:{body_binding_fingerprint}",)
                      if body_binding_fingerprint else ()),
                    *(f"part:{part}" for part in sorted(set(parts or ()))),
                    *(f"convert:{garment}={body}"
                      for garment, body in sorted((conversions or {}).items())),
                    *(f"mapping:{mapping}" for mapping in sorted(mappings))])
    return "run-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def described(paths: list[Path], root: Path) -> list[dict[str, Any]]:
    """Files a stage wrote, with their hashes, by path from the output root."""
    found = []
    for path in paths:
        path = path.resolve()
        try:
            shown = path.relative_to(root).as_posix()
        except ValueError:
            shown = str(path)
        found.append({"path": shown, "sha256": sha256_file(path) if path.is_file() else None})
    return found


# Written into a workspace after extraction, by a person or by later commands.
NOT_EXTRACTION = ("approvals.json", "segmentation/", "review/", "deformation-profile.json")


def unchanged(workspace: Path, sha256: str, settings: dict) -> dict | None:
    """The manifest of a workspace that still is what its extraction left: the same
    source, the same settings, every file as recorded. None otherwise."""
    path = workspace / cli.MANIFEST_NAME
    if not path.is_file():
        return None
    manifest = cli.read_json(path)
    # Where the output lies changes nothing in it. A relative output root is recorded and
    # an absolute one is not, and `resume` gives the root of the same run as an absolute one.
    recorded, wanted = ({key: value for key, value in (config or {}).items()
                         if key != "output_root"} for config in (manifest.get("config"), settings))
    if manifest.get("source", {}).get("sha256") != sha256 or recorded != wanted:
        return None
    if manifest.get("tool", {}).get("version") != __version__:
        return None
    for name, recorded in manifest.get("files", {}).items():
        if name.startswith(NOT_EXTRACTION):
            continue
        if not (workspace / name).is_file() or sha256_file(workspace / name) != recorded:
            return None
    return manifest


def extracted_before(job: cli.Job) -> tuple[Path, dict] | None:
    """The workspace an earlier, identical extraction of this source left, with its
    manifest: the source's own, or the one of the copy its pose was converted in."""
    settings = job.recorded_config()
    manifest = unchanged(job.workspace, job.sha256, settings)
    if manifest is None:
        return None
    workspace = job.workspace
    derived = manifest["stages"].get("pose_normalization", {}).get("derived_asset_id")
    if derived:
        file_hash = manifest["files"].get(
            manifest["stages"]["pose_normalization"].get("derived_file") or "")
        workspace = workspace.parent / derived
        manifest = unchanged(workspace, file_hash or "", settings)
        if manifest is None:
            return None
    if manifest["stages"].get("extraction", {}).get("status") != "completed":
        return None
    return workspace, manifest


MATERIAL_MANIFEST = "material-manifest.json"


def refined_before(folder: Path, sha256: str, asked: dict[str, str]) -> dict | None:
    """The manifest of a refinement of this source with these profiles whose files
    are all still what it wrote, or None."""
    try:
        manifest = cli.read_json(folder / MATERIAL_MANIFEST)
        same = (manifest["source"]["sha256"] == sha256 and manifest["operation"] == "refine"
                and manifest["mode"] == "parameters" and manifest["status"] == "completed"
                and manifest["output"] in manifest["files"]
                and {entry["source_material"]: entry["profile_id"]
                     for entry in manifest["materials"]} == asked
                and all(not ({"ai", "baked"} & set(entry)) for entry in manifest["materials"])
                and all(sha256_file(folder / name) == recorded
                        for name, recorded in manifest["files"].items()))
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return None
    return manifest if same else None


def materials_stage(sources: list[Path], config: PipelineConfig, state: dict) -> dict:
    """Refine the named materials of the one input in a derived copy, which the
    stages after this one work on. The numbers of a profile only: nothing is
    repainted or baked here."""
    source, asked = sources[0], state["materials"]
    root = Path(config.output_root).resolve()
    folder = root / ("asset-" + sha256_file(source)[:16]) / "materials"
    manifest = refined_before(folder, sha256_file(source), asked)
    findings = []
    if manifest is not None:
        # Refining again would write another file, and so another asset with new parts.
        findings.append("Refined before from the same file with the same profiles and "
                        "unchanged since, not refined again.")
    else:
        said, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(errors):
            code = material_cli.main([
                "refine", str(source), "--mode", "parameters", "--output-root", str(root),
                *(option for material, profile in sorted(asked.items())
                  for option in ("--material", f"{material}={profile}")),
                "--blender", str(cli.find_blender(config.blender.executable))])
        if code == 2 or not (folder / MATERIAL_MANIFEST).is_file():
            raise Stopped("failed", [line for line in errors.getvalue().splitlines() if line]
                          or ["`material refine` wrote no manifest."])
        manifest = cli.read_json(folder / MATERIAL_MANIFEST)
        told = [line.strip() for line in said.getvalue().splitlines()[1:]
                if line.startswith("  ")]
        if manifest["status"] != "completed":
            raise Stopped(manifest["status"] if manifest["status"] == "needs_review"
                          else "failed",
                          [f"Material refinement {manifest['status']}.", *told],
                          outputs=[folder / MATERIAL_MANIFEST])
    findings += [f"{entry['source_material']}: {entry['profile_id']}, "
                 f"{len(entry['changes'])} values changed"
                 + (f", {len(entry['skipped'])} left as they were" if entry["skipped"] else "")
                 + "." for entry in manifest["materials"]]
    findings += [f"warning: {warning}" for warning in manifest["warnings"]]
    refined = folder / manifest["output"]
    state["sources"] = [refined]
    return {"findings": findings, "outputs": [folder / MATERIAL_MANIFEST, refined]}


def extract_stage(sources: list[Path], config: PipelineConfig, state: dict) -> dict:
    workspaces, outputs, findings = [], [], []
    sources = state["given"] = state.get("sources", sources)
    for source in sources:
        job = cli.Job(source, config)
        before = extracted_before(job)
        if before is not None:
            # Extracting again would write the same parts under new dates, and end
            # every approval a person gave for the files as they are.
            workspace, manifest = before
            count = manifest["stages"]["extraction"]["part_count"]
            pose = manifest["stages"].get("pose_normalization", {})
            workspaces.append(workspace)
            derived = workspace != job.workspace
            state.setdefault("files", []).append(
                job.workspace / "derived" / f"{manifest['asset_id']}.blend" if derived
                else source)
            state.setdefault("converted_from", []).append(job.source if derived else None)
            outputs.append(workspace / cli.MANIFEST_NAME)
            findings.append(
                f"{source.name}: asset {manifest['asset_id']}, {count} parts, pose "
                f"{pose.get('result_pose')} ({pose.get('result')}); extracted before with "
                "the same settings and unchanged since, not extracted again.")
            continue
        job, records = job.extract()
        state.setdefault("converted_from", []).append(job.converted_from)
        workspaces.append(job.workspace)
        state.setdefault("files", []).append(job.source)   # the copy, when the pose was converted
        outputs.append(job.workspace / cli.MANIFEST_NAME)
        findings.append(f"{source.name}: asset {job.asset_id}, {len(records)} parts, pose "
                        f"{job.pose['label']} ({job.pose['status']}).")
        if not records:
            raise Stopped("failed", [*findings, f"{source.name} has no parts to extract."],
                          outputs=outputs)
    state["workspaces"] = workspaces
    return {"findings": findings, "outputs": outputs}


def shell_unit(path: str) -> list[str]:
    """The option that says what a shell is in this label file, when the file says:
    one completed after a vote numbers raw shells, and `segment` assumes welded ones."""
    try:
        unit = json.loads(Path(path).read_text(encoding="utf-8")).get("unit")
    except (OSError, json.JSONDecodeError, AttributeError):
        return []                      # `segment` will say what is wrong with the file
    return ["--shell-unit", unit] if unit in ("raw", "welded") else []


# How `segment` is asked for each kind of label file, and how its report names the file.
SEGMENT_OPTIONS = {
    "labels": ("file", lambda path: ["--labels", path]),
    "shell-labels": ("shells", lambda path: ["--shell-labels", path, *shell_unit(path)]),
    # Words for local models: only shells the masks agree on get a label, the rest
    # stay unknown for a person. The settings are those the vote was calibrated with.
    "words": ("text", lambda path: ["--sam2-text", path, "--unmasked-label", "unknown",
                                    "--shell-vote", "--shell-unit", "raw"]),
}
VOTED_LABELS = "shell-labels-voted.json"
OPEN_SHELLS_LISTED = 40


def shells_to_complete(voted: Path, source: Path, run_dir: Path,
                       config: PipelineConfig) -> tuple[Path, Path | None, list[str]]:
    """What a person needs to name the shells a vote left open: a copy of the voted
    labels to fill in, outside the workspace, and a picture of every shell.

    Returns the file, the folder of pictures (None when they could not be drawn)
    and the numbers of the open shells. A copy a person already changed is kept.
    """
    labels = cli.read_json(voted)
    open_shells = [number for number, label in labels["shells"].items() if label == "unknown"]
    todo = run_dir / "shell-labels-to-complete.json"
    theirs = cli.read_json(todo) if todo.is_file() else None
    same_mesh = theirs is not None and all(
        theirs.get(key) == labels.get(key) for key in ("object", "unit", "face_count",
                                                      "shell_count"))
    if not same_mesh:
        cli.write_json(todo, labels)
    listing = run_dir / "shells"
    found = sorted(listing.glob("*/segmentation/shells"))
    if not found:
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            # Its own folder: a listing in the job workspace would replace the segmentation.
            segment_cli.main([str(source), "--list-shells", "--shell-unit", labels["unit"],
                              "--output-root", str(listing), "--blender",
                              str(cli.find_blender(config.blender.executable))])
        found = sorted(listing.glob("*/segmentation/shells"))
    return todo, (found[0] if found and any(found[0].glob("*.png")) else None), open_shells


def labels_of(report: dict) -> tuple[str | None, str | None]:
    """What a segmentation report says its labels came from: kind and file hash."""
    prompt = ((report.get("vision") or {}).get("model") or {}).get("prompt_source") or {}
    if prompt.get("kind") == "text":
        voted = (report.get("evidence") or {}).get("shell_vote")
        return ("text" if voted else None), prompt.get("sha256")
    labels = report.get("label_source") or {}
    return labels.get("kind"), labels.get("sha256")


def segmented_before(folder: Path, file_hash: str, kind: str, labels_hash: str) -> dict | None:
    """The report of an earlier segmentation of the same file by the same labels
    whose parts are still the files it wrote. None otherwise."""
    path = folder / SEGMENTATION_REPORT
    if not path.is_file():
        return None
    report = cli.read_json(path)
    source = report.get("source") or {}
    separation = report.get("separation") or {}
    if (source.get("sha256") != file_hash or labels_of(report) != (kind, labels_hash)
            or separation.get("status") != "separated"
            or report.get("tool", {}).get("version") != __version__
            or (report.get("reconstruction") or {}).get("status") not in (None, "not_requested")):
        return None
    for part in separation.get("parts") or []:
        record_path, part_path = folder / part["record"], folder / part["file"]
        if not record_path.is_file() or not part_path.is_file():
            return None
        if cli.read_json(record_path)["file"].get("sha256") != sha256_file(part_path):
            return None
    return report if separation.get("parts") else None


def segment_stage(config: PipelineConfig, state: dict) -> dict:
    """Divide the one asset into a part per label, in its job workspace."""
    kind, labels = state["labels"]
    workspace, source = state["workspaces"][0], state["files"][0]
    folder = workspace / SEGMENTATION_DIR
    recorded_as, options = SEGMENT_OPTIONS[kind]
    report = segmented_before(folder, sha256_file(source), recorded_as, sha256_file(labels))
    findings = []
    if report is not None:
        # Segmenting again would write the same parts anew, and end an approval of them.
        findings.append("Segmented before from the same file and labels and unchanged since, "
                        "not segmented again.")
    else:
        said, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(errors):
            code = segment_cli.main([
                str(source), "--job-workspace", str(workspace), *options(str(labels)),
                *(["--converted-from", str(state["converted_from"][0])]
                  if state.get("converted_from", [None])[0] else []),
                "--separate", "--blender", str(cli.find_blender(config.blender.executable))])
        if code == 2 or not (folder / SEGMENTATION_REPORT).is_file():
            raise Stopped("failed", [line for line in errors.getvalue().splitlines() if line]
                          or ["`segment` wrote no report."])
        report = cli.read_json(folder / SEGMENTATION_REPORT)
    separation = report.get("separation") or {}
    parts = separation.get("parts") or []
    outputs = [folder / SEGMENTATION_REPORT,
               *(folder / part[key] for part in parts for key in ("file", "record"))]
    findings.append(f"Segmentation {report['status']}: " + ", ".join(
        f"{part['label']} {part['polygon_count']} faces" for part in parts) + ".")
    if report["status"] == "failed" or separation.get("status") != "separated" or not parts:
        raise Stopped("failed", [*findings, *map(str, report.get("review_reasons") or []),
                                 *map(str, separation.get("reasons") or [])], outputs=outputs)
    vote = (report.get("evidence") or {}).get("shell_vote") if kind == "words" else None
    if vote:
        decided = vote["shells_by_outcome"].get("decided", 0)
        findings.append(f"The masks decided {decided} of {vote['shell_count']} shells "
                        f"({vote['decided_area_ratio']:.0%} of the surface).")
        if decided < vote["shell_count"]:
            # Parts with a share nobody named are not planned: a person names the rest.
            todo, pictures, open_shells = shells_to_complete(
                folder / VOTED_LABELS, source, state["run_dir"], config)
            listed = ", ".join(open_shells[:OPEN_SHELLS_LISTED]) + (
                f" and {len(open_shells) - OPEN_SHELLS_LISTED} more"
                if len(open_shells) > OPEN_SHELLS_LISTED else "")
            raise Stopped("needs_review", findings, [
                f"{len(open_shells)} shells have no label: {listed}. Give each its label in "
                f"{todo}, where they are marked unknown"
                + (f" (pictures: {pictures}, shell_<number>.png)" if pictures else
                   " (their pictures could not be drawn; `segment <file> --list-shells "
                   "--shell-unit raw` draws them)")
                + f", and run again with --segment-shell-labels {todo}."],
                [*outputs, folder / VOTED_LABELS, todo])
    state["plan_from"] = [folder]
    if report["status"] != "completed":
        # Not stopped here: the gate decides, and takes a person's approval if there is one.
        findings.append("Needs review: " + ", ".join(report.get("review_reasons") or []) + ".")
        return {"status": "needs_review", "findings": findings, "outputs": outputs}
    return {"findings": findings, "outputs": outputs}


def convert_stage(config: PipelineConfig, state: dict) -> dict:
    """Fit the garments named with `--convert` to the skeleton of the first input, as
    `convert` does, each with the weights of the body named for it. A garment whose own
    review, or the body's, is still open is not converted: the gate stops the run for that
    review at `plan`. The same conversion as before is kept, and its approval with it.
    A garment on a skeleton with other bones is converted with the mapping file given for
    that skeleton (`--mapping`); without one the run stops and says how to draft it."""
    target = state["workspaces"][0]
    where = {part["part_id"]: workspace for workspace in state["workspaces"]
             for part in cli.load_workspace_parts(workspace)[0]}
    findings, outputs = [], []
    state["converted"], state["conversions"], state["waiting"] = {}, {}, set()
    mappings = {mapping["source_skeleton_profile_id"]: mapping
                for mapping in state.get("mappings") or []}
    sources = {part["part_id"]: (part.get("rig") or {}).get("skeleton_profile_id")
               for workspace in state["workspaces"]
               for part in cli.load_workspace_parts(workspace)[0]}
    if idle := sorted(mapping["path"].name for skeleton, mapping in mappings.items()
                      if skeleton not in {sources.get(name) for name in state["convert"]}):
        raise Stopped("failed", [f"No garment named with --convert is on the skeleton of "
                                 f"{', '.join(idle)}."],
                      ["Leave the file out, or name the garment it is for with --convert."])
    for garment_id, body_id in sorted(state["convert"].items()):
        if garment_id not in where or where.get(body_id) != target:
            raise Stopped("failed", [
                f"--convert {garment_id}={body_id}: "
                + (f"no input has a part {garment_id}." if garment_id not in where else
                   f"the first input, whose skeleton is the target, has no part {body_id}."),
                *parts_to_choose_from(state)], ["Run again with the IDs listed."], outputs)
        profile = cli.load_target_profile(target)
        sides = [(convert_cli.Side(where[garment_id], garment_id, "garment"), garment_id),
                 (convert_cli.Side(target, body_id, "reference body"), body_id)]
        codes = {part_id: side.missing(profile) for side, part_id in sides}
        if (missing := {code for found in codes.values() for code in found}) and (
                missing <= set(REVIEWABLE)):
            state["waiting"].add(garment_id)
            findings.append(
                f"{garment_id} is not converted yet; first a person has to review "
                + " and ".join(f"the {REVIEWABLE[code]} of {part_id}"
                               for part_id, found in codes.items() for code in found) + ".")
            continue
        mapping = mappings.get(sources[garment_id])
        rig = sides[0][0].part.get("rig") or {}
        if (mapping is None and rig.get("status") == "skinned"
                and rig.get("skeleton_fingerprint") != profile.get("skeleton_fingerprint")):
            raise Stopped("failed", [
                f"{garment_id} is on a skeleton with other bones than the target's, and no "
                "mapping file says which answers to which."], [
                "Draft one with `convert "
                f'"{where[garment_id]}" --part {garment_id} --target "{target}" '
                f"--body {body_id} --propose-mapping <file>`, go through it (docs/CONVERSION.md) "
                "and run again with the same inputs and options and `--mapping <file>`."], outputs)
        if mapping and sha256_file(mapping["path"]) != mapping["sha256"]:
            raise Stopped("failed", [f"{mapping['path'].name} changed while the run was going."],
                          ["Run again."], outputs)
        record, workspace = convert_cli.convert(where[garment_id], garment_id, target, body_id,
                                                config, mapping=mapping and mapping["path"])
        outputs += [workspace / convert_cli.RECORD_NAME,
                    *(workspace / picture["file"] for picture in record.get("pictures") or [])]
        if record["status"] != "needs_review":
            raise Stopped("failed", [f"{garment_id} could not be converted.",
                                     *record["reasons"]], outputs=outputs)
        part_id = record["output"]["part_id"]
        state["converted"][garment_id], state["conversions"][part_id] = part_id, workspace
        findings += [f"{garment_id} was converted for {body_id}: {part_id} "
                     f"({record['conversion_id']}).", *record["reasons"]]
    return {"findings": findings, "outputs": outputs,
            **({"status": "needs_review"} if state["waiting"] else {})}


def parts_with_conversions(state: dict) -> list[str]:
    """The parts to plan when garments were converted: the ones chosen, or all of them,
    with every converted garment in the place of the one it was made of."""
    parts = state.get("parts") or [part["part_id"] for workspace in state["workspaces"]
                                   for part in cli.load_workspace_parts(workspace)[0]]
    return [state["converted"].get(part, part) for part in parts]


REVIEW_PICTURES = "review"
PICTURES_OF = "pictures.json"


def review_pictures(folder: Path, files: list[tuple[str, Path]],
                    config: PipelineConfig) -> list[Path]:
    """Draw each file from the front, the side and the back, three views side by side
    in `<name>.png`, for a person to look at. Returns the pictures, or nothing when
    this Blender cannot draw here: the pictures judge nothing and the run does not
    depend on them. Pictures of unchanged files are not drawn again."""
    drawn = {name: sha256_file(file) for name, file in files}
    sheets = [folder / f"{name}.png" for name, _ in files]
    try:
        if cli.read_json(folder / PICTURES_OF) == drawn and all(s.is_file() for s in sheets):
            return sheets
    except (OSError, json.JSONDecodeError):
        pass
    folder.mkdir(parents=True, exist_ok=True)
    job, result = folder / ".job.json", folder / ".result.json"
    try:
        cli.write_json(job, {"output_dir": str(folder), "width": 512, "height": 768,
                             "color_attribute": None,
                             "files": [{"stem": name, "file": str(file)}
                                       for name, file in files]})
        blender = cli.find_blender(config.blender.executable)
        run_blender_script(blender, script_path("blender_render_views.py"),
                           ["--job", str(job), "--result", str(result)], timeout_seconds=600,
                           **cli.blender_log(folder.parent, "review_pictures", config, blender))
        done = cli.read_json(result)["files"]
    except (BlenderRunError, OSError, KeyError, json.JSONDecodeError):
        return []
    finally:
        job.unlink(missing_ok=True)
        result.unlink(missing_ok=True)
    if not all(any(entry["coverage"].values()) for entry in done) or not all(
            sheet.is_file() for sheet in sheets):
        return []          # empty pictures: no display driver
    cli.write_json(folder / PICTURES_OF, drawn)
    return sheets


VALIDATION_PICTURES = "validation"
# The colour attribute each review file of `validate` is drawn by.
REVIEW_ATTRIBUTES = {"pose_deformation": "edge_change", "intersections": "intersection",
                     "seams": "open_edges"}


def validation_pictures(state: dict, plan: dict, config: PipelineConfig) -> list[Path]:
    """Draw the assembled character and every review file `validate` wrote, from the
    front, the side and the back, with a closer view of what a file marks red.
    Returns the pictures, or nothing when this Blender cannot draw here.

    `pictures.json` beside them names the assembled file as what each was drawn of:
    the review files are made of it, and an approval of a check is of that file."""
    directory = state["plan"].parent
    folder = state["run_dir"] / REVIEW_PICTURES / VALIDATION_PICTURES
    shutil.rmtree(folder, ignore_errors=True)   # pictures of an earlier validation
    files = [{"stem": "assembled", "file": str(directory / plan["output"]["path"])}]
    files += [{"stem": review["check"], "file": str(directory / review["file"]),
               "color_attribute": REVIEW_ATTRIBUTES[review["check"]]}
              for review in plan["validation"].get("review_files", [])
              if review["check"] in REVIEW_ATTRIBUTES]
    folder.mkdir(parents=True, exist_ok=True)
    job, result = folder / ".job.json", folder / ".result.json"
    try:
        cli.write_json(job, {"output_dir": str(folder), "width": 512, "height": 768,
                             "color_attribute": None, "files": files})
        blender = cli.find_blender(config.blender.executable)
        run_blender_script(blender, script_path("blender_render_views.py"),
                           ["--job", str(job), "--result", str(result)], timeout_seconds=600,
                           **cli.blender_log(state["run_dir"], "validation_pictures", config, blender))
        done = cli.read_json(result)["files"]
    except (BlenderRunError, OSError, KeyError, json.JSONDecodeError):
        return []
    finally:
        job.unlink(missing_ok=True)
        result.unlink(missing_ok=True)
    sheets = [folder / name for entry in done
              for name in (entry["sheet"], (entry.get("detail") or {}).get("sheet")) if name]
    if not all(any(entry["coverage"].values()) for entry in done) or not all(
            sheet.is_file() for sheet in sheets):
        return []          # empty pictures: no display driver
    cli.write_json(folder / PICTURES_OF, {sheet.stem: plan["output"]["sha256"]
                                          for sheet in sheets})
    return sheets


def files_to_review(subjects: list[str], assets: set[str], state: dict) -> list[tuple[str, Path]]:
    """What a person compares for each review the gate asks for: an asset as it was
    given and as its pose was converted, and the parts a segmentation made."""
    files: list[tuple[str, Path]] = []
    if "pose" in subjects:
        several = len(state["workspaces"]) > 1
        for number, (workspace, given, worked) in enumerate(
                zip(state["workspaces"], state["given"], state["files"], strict=True), 1):
            if workspace.name not in assets:
                continue
            name = f"pose_{number}" if several else "pose"
            if worked != given:
                files += [(f"{name}_source", given), (f"{name}_converted", worked)]
            else:
                files.append((name, given))
    if "segmentation" in subjects:
        for folder in state.get("plan_from") or []:
            parts = (cli.read_json(folder / SEGMENTATION_REPORT).get("separation") or {})
            files += [(f"segmentation_{part['label']}", folder / part["file"])
                      for part in parts.get("parts") or []]
    return files


OTHER_SKELETON = {"skeleton_structure_mismatch", "bind_pose_mismatch", "skeleton_size_mismatch"}


def parts_to_choose_from(state: dict) -> list[str]:
    """One line per asset of a run with several: the parts `--part` can name."""
    return [f"Parts of {source.name}: "
            + ", ".join(map(cli.part_name, cli.load_workspace_parts(workspace)[0])) + "."
            for source, workspace in zip(state["given"], state["workspaces"], strict=True)]


def plan_stage(config: PipelineConfig, state: dict) -> dict:
    workspaces = state.get("plan_from") or state["workspaces"]
    workspaces = [*workspaces, *state.get("conversions", {}).values()]
    # An assembly of the same parts under the same decisions is kept: approvals of
    # what validation sent to review are of that file.
    anchors = state.get("anchors")
    if anchors and (not anchors[0].is_file() or sha256_file(anchors[0]) != anchors[1]):
        raise cli.UsageError(f"Anchor file {anchors[0].name} was changed or removed while the "
                             "run was going; it is not the file this run was given")
    chosen = state.get("parts")
    planned = parts_with_conversions(state) if state.get("convert") else chosen
    body = state.get("body_reconstruction")
    try:
        result, path = cli.plan(workspaces, state["workspaces"][0], config, None, planned,
                                anchor_file=anchors[0] if anchors else None, keep_assembled=True,
                                # Its own folder: runs of these parts without the evidence
                                # share the plain plan, and must neither get nor lose it.
                                variant=f"body-{body_fingerprint(body)[:16]}" if body else None)
    except cli.UnknownPartError as error:
        raise Stopped("failed", [str(error)], [
            "Run again with the same inputs and `--part` for each part to use, by the IDs "
            "listed."]) from error
    if body is not None:
        body_asset_id = body["asset_id"]
        planned_assets = {entry.get("source_asset_id") for entry in result.get("parts", [])
                          if isinstance(entry, dict)}
        if body_asset_id not in planned_assets:
            raise cli.UsageError(
                f"Body reconstruction report asset {body_asset_id!r} is not among the planned source assets.")
        result["body_reconstruction"] = body
        cli.write_json(path, result)
    state["plan"] = path
    state["assembled_before"] = result["status"] in ("assembled", "validated")
    state["approvals_used"] = result["policy"].get("approvals_used", [])
    summary = result["summary"]
    findings = [f"Plan {result['assembly_id']}: {summary['accepted']} of "
                f"{summary['part_count']} parts accepted."]
    if chosen:
        findings.append(f"Only the parts chosen with --part were planned: {', '.join(chosen)}.")
    elif len(state["workspaces"]) > 1:
        findings += parts_to_choose_from(state)
    if result["status"] == "planned" or state["assembled_before"]:
        if state["approvals_used"]:
            findings.append("Parts were accepted on a person's approval of a reviewed result: "
                            + ", ".join(state["approvals_used"]) + ".")
        return {"findings": findings, "outputs": [path]}
    rejected = [entry for entry in result["parts"] if not entry["accepted"]]
    findings += [f"{entry['part_id']}: {', '.join(entry['reason_codes'])}"
                 + (f". {told}" if (told := difference_text(entry)) else "") for entry in rejected]
    # A garment that waits to be converted is on another skeleton still: the conversion
    # answers that, once the reviews it rests on are given.
    waiting = state.get("waiting") or set()
    codes_of = {entry["part_id"]: set(entry["reason_codes"]) - (
        OTHER_SKELETON if entry["part_id"] in waiting else set()) for entry in rejected}
    codes = {code for found in codes_of.values() for code in found}
    if waiting and not codes:       # the body it waits for is not one of the parts planned
        raise Stopped("needs_review", findings, [
            f"{', '.join(sorted(waiting))} waits for a review of the body it is converted for, "
            "which --part leaves out: see stage convert. Record that review with `approve "
            f'"{state["workspaces"][0]}" --subject <pose or segmentation> --reviewer <name>` '
            "and run again with the same inputs."], [path])
    if codes <= set(REVIEWABLE):
        # Only reviews stand in the way. A person can look and record an approval.
        asked: dict[str, set[str]] = {}
        for entry in rejected:
            for code in codes_of[entry["part_id"]]:
                # A converted garment rests in the pose of the body's asset.
                of_body = code == "pose_not_validated" and entry.get("conversion")
                asked.setdefault(REVIEWABLE[code], set()).add(
                    entry["conversion"]["body"]["asset_id"] if of_body
                    else entry.get("source_asset_id") or "?")
        steps = conversion_steps(asked.pop("conversion", set()), state)
        if not asked:
            raise Stopped("needs_review", findings, steps, [path])
        folder = state["run_dir"] / REVIEW_PICTURES
        files = [file for subject in sorted(asked)
                 for file in files_to_review([subject], asked[subject], state)]
        pictures = review_pictures(folder, files, config)
        steps += [
            f"Review the {subject} of {', '.join(sorted(asked[subject]))}; if it may pass, "
            f"record it with `approve <workspace> --subject {subject} --reviewer <name>` and "
            "run again with the same inputs."
            for subject in sorted(asked)]
        # Something to start from. They show shape and textures as Blender reads the
        # files; an approval is of the result, which the files themselves are.
        steps.append(
            f"Pictures of what is to be reviewed, from the front, the side and the back: "
            f"{folder} ({', '.join(picture.name for picture in pictures)}). Name the ones "
            "you looked at with `approve --reviewed` and their hashes go into the record."
            if pictures else
            "Pictures of what is to be reviewed could not be drawn by this Blender; "
            "`python tools/render_views.py` draws a file where Blender can render.")
        raise Stopped("needs_review", findings, steps, [path, *pictures])
    hints = []
    if codes & OTHER_SKELETON:
        # Nothing a person can approve or set makes these fit: they can only be left out.
        others = [entry["part_id"] for entry in rejected
                  if OTHER_SKELETON & set(entry["reason_codes"])]
        left = [entry["part_id"] for entry in result["parts"] if entry["part_id"] not in others]
        hints.append(
            f"Not on the skeleton of the first input: {', '.join(others)}. Parts of different "
            "skeletons cannot be combined (docs/COMPATIBILITY.md): no approval changes that. "
            "A garment whose skeleton has the same bones in other places can be fitted with "
            "`--convert GARMENT=BODY`, and one with other bones with a mapping file besides "
            "(`--mapping`, docs/CONVERSION.md). Use parts that share one skeleton"
            + (f"; to go on without these, run again with the same inputs and "
               f"{' '.join(f'--part {part}' for part in left)}." if left else
               ", or give the asset whose skeleton they are on first."))
    if "category_unknown" in codes:
        hints.append(
            "A part has no category. Give the object or material a category rule "
            "(extraction.category_rules); a mesh that holds body and clothing in one object "
            "is first divided with `segment --separate`, which this command does not run.")
    if codes & {"not_rigged", "rigid_attachment_unsupported"}:
        rigid = [entry["part_id"] for entry in rejected
                 if {"not_rigged", "rigid_attachment_unsupported"} & set(entry["reason_codes"])]
        hints.append(
            f"No skin weights, and nothing says where it belongs: {', '.join(rigid)}. Name a "
            f"bone of skeleton {result['target_skeleton_profile_id']} and a place on it for each "
            "in an anchor file (docs/ASSEMBLY.md), and run again with `--anchors FILE` and the "
            "same inputs.")
    if misplaced := codes & {"anchor_bone_unknown", "anchor_bone_not_deform",
                             "anchor_not_applicable", "anchor_without_skeleton"}:
        hints.append(
            f"The anchor file does not fit these parts ({', '.join(sorted(misplaced))}). Correct "
            "it (docs/ASSEMBLY.md) and run again with it.")
    raise Stopped("failed", findings, hints, [path])


def conversion_steps(assets: set[str], state: dict) -> list[str]:
    """What a person does about the garments this run converted and nobody approved yet.
    Their pictures were drawn with them and lie in their own workspaces."""
    steps = []
    for workspace in state.get("conversions", {}).values():
        if workspace.name not in assets:
            continue
        record = cli.read_json(workspace / convert_cli.RECORD_NAME)
        shown = ([picture["file"] for picture in record.get("pictures") or []]
                 or [record["output"]["review_file"]])
        steps.append(
            f"Review the conversion of {record['source']['part_id']}: look at "
            f"{', '.join(Path(name).name for name in shown)} in {workspace / cli.REVIEW_DIR}. "
            f'If it may pass, record it with `approve "{workspace}" --subject conversion '
            "--reviewer <name> --reviewed <what was looked at>` and run again with the same "
            "inputs. Its skin weights are not the author's.")
    return steps


def assemble_stage(config: PipelineConfig, state: dict) -> dict:
    if state.get("assembled_before"):
        result = cli.read_json(state["plan"])
        output = state["plan"].parent / result["output"]["path"]
    else:
        result, output = cli.assemble(state["plan"], config, [])
    findings = [f"{len(result['parts'])} parts on one skeleton; categories "
                f"{result['validation']['categories']}."]
    if state.get("assembled_before"):
        findings.append("Assembled before from the same parts with the same decisions and "
                        "unchanged since, not assembled again.")
    findings += [
        f"{part['part_id']} has the vertex positions of the body candidate: "
        f"{part['body_candidate']['moved_vertex_count']} of "
        f"{part['body_candidate']['vertex_count']} vertices moved, up to "
        f"{part['body_candidate']['max_displacement']:g} units."
        for part in result["assembly"]["parts"] if part.get("body_candidate")]
    findings += result["validation"]["category_findings"]
    findings += cli.slot_sentences(result["validation"])
    return {"findings": findings, "outputs": [state["plan"], output]}


def validate_stage(config: PipelineConfig, state: dict) -> dict:
    result = cli.validate(state["plan"], config)
    checks = result["validation"]
    outputs = [state["plan"], *(state["plan"].parent / review["file"]
                                for review in checks.get("review_files", []))]
    findings = [f"Validation {checks['result']}."]
    # What nobody is asked about here because a person approved it in another assembly.
    kept = checks.get("approved_pairs", [])
    state["approved_pairs"] = [{**{key: pair[key] for key in ("a", "b", "pair_id")},
                                "approval_id": pair["approval"]["approval_id"]} for pair in kept]
    findings += [f"{pair['a']} and {pair['b']} cross as {pair['approval']['reviewer']} approved "
                 f"in {pair['assembly_id']} ({pair['pair_id']}, {pair['approval']['kind']})."
                 for pair in kept]
    if result["status"] == "validated":
        return {"findings": findings, "outputs": outputs}
    findings += [f"{check}: {text}" for check, texts in checks["findings"].items()
                 for text in texts]
    if checks["result"] == "failed":
        raise Stopped("failed", findings, outputs=outputs)
    # A person can let a reviewed check pass; the run goes on when every one that
    # needs review has an approval that still stands.
    standing = cli.validation_approvals(state["plan"], result)
    waiting, closed = open_reviews(checks, standing)
    if not waiting and not closed:
        state["validation_approvals"] = [standing[check]["approval_id"]
                                         for check in sorted(standing)]
        return {"findings": findings + [
            "Reviewed checks were accepted on a person's approval: " + ", ".join(
                f"{check} ({standing[check]['approval_id']})" for check in sorted(standing))
            + "."], "outputs": outputs}
    steps = ["Look at the findings" + (" and the review files" if len(outputs) > 1 else "")
             + "."]
    pictures = validation_pictures(state, result, config)
    outputs += pictures
    if waiting:
        steps.append(
            "If a check may pass, record it with `approve "
            f"{state['plan'].parent} --subject validation --check <check> --reviewer <name>` "
            f"({', '.join(waiting)}; pose_deformation needs --reviewed with the pictures "
            "looked at) and run again with the same inputs.")
    if closed:
        steps.append(", ".join(closed) + " did not pass and cannot be approved.")
    steps.append("`export --allow-unvalidated` writes a diagnostic export that is marked "
                 "as not validated.")
    steps.append(
        f"Pictures of the assembled character and of what each check marks: "
        f"{pictures[0].parent} ({', '.join(picture.name for picture in pictures)}). Name the "
        "ones you looked at with `approve --reviewed`."
        if pictures else
        "Pictures of what is to be reviewed could not be drawn by this Blender; open the "
        "review files in Blender.")
    raise Stopped("needs_review", findings, steps, outputs)


def export_stage(config: PipelineConfig, state: dict) -> dict:
    if state.get("body_reconstruction"):
        waiting, closed = cli.body_reconstruction_open_items(
            state["plan"], cli.read_json(state["plan"]))
        if waiting and not closed:      # anything else is refused by the export itself
            raise Stopped("needs_review", waiting, [
                f"Look at the candidate mesh of each body region. `reviews {state['run_dir']}` "
                f"lists the regions with their request IDs; record each with `decide "
                f"{state['run_dir']} <request ID> --decision approve --reviewer <name>` and run "
                "again with the same inputs.",
                "The assembled body already has the candidate's vertex positions; an approval "
                "releases the export of it."], [state["plan"]])
    manifest, directory = cli.export(state["plan"], config, state["name"])
    # The plan too: export records itself in it, so it is not the file validation left.
    files = [state["plan"], directory / "export.json", directory / manifest["combined"]["file"],
             directory / manifest["review"]["file"],
             *(directory / part["file"] for part in manifest["parts"]),
             *(directory / texture["file"] for texture in manifest["textures"])]
    return {"findings": [f"Exported {manifest['name']}: {len(manifest['parts'])} part files."],
            "outputs": files}


def run(sources: list[Path], config: PipelineConfig, name: str | None,
        labels: tuple[str, Path] | None = None,
        materials: dict[str, str] | None = None, *, anchors: Path | None = None,
        parts: list[str] | None = None, invocation: dict[str, Any] | None = None,
        must_be: str | None = None, command: str = "run",
        body_reconstruction: dict[str, Any] | None = None,
        body_binding_fingerprint: str | None = None,
        conversions: dict[str, str] | None = None,
        mapping_files: Sequence[Path] = ()) -> tuple[dict, Path]:
    """Run the stages over `sources`; write and return the report and its path.

    `labels` asks for segmentation: ("labels", "shell-labels" or "words", the file).
    `materials` asks for material refinement: a profile ID per material name.
    `anchors` is an anchor file for the parts without skin weights (`plan --anchors`).
    `parts` are the IDs of the parts to plan (`plan --part`); all of them when not given.
    `conversions` names the garments to fit to the first input's skeleton (`convert`) and
    for each the body whose weights it gets, both by part ID. `mapping_files` say, for
    garments whose skeleton has other bones, which of them answer to the target's.
    `invocation` is what the command line gave, for the report (`invocation_of`).
    `must_be` is the ID this run has to have (`resume`); with another, nothing is run.

    While the stages work, `running.json` in the run's folder says so
    (`core/running.py`); raises `running.RunInProgress` when the same run is
    going already.
    """
    sources = [source.expanduser().resolve() for source in sources]
    for source in sources:
        if not source.is_file():
            raise cli.UsageError(f"Input not found: {source}")
    if labels is not None:
        labels = (labels[0], labels[1].expanduser().resolve())
        if len(sources) != 1:
            raise cli.UsageError("Segmentation in a run takes one input: its parts are the "
                                 "body and the clothing of that asset.")
        if not labels[1].is_file():
            raise cli.UsageError(f"Label file not found: {labels[1]}")
    if materials:
        if len(sources) != 1:
            raise cli.UsageError("Material refinement in a run takes one input: the "
                                 "materials named are that asset's.")
        for profile in sorted(set(materials.values())):
            try:
                load_profile(profile)
            except MaterialProfileError as error:
                raise cli.UsageError(str(error)) from error
    placed = None
    if anchors is not None:
        anchors = anchors.expanduser().resolve()
        placed = readable_anchors(anchors)
    parts = sorted(set(parts)) if parts else None
    if conversions:
        if len(sources) < 2:
            raise cli.UsageError("A conversion in a run takes at least two inputs: first the "
                                 "character to fit the garment to, then the garment's asset.")
        if left_out := sorted(set(conversions) - set(parts or conversions)):
            raise cli.UsageError(f"--convert names {', '.join(left_out)}, and --part leaves it "
                                 "out. Name it with --part too: its converted copy takes its "
                                 "place.")
    if mapping_files and not conversions:
        raise cli.UsageError("--mapping is for garments that are converted: name them with "
                             "--convert.")
    mappings = cli.load_bone_mappings(mapping_files)
    mapped = [cli.mapping_entry(mapping) for mapping in mappings] or None
    # Never relaxed here, whatever the configuration says.
    config.compatibility.require_pose_profile = True
    config.export.require_validated = True
    inputs = [{"file_name": source.name, "sha256": sha256_file(source)} for source in sources]
    root = Path(config.output_root).resolve()
    given = {"kind": labels[0], "file_name": labels[1].name,
             "sha256": sha256_file(labels[1])} if labels else None
    if (body_reconstruction is None) != (body_binding_fingerprint is None):
        raise cli.UsageError("A body reconstruction binding and its verified fingerprint must be supplied together.")
    identity = run_id([entry["sha256"] for entry in inputs], name, config.extraction.mode,
                      (given["kind"], given["sha256"]) if given else None, materials,
                      placed["sha256"] if placed else None, parts, body_binding_fingerprint,
                      conversions, [mapping["sha256"] for mapping in mappings])
    if must_be is not None and identity != must_be:
        raise cli.UsageError(f"These inputs and options are run {identity}, not {must_be}.")
    path = root / "runs" / identity / REPORT_NAME
    marker = running.take(path.parent, identity, cli.now(), __version__, command, {
        "inputs": inputs, "segmentation_labels": given, "attachment_anchors": placed,
        "chosen_parts": parts, "conversions": conversions_asked(conversions),
        "bone_mappings": mapped,
        "invocation": invocation} if invocation else None)
    try:
        if marker.clear_stale_stop_request():
            # Asked of a run that has ended since. Nobody asked this one to stop.
            print(f"note: a request to stop an earlier run of {identity} was still in its "
                  "folder; it was not for this run and was removed.", file=sys.stderr)
        if marker.interrupted:
            before = marker.interrupted
            print(f"note: an earlier run of {identity} (process {before['pid']}, started "
                  f"{before['started_at']}) ended at stage {before['stage'] or '(none)'} "
                  "without finishing; its marker was replaced.", file=sys.stderr)
        return carry_out(sources, config, name, labels, materials, inputs, given, identity,
                         path, invocation, marker, anchors, placed, parts, body_reconstruction,
                         conversions, mappings)
    finally:
        marker.release()       # however the run ends: a stop, an error, Ctrl-C


def conversions_asked(conversions: dict[str, str] | None) -> list[dict[str, str]] | None:
    return [{"garment": garment, "body": body}
            for garment, body in sorted(conversions.items())] if conversions else None


def readable_anchors(path: Path) -> dict[str, Any]:
    """Name and hash of an anchor file, refused before any work when it cannot be used
    for any skeleton. Whether it is for this run's skeleton and parts shows at `plan`."""
    own: dict[str, Any] = {"skeleton_profile_id": "the skeleton of the first input"}
    if path.is_file():
        with contextlib.suppress(json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            own["skeleton_profile_id"] = (cli.read_json(path).get("target_skeleton_profile_id")
                                          or own["skeleton_profile_id"])
    return cli.load_anchors(path, own)[1]


def carry_out(sources: list[Path], config: PipelineConfig, name: str | None,
              labels: tuple[str, Path] | None, materials: dict[str, str] | None,
              inputs: list[dict], given: dict | None, identity: str, path: Path,
              invocation: dict[str, Any] | None, marker: running.Marker,
              anchors: Path | None = None, placed: dict | None = None,
              parts: list[str] | None = None,
              body_reconstruction: dict[str, Any] | None = None,
              conversions: dict[str, str] | None = None,
              mappings: Sequence[dict[str, Any]] = ()) -> tuple[dict, Path]:
    """The stages of a run whose marker is held, and its report."""
    root = Path(config.output_root).resolve()
    state: dict[str, Any] = {"name": name, "labels": labels, "run_dir": path.parent,
                             "materials": materials, "parts": parts,
                             "anchors": (anchors, placed["sha256"]) if placed else None,
                             "body_reconstruction": body_reconstruction,
                             "convert": conversions, "mappings": mappings}
    todo: list[tuple[str, Callable[[], dict] | None]] = [
        ("materials", (lambda: materials_stage(sources, config, state)) if materials else None),
        ("extract", lambda: extract_stage(sources, config, state)),
        ("segment", (lambda: segment_stage(config, state)) if labels else None),
        ("convert", (lambda: convert_stage(config, state)) if conversions else None),
        ("plan", lambda: plan_stage(config, state)),
        ("assemble", lambda: assemble_stage(config, state)),
        ("validate", lambda: validate_stage(config, state)),
        ("export", lambda: export_stage(config, state)),
    ]
    stages: list[dict[str, Any]] = [
        {"stage": stage, "status": "not_run" if action else "skipped", "findings": [],
         "outputs": [], "logs": [], "started_at": None, "seconds": None}
        # `skipped`: not asked for; nothing was left out of a check
        for stage, action in todo]
    status, next_steps, stopped_at, asked = "completed", [], None, None

    def standing(current: str) -> list[dict[str, Any]]:
        """Where every stage stands as `current` begins, for the marker."""
        return [{"stage": entry["stage"],
                 "status": "running" if entry["stage"] == current
                 else "pending" if entry["status"] == "not_run" else entry["status"],
                 "seconds": entry["seconds"]} for entry in stages]

    for entry, (stage, action) in zip(stages, todo, strict=True):
        if action is None or status != "completed":
            continue
        asked = marker.consume_stop_request()
        if asked is not None:
            # Somebody asked this run to stop. The stage is not begun; what the
            # stages before it wrote stays, as after any stop.
            status, stopped_at = "cancelled", stage
            next_steps = [
                f"The run was stopped before stage {stage} at the request of "
                f"{asked['requested_by']} ({asked['requested_at']}). Nothing was undone and "
                "nothing failed. To go on, give the same run again"
                + (f": {resume_command(path.parent)}" if invocation else
                   " with the same inputs.")]
            continue
        entry["started_at"] = cli.now()
        marker.stage(stage, entry["started_at"], standing(stage))
        began, logs = time.monotonic(), []
        try:
            with logs_written() as logs:
                done = action()
            entry.update(status=done.get("status", "passed"), findings=done["findings"],
                         outputs=described(done["outputs"], root))
        except Stopped as stop:
            entry.update(status=stop.status, findings=stop.findings,
                         outputs=described(stop.outputs, root))
            status, next_steps, stopped_at = stop.status, stop.next_steps, stage
        except (BlenderRunError, cli.UsageError, FileNotFoundError, KeyError,
                json.JSONDecodeError) as error:
            # A stage that could not do its work. What it left is not counted as output.
            entry.update(status="failed", findings=[f"{type(error).__name__}: {error}"])
            status, stopped_at = "failed", stage
        entry["seconds"] = round(time.monotonic() - began, 3)
        entry["logs"] = described([log for log in logs if log.is_file()], root)
    # A request that came while the last stage worked stopped nothing: it is
    # recorded as not honoured, and taken away so that it stops no later run.
    late = marker.consume_stop_request() if asked is None else None
    report = {
        "schema_version": SCHEMA_VERSION,
        "run_id": identity,
        "status": status,
        "stopped_at": stopped_at,
        "tool": {"name": "modularcharacter", "version": __version__},
        "finished_at": cli.now(),
        "inputs": inputs,
        "segmentation_labels": given,
        "material_refinement": [{"material": material, "profile_id": profile}
                                for material, profile in sorted(materials.items())]
        if materials else None,
        "attachment_anchors": placed,
        "chosen_parts": parts,
        "conversions": conversions_asked(conversions),
        "bone_mappings": [cli.mapping_entry(mapping) for mapping in mappings] or None,
        "policy": {"require_pose_profile": True, "require_validated": True,
                   "approvals_used": state.get("approvals_used", []),
                   "validation_approvals": state.get("validation_approvals", []),
                   "approved_pairs": state.get("approved_pairs", [])},
        "workspaces": [workspace.name for workspace in state.get("workspaces", [])],
        "plan": described([state["plan"]], root)[0]["path"] if state.get("plan") else None,
        "stages": stages,
        "next_steps": next_steps,
        "invocation": invocation,
        "stop_request": {**asked, "honoured": True} if asked is not None
        else {**late, "honoured": False} if late is not None else None,
    }
    cli.write_json(path, report)
    write_page(path.parent, report, state, root)
    return report, path


SEAM_COLUMNS = ("count", "as_given", "opened_by_cut", "not_in_part", "missing", "at_folds")


def page_checks(state: dict, pictures: dict[str, list[dict]]) -> tuple[list[dict], list[dict]]:
    """What the page shows of the plan's validation, check by check, and the approvals
    the plan rests on."""
    try:
        plan = cli.read_json(state["plan"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError):
        return [], []
    approvals = list({approval["approval_id"]: approval for entry in plan.get("parts", [])
                      for approval in entry.get("approvals") or []}.values())
    validation = plan.get("validation") or {}
    if "result" not in validation:
        return [], approvals
    standing = cli.validation_approvals(state["plan"], plan)
    folder = state["plan"].parent
    reviews = {review["check"]: review["file"] for review in validation.get("review_files", [])}
    rows = {
        "seams": [{"mesh": origin["mesh"], "origin": origin["origin"],
                   "open edges": origin["boundary_edge_count"],
                   **{column: (origin.get("open_edges") or {}).get(column)
                      for column in SEAM_COLUMNS[1:]}}
                  for origin in validation.get("seam_origins", [])
                  if origin["boundary_edge_count"]],
        "intersections": [{key: origin.get(key) for key in
                           ("a", "b", "face_pairs", "baseline_face_pairs", "origin")}
                          for origin in validation.get("intersection_origins", [])],
    }
    checks = []
    for check, result in results_of(validation).items():
        shown = pictures.get(check, [])
        entry = {"check": check, "result": result,
                 "findings": (validation.get("findings") or {}).get(check) or [],
                 "rows": rows.get(check) if result != "passed" else None,
                 "pictures": shown,
                 "review_file": str(folder / reviews[check]) if check in reviews else None,
                 "approval": standing.get(check), "command": None}
        if result == "needs_review" and check in APPROVABLE and check not in standing:
            entry["command"] = (
                f'modularcharacter approve "{folder}" --subject validation --check {check} '
                '--reviewer "<name>" --note "<what you looked at>"'
                + "".join(f' --reviewed "{state["run_dir"] / picture["path"]}"'
                          for picture in shown))
        checks.append(entry)
    kept = [{**pair["approval"], "check": "intersections"}
            for pair in validation.get("approved_pairs", [])]
    return checks, [*approvals, *(standing[check] for check in sorted(standing)), *kept]


def write_page(run_dir: Path, report: dict, state: dict, root: Path) -> Path | None:
    """Write the page a person reads to judge the run, beside its report. A run does
    not depend on it: when it cannot be written, there is none."""
    try:
        folder = run_dir / REVIEW_PICTURES
        found = sorted(folder.rglob("*.png")) if folder.is_dir() else []
        by_stage: dict[str, list[dict]] = {}
        by_check: dict[str, list[dict]] = {}
        for picture in found:
            if picture.stem.endswith(("_front", "_side", "_back")):
                continue       # one view of a sheet that is shown whole
            shown = {"title": picture.stem.replace("_", " "),
                     "path": picture.relative_to(run_dir).as_posix()}
            if picture.parent.name == VALIDATION_PICTURES:
                check = picture.stem.removesuffix("_detail")
                (by_stage.setdefault("assemble", []) if check == "assembled"
                 else by_check.setdefault(check, [])).append(shown)
            else:
                by_stage.setdefault(
                    "segment" if picture.stem.startswith("segmentation") else "extract",
                    []).append(shown)
        for workspace in state.get("conversions", {}).values():
            record = cli.read_json(workspace / convert_cli.RECORD_NAME)
            by_stage.setdefault("convert", []).extend(
                {"title": picture["shows"],
                 "path": Path(os.path.relpath(workspace / picture["file"], run_dir)).as_posix()}
                for picture in record.get("pictures") or [])
        checks, approvals = page_checks(state, by_check) if state.get("plan") else ([], [])
        page = run_dir / PAGE_NAME
        page.write_text(review_page(report, pictures=by_stage, checks=checks,
                                    approvals=approvals), encoding="utf-8")
        return page
    except (OSError, KeyError, TypeError, ValueError):
        return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter run", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("inputs", type=Path, nargs="+", metavar="input",
                        help="FBX, OBJ, GLB, glTF or .blend file; the first gives the skeleton")
    parser.add_argument("--name", help="character name used in exported file and mesh names")
    parser.add_argument("--mode", choices=["objects", "materials"],
                        help="override the extraction mode")
    labels = parser.add_mutually_exclusive_group()
    labels.add_argument("--segment-labels", type=Path, metavar="FILE",
                        help="divide the one input into a part per label with this label file "
                             "(`segment --labels FILE --separate`)")
    labels.add_argument("--segment-shell-labels", type=Path, metavar="FILE",
                        help="the same with labels given per shell (`segment --shell-labels`)")
    labels.add_argument("--segment-words", type=Path, metavar="FILE",
                        help="let local models (SAM 2, Grounding DINO) label whole shells from "
                             "words per label (`segment --sam2-text FILE --shell-vote`); the "
                             "shells they leave open stop the run for a person")
    parser.add_argument("--refine-material", action="append", default=[],
                        metavar="NAME=PROFILE",
                        help="refine this material of the one input with this profile before "
                             "extraction (`material refine --material NAME=PROFILE`, numbers "
                             "only); may be given several times")
    parser.add_argument("--body-reconstruction", type=Path, metavar="FILE",
                        help="JSON binding of a schema 1.1 body report and its report/source/candidate/topology files")
    parser.add_argument("--anchors", type=Path, metavar="FILE",
                        help="where the parts without skin weights belong: a bone and a place "
                             "on it for each (`plan --anchors FILE`, docs/ASSEMBLY.md)")
    parser.add_argument("--part", action="append", default=[], metavar="PART_ID",
                        help="use only this part of the inputs (`plan --part`); may be given "
                             "several times. A run without it lists the IDs")
    parser.add_argument("--convert", action="append", default=[], metavar="GARMENT=BODY",
                        help="fit this garment of a later input to the skeleton of the first "
                             "one, with skin weights taken from that body of the first input "
                             "(`convert --part GARMENT --body BODY`), both by part ID. The "
                             "result always needs a person's review; may be given several times")
    parser.add_argument("--mapping", type=Path, action="append", default=[], metavar="FILE",
                        help="for a garment of --convert whose skeleton has other bones: the "
                             "file that says which answers to which (`convert --mapping`). It "
                             "names its skeleton, so it finds its garments itself; may be given "
                             "several times")
    parser.add_argument("--config", type=Path, help="YAML configuration file")
    parser.add_argument("--output-root", type=Path, help="override output_root")
    parser.add_argument("--blender", type=Path, help="override blender.executable")
    parser.add_argument("--json", action="store_true",
                        help="print one JSON object that says how the run ended, for a "
                             "program, in place of the sentences (docs/RUN.md)")
    return parser


def invocation_of(args: argparse.Namespace, config: PipelineConfig) -> dict[str, Any]:
    """What the command line gave, so that the same run can be given again from its
    report (`resume`): where the files are and which options were set. The hashes
    of the inputs, the label file, the anchor file and the mapping files are in the
    report already.

    These are paths on this machine, in a report that stays on this machine.
    Nothing that is exported with the character reads them."""
    def absolute(path: Path) -> str:
        return str(path.expanduser().resolve())

    kind, labels = next(((kind, getattr(args, option)) for kind, option in LABEL_OPTIONS.items()
                         if getattr(args, option)), (None, None))
    return {
        "inputs": [absolute(source) for source in args.inputs],
        "name": args.name,
        "mode": args.mode,
        "segmentation": {"kind": kind, "path": absolute(labels)} if labels else None,
        "refine_material": list(args.refine_material),
        "anchors": absolute(args.anchors) if args.anchors else None,
        **({"body_reconstruction": {"path": absolute(args.body_reconstruction),
                                    "sha256": sha256_file(args.body_reconstruction)}}
           if getattr(args, "body_reconstruction", None) else {}),
        "parts": list(args.part),
        "convert": list(args.convert),
        "mappings": [absolute(path) for path in args.mapping],
        "config": {"path": absolute(args.config), "sha256": sha256_file(args.config)}
        if args.config else None,
        "output_root": str(Path(config.output_root).resolve()),
        # Only when it was given: a Blender found by BLENDER_BIN or PATH is found again.
        # Not resolved: a link to Blender is started as the link.
        "blender": os.path.abspath(args.blender.expanduser()) if args.blender else None,
    }


# The kind of a label file, and the option of `run` that takes it.
LABEL_OPTIONS = {"labels": "segment_labels", "shell-labels": "segment_shell_labels",
                 "words": "segment_words"}


def load_body_reconstruction_binding(path: Path) -> tuple[dict[str, Any], str]:
    """Read and verify a body report binding before the run identity is made."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise cli.UsageError(f"Body reconstruction binding not found: {path}")
    try:
        document = cli.read_json(path)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise cli.UsageError(f"Body reconstruction binding cannot be read: {path}") from error
    if (not isinstance(document, dict)
            or set(document) != {"workspace", "report", "artifacts"}
            or not isinstance(document.get("artifacts"), dict)
            or not isinstance(document.get("workspace"), str) or not document["workspace"].strip()
            or not isinstance(document.get("report"), str) or not document["report"].strip()):
        raise cli.UsageError("Body reconstruction binding needs non-empty workspace, report and artifacts.")

    def resolve(value: Any) -> Path:
        try:
            candidate = Path(value).expanduser()
            return candidate.resolve() if candidate.is_absolute() else (path.parent / candidate).resolve()
        except (TypeError, ValueError, OSError) as error:
            raise cli.UsageError("Body reconstruction binding contains an invalid path.") from error

    workspace = resolve(document["workspace"])
    report_path = resolve(document["report"])
    artifacts = {key: resolve(value) for key, value in document["artifacts"].items()}
    if (set(artifacts) != {"report", "source_mesh", "candidate_mesh", "topology"}
            or any(not isinstance(value, str) or not value.strip()
                   for value in document["artifacts"].values())):
        raise cli.UsageError("Body reconstruction binding must name report, source_mesh, candidate_mesh and topology paths (all non-empty).")
    if artifacts["report"] != report_path:
        raise cli.UsageError("Body reconstruction binding report must match artifacts.report.")
    try:
        report = cli.read_json(report_path)
        if not isinstance(report, dict):
            raise ApprovalError("The body reconstruction report must be a JSON object.")
        hashes = current_artifact_hashes(artifacts)
        list_body_region_reviews(workspace, report, artifacts)
        _, closed = body_region_open_items(workspace, report, artifacts)
        if closed:      # no approval releases it: said now, not after every stage has run
            raise ApprovalError("no approval can release it: " + "; ".join(closed))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, ApprovalError, ValueError) as error:
        raise cli.UsageError(f"Body reconstruction evidence is invalid: {error}") from error
    binding = {
        "workspace": str(workspace), "report": str(report_path),
        "asset_id": report["source"]["asset_id"],
        "artifacts": {key: str(value) for key, value in artifacts.items()},
        "hashes": hashes,
    }
    return binding, body_fingerprint(binding)


def body_fingerprint(binding: dict[str, Any]) -> str:
    """What tells one body reconstruction from another: its files, not where they lie.
    The same files in a folder that was moved are the same run."""
    data = json.dumps(binding["hashes"], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def issue(argv: list[str] | None = None, *, must_be: str | None = None,
          command: str = "run", args: argparse.Namespace | None = None) -> tuple[dict, Path]:
    """Run what a `run` command line asks for; the report and its path. `args` is
    that command line already read."""
    args = build_parser().parse_args(argv) if args is None else args
    config = load_config(args.config)
    if args.output_root:
        config.output_root = args.output_root
    if args.blender:
        config.blender.executable = args.blender
    if args.mode:
        config.extraction.mode = args.mode
    labels = next(((kind, getattr(args, option)) for kind, option in LABEL_OPTIONS.items()
                   if getattr(args, option)), None)
    body_binding, body_fingerprint = (
        load_body_reconstruction_binding(args.body_reconstruction)
        if getattr(args, "body_reconstruction", None) else (None, None))
    materials: dict[str, str] = {}
    for item in args.refine_material:
        material, separator, profile = item.rpartition("=")
        if not separator or not material or not profile:
            raise cli.UsageError(f"--refine-material takes NAME=PROFILE, not {item!r}.")
        if materials.setdefault(material, profile) != profile:
            raise cli.UsageError(f"Material {material!r} was given two profiles.")
    conversions: dict[str, str] = {}
    for item in args.convert:
        garment, separator, body = item.partition("=")
        if not separator or not garment or not body:
            raise cli.UsageError(f"--convert takes GARMENT=BODY, not {item!r}.")
        if conversions.setdefault(garment, body) != body:
            raise cli.UsageError(f"--convert names two bodies for {garment}.")
    return run(args.inputs, config, args.name, labels, materials or None, anchors=args.anchors,
               parts=args.part, invocation=invocation_of(args, config), must_be=must_be, command=command,
               body_reconstruction=body_binding, body_binding_fingerprint=body_fingerprint,
               conversions=conversions or None, mapping_files=args.mapping)


# 1.1: the status `cancelled`.
RESULT_VERSION = "1.1"


def result_of(command: str, report: dict | None = None, path: Path | None = None, *,
              reason: str | None = None, message: str | None = None,
              sighting: dict[str, Any] | None = None) -> dict[str, Any]:
    """What `run --json` and `resume --json` print: one object that tells a program
    how the command ended without its reading sentences or guessing from the exit
    code, which is 1 both for a run that stopped and for one that was not started.

    `status` is the report's (`completed`, `needs_review`, `failed`, or `cancelled`
    when it was asked to stop) when the run ended by itself, `refused` when it was not started because the same run is
    going (`reason` `running`, `running` what its marker says), and `error` when
    it could not be started as given (`reason` `bad_input`, or `blender_not_found`).
    Nothing here is decided: the fields are the report's, the marker's and the
    error's sentence."""
    return {
        "result_version": RESULT_VERSION, "command": command,
        "status": report["status"] if report else "refused" if reason == "running" else "error",
        "reason": reason, "message": message,
        "run_id": report["run_id"] if report else (sighting or {}).get("run_id"),
        "report": str(path) if path else None,
        "stopped_at": report["stopped_at"] if report else None,
        "next_steps": list(report["next_steps"]) if report else [],
        "resume_command": resume_command(path.parent) if path and report
        and resumable(report) and report["status"] != "completed" else None,
        "running": sighting,
    }


def told(action: Callable[[], tuple[dict, Path]], *, as_json: bool = False,
         command: str = "run") -> int:
    """Do a run and print what came of it, as `run` does. The exit code.

    With `as_json` the one thing on standard output is the object `result_of`
    describes; whatever a stage prints meanwhile goes to standard error."""
    if as_json:
        printed, code = sys.stdout, 2
        try:
            with contextlib.redirect_stdout(sys.stderr):
                report, path = action()
            result, code = result_of(command, report, path), (
                0 if report["status"] == "completed" else 1)
        except running.RunInProgress as error:
            result, code = result_of(command, reason="running", message=str(error),
                                     sighting=error.sighting), 1
        except BlenderNotFoundError as error:
            result = result_of(command, reason="blender_not_found", message=str(error))
        except (ConfigError, cli.UsageError, FileNotFoundError) as error:
            result = result_of(command, reason="bad_input", message=str(error))
        print(json.dumps(result, indent=2, ensure_ascii=False), file=printed)
        return code
    try:
        report, path = action()
    except running.RunInProgress as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (ConfigError, cli.UsageError, BlenderNotFoundError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"Run {report['run_id']}: {report['status']}"
          + (f", stopped at {report['stopped_at']}" if report["stopped_at"] else "") + ".")
    for entry in report["stages"]:
        print(f"  {entry['stage']}: {entry['status']}")
        for finding in entry["findings"]:
            print(f"    {finding}")
    asked = report.get("stop_request")
    if asked and not asked["honoured"]:
        print(f"  note: {asked['requested_by']} asked this run to stop "
              f"({asked['requested_at']}), too late for it to stop anywhere.")
    for step in report["next_steps"]:
        print(f"  next: {step}")
    print(f"Report: {path}")
    if (path.parent / PAGE_NAME).is_file():
        print(f"Review page: {path.parent / PAGE_NAME}")
    if report["status"] != "completed":
        print(f"To run again: {resume_command(path.parent)}")
    return 0 if report["status"] == "completed" else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return told(lambda: issue(args=args), as_json=args.json)


# --- resume: the same run again, from its report -------------------------------------------

def resume_command(run_dir: Path) -> str:
    """The command that gives a run again from the report in its folder."""
    return f'modularcharacter resume "{run_dir}"'


def resumable(report: dict[str, Any]) -> bool:
    """Whether a report says how its run was given (schema 1.5 and later)."""
    return isinstance(report.get("invocation"), dict)


def _same_file(path: str, recorded: str, what: str) -> None:
    """Refuse a file that is gone or is not the one the run was given."""
    if not Path(path).is_file():
        raise cli.UsageError(f"{what} {path} is no longer there; the run cannot be given "
                             "again from its report.")
    found = sha256_file(Path(path))
    if found != recorded:
        raise cli.UsageError(
            f"{what} {path} is not the file this run was given (then {recorded[:16]}..., now "
            f"{found[:16]}...). With a changed file it would be another run, with another ID "
            "and without this one's approvals: give `run` with it instead.")


def resume_arguments(report: dict[str, Any], run_dir: Path) -> list[str]:
    """The arguments of the `run` command a report was written by, after checking
    that they still mean the same run: every input, the label file, the anchor file
    and the configuration file are there and have the hash recorded. Raises
    `cli.UsageError` otherwise. Nothing is judged here but that."""
    if not resumable(report):
        raise cli.UsageError(
            f"This report (schema {report.get('schema_version')}) does not say how its run "
            "was given; reports before 1.5 do not. Give the `run` command again with the "
            "same inputs.")
    given = report["invocation"]
    try:
        inputs, recorded = list(given["inputs"]), list(report["inputs"])
        if len(inputs) != len(recorded) or not inputs:
            raise ValueError("the inputs and their paths do not match")
        root = Path(given["output_root"])
        if (root / "runs" / report["run_id"]).resolve() != run_dir.resolve():
            raise cli.UsageError(
                f"This report was written to {root / 'runs' / report['run_id']} and is now in "
                f"{run_dir}. A moved or copied run is not given again from its report: the "
                "workspaces and approvals it rests on are under the output root it names.")
        for path, entry in zip(inputs, recorded, strict=True):
            _same_file(path, entry["sha256"], "Input")
        arguments = [str(path) for path in inputs]
        if given.get("name") is not None:
            arguments.append(f"--name={given['name']}")
        if given.get("mode") is not None:
            arguments.append(f"--mode={given['mode']}")
        labels, described_labels = given.get("segmentation"), report.get("segmentation_labels")
        if (labels is None) != (described_labels is None):
            raise ValueError("the label file and its path do not match")
        if labels is not None:
            if labels["kind"] != described_labels["kind"] or labels["kind"] not in LABEL_OPTIONS:
                raise ValueError("the kind of the label file does not match")
            _same_file(labels["path"], described_labels["sha256"], "Label file")
            arguments.append(f"--segment-{labels['kind']}={labels['path']}")
        arguments += [f"--refine-material={item}" for item in given.get("refine_material") or []]
        anchors, described_anchors = given.get("anchors"), report.get("attachment_anchors")
        if (anchors is None) != (described_anchors is None):
            raise ValueError("the anchor file and its path do not match")
        if anchors is not None:
            _same_file(anchors, described_anchors["sha256"], "Anchor file")
            arguments.append(f"--anchors={anchors}")
        body_reconstruction = given.get("body_reconstruction")
        if body_reconstruction is not None:
            _same_file(body_reconstruction["path"], body_reconstruction["sha256"],
                       "Body reconstruction binding")
            arguments.append(f"--body-reconstruction={body_reconstruction['path']}")
        parts = given.get("parts") or []
        if sorted(set(parts)) != (report.get("chosen_parts") or []):
            raise ValueError("the chosen parts do not match")
        arguments += [f"--part={part}" for part in parts]
        conversions = given.get("convert") or []
        if sorted(set(conversions)) != [f"{entry['garment']}={entry['body']}"
                                        for entry in report.get("conversions") or []]:
            raise ValueError("the conversions do not match")
        arguments += [f"--convert={item}" for item in conversions]
        mappings = given.get("mappings") or []
        for path, entry in zip(mappings, report.get("bone_mappings") or [], strict=True):
            _same_file(path, entry["sha256"], "Mapping file")
        arguments += [f"--mapping={path}" for path in mappings]
        if given.get("config") is not None:
            _same_file(given["config"]["path"], given["config"]["sha256"], "Configuration file")
            arguments.append(f"--config={given['config']['path']}")
        arguments.append(f"--output-root={root}")
        if given.get("blender") is not None:
            arguments.append(f"--blender={given['blender']}")
    except (KeyError, TypeError, ValueError) as error:
        raise cli.UsageError(f"The report's record of how the run was given cannot be used: "
                             f"{error}") from error
    return arguments


def resume(run: Path) -> tuple[dict, Path]:
    """Give a run again from its report: the folder of the run, or its
    `run-report.json`. Returns the new report and its path. A run that was killed
    before it wrote one is given again from the marker it left (`running.json`).

    This is `run` with the arguments the report recorded, through the same code,
    and nothing else: it approves nothing, and it stops where `run` stops. Raises
    `cli.UsageError` when the report cannot be used or a file changed, and
    `running.RunInProgress` when the run is going."""
    from modularcharacter.review_cli import report_of

    folder = run.expanduser().resolve()
    folder = folder if folder.is_dir() else folder.parent
    if not (folder / REPORT_NAME).is_file() and (seen := running.look(folder)) is not None:
        if seen["alive"] is not False:
            raise running.RunInProgress(running.refusal(seen), seen)
        report, run_dir = running.given_to(folder), folder
        if report is None:
            raise cli.UsageError("The run was killed before it wrote a report, and its marker "
                                 "does not say how it was given. Give the `run` command again "
                                 "with the same inputs.")
    else:
        report, run_dir = report_of(run)
    return issue(resume_arguments(report, run_dir), must_be=report["run_id"], command="resume")


def resume_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modularcharacter resume",
        description="Give a run again from its report, or from the marker it left when it was "
                    "killed before it wrote one, with the inputs and options it "
                    "recorded. The same as the `run` command it was written by: it approves "
                    "nothing and stops where `run` stops. Refused (exit 2) when the report "
                    "does not say how the run was given, or an input, the label file or the "
                    "configuration file is gone or changed. See docs/RUN.md.")
    parser.add_argument("run", type=Path, help="the run's folder, or its run-report.json")
    parser.add_argument("--json", action="store_true",
                        help="print one JSON object that says how it ended, as `run --json`")
    args = parser.parse_args(argv)
    return told(lambda: resume(args.run), as_json=args.json, command="resume")


# --- stop: ask a run that is going to end before its next stage ----------------------------

def run_folder(run: Path) -> Path:
    """The folder of a run, from the folder, its report or its marker."""
    run = run.expanduser().resolve()
    if run.is_dir():
        return run
    if run.name in (REPORT_NAME, running.MARKER_NAME) and run.parent.is_dir():
        return run.parent
    raise cli.UsageError(f"No run folder at {run}.")


def stop(run: Path, requested_by: str | None, note: str | None = None) -> dict[str, Any]:
    """Ask the run in a folder to stop before its next stage begins.

    Writes `stop-request.json` there (`core/running.py`) and returns what was
    recorded. It ends no process and waits for nothing: the run reads the
    request between two stages, lets the stage it is at finish, and ends with
    the status `cancelled`. Raises `running.NotStoppable` when no run is going
    there, and `cli.UsageError` when nobody is named."""
    if not (requested_by or "").strip():
        raise cli.UsageError("Say who asks with --by.")
    folder = run_folder(run)
    asked, written = running.request_stop(folder, requested_by or "", cli.now(), __version__,
                                          note)
    seen = running.look(folder)
    return {"status": "requested" if written else "already_requested",
            "run_id": (seen or {}).get("run_id"), "stop_request": asked, "running": seen,
            "message": "The run ends before its next stage begins; the stage it is at "
                       f"({(seen or {}).get('stage') or 'none yet'}) is finished first. "
                       "Its report will then say `cancelled`."}


def stop_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modularcharacter stop",
        description="Ask a run that is going to stop before its next stage begins. The "
                    "stage it is at is finished first; no process is ended. The run then "
                    "writes its report with the status `cancelled`, and `resume` gives it "
                    "again. Prints one JSON object. Exit 0: the request was recorded (or "
                    "the run had been asked already). Exit 1: refused, because no run is "
                    "going there (`not_running`, `interrupted`) or that cannot be known "
                    "from here (`cannot_check`). Exit 2: bad input. See docs/RUN.md.")
    parser.add_argument("run", type=Path, help="the run's folder, or its run-report.json")
    parser.add_argument("--by", help="who asks; recorded in the run's report")
    parser.add_argument("--note", help="why, for the report")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(stop(args.run, args.by, args.note), indent=2, ensure_ascii=False))
        return 0
    except running.NotStoppable as error:
        print(json.dumps({"status": "refused", "reason": error.reason, "message": str(error)},
                         indent=2, ensure_ascii=False))
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (cli.UsageError, OSError) as error:
        print(json.dumps({"status": "error", "reason": "bad_input", "message": str(error)},
                         indent=2, ensure_ascii=False))
        print(f"error: {error}", file=sys.stderr)
        return 2
