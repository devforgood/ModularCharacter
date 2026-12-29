"""`python -m modularcharacter convert`: fit a garment to another character's skeleton.

The garment's own skin weights are replaced by weights taken from the surface of a
reference body on the target skeleton. The source workspace is read and never written;
the result is a derived asset of its own, always for a person to review
(docs/CONVERTIBLE.md, docs/CONVERSION.md).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter import __version__, cli
from modularcharacter.adapters.blender.runner import (
    BlenderNotFoundError,
    BlenderRunError,
    find_blender,
    run_blender_script,
    script_path,
)
from modularcharacter.config import ConfigError, PipelineConfig, load_config
from modularcharacter.core.compatibility.gate import (
    REASONS,
    approval_entry,
    classify_skeleton,
    missing_requirements,
)
from modularcharacter.core.conversion.fit import fit_limbs
from modularcharacter.core.conversion.mapping import (
    contradictions,
    equal_names,
    parse_mapping,
    propose,
)
from modularcharacter.core.conversion.record import (
    ALGORITHM_VERSION,
    RECORD_NAME,
    RECORD_SCHEMA_VERSION,
    REPLACED,
    ConversionError,
    against_author,
    comparison_findings,
    digest,
    failures,
    findings,
    limbs_by_bone,
    marks_of,
    place,
    trial_findings,
    worst_bend,
)
from modularcharacter.core.extraction.parts import build_part_record, make_part_id
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.inspection.record import CHARACTER_SCHEMA_VERSION
from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.rigging.fingerprint import (
    SKELETON_PROFILE_SCHEMA_VERSION,
    profile_rest_matrices,
)
from modularcharacter.core.validation.baseline import (
    BASELINE_NAME,
    carried_over,
    seam_baseline,
)

REVIEW_FILE = f"{cli.REVIEW_DIR}/conversion.blend"
NO_PICTURES = ("No pictures could be drawn here. Open review/conversion.blend in Blender, and "
               "name that file as what was looked at.")


class Side:
    """One of the two parts a conversion starts from, with what is recorded of it."""

    def __init__(self, workspace: Path, part_id: str, whose: str) -> None:
        self.whose, self.folder = whose, cli.asset_folder(workspace)
        parts, states = cli.load_workspace_parts(workspace)
        found = [part for part in parts if part["part_id"] == part_id]
        if not found:
            raise cli.UnknownPartError(
                f"No part {part_id} in the workspace of the {whose}. It has "
                + ", ".join(map(cli.part_name, parts)) + ".")
        self.part, self.state = found[0], states[part_id]
        self.file = self.folder / self.part["file"]["path"]
        self.approvals = cli.approvals_for(workspace, found).get(part_id) or {}
        self.skeleton = cli.part_skeletons(workspace, found).get(part_id)
        path = self.folder / cli.POSE_PROFILE_NAME
        pose = cli.read_json(path) if path.is_file() else {}
        self.baseline = self.beside(BASELINE_NAME)
        # Landmarks and limbs count only when they are of the pose the part names.
        self.pose = (pose if pose.get("pose_profile_id") == self.part.get("pose_profile_id")
                     else {})
        self.used: list[Mapping[str, Any]] = []

    def beside(self, name: str) -> dict[str, Any] | None:
        """A record beside the folder of the part files: in the asset's workspace, or in its
        segmentation. None when it is not there or cannot be read."""
        try:
            return cli.read_json(self.file.parent.parent / name)
        except (OSError, json.JSONDecodeError):
            return None

    def missing(self, target: Mapping[str, Any]) -> list[str]:
        """The gate's reason codes for this part, besides those of the skeleton."""
        return missing_requirements(self.part, target, require_pose_profile=True,
                                    file_state=self.state, approvals=self.approvals,
                                    used=self.used)

    def problems(self, target: Mapping[str, Any]) -> list[str]:
        """What the gate would ask of this part besides the skeleton, and does not get."""
        said = [f"The {self.whose}: {REASONS[code]}" for code in self.missing(target)]
        if self.skeleton is None:
            said.append(f"The {self.whose}: its skeleton profile is not in its workspace.")
        if not self.pose:
            said.append(f"The {self.whose}: the pose profile it names is not in its workspace.")
        return said

    def recorded(self) -> dict[str, Any]:
        rig = self.part["rig"]
        return {
            "asset_id": self.part["source_asset_id"], "part_id": self.part["part_id"],
            "file_sha256": self.part["file"]["sha256"],
            "skeleton_profile_id": rig["skeleton_profile_id"],
            "skeleton_fingerprint": rig["skeleton_fingerprint"],
            "bind_pose_fingerprint": rig["bind_pose_fingerprint"],
            "pose_profile_id": self.part["pose_profile_id"],
            "pose_status": self.part["pose_status"],
            # Reviews of a person this part rests on, as they stood when it was converted.
            "approvals": [approval_entry(approval) for approval in self.used],
        }


def refusals(garment: Side, body: Side, target: Mapping[str, Any],
             mapping: Mapping[str, str | None] | None = None, *, drafting: bool = False
             ) -> list[str]:
    """Why these two parts are not converted: what docs/CONVERTIBLE.md section 4 asks for
    and the records can answer. `mapping` is what a person's file says of the bones;
    `drafting` when such a file is being drafted."""
    said = garment.problems(target) + body.problems(target)
    if garment.part.get("category") != "clothing":
        said.append(f"The garment has the category {garment.part.get('category')}; only "
                    "clothing is converted.")
    if (garment.part.get("rig") or {}).get("conversion"):
        said.append("The garment is a converted part itself; convert the part it was made from.")
    if body.part.get("category") != "body":
        said.append(f"The reference body has the category {body.part.get('category')}, not body.")

    def rests(side: Side) -> dict | None:
        return profile_rest_matrices(side.skeleton) if side.skeleton else None

    kind, codes = classify_skeleton(body.part, target, rests(body))
    if kind != "exact":
        said += [f"The reference body: {REASONS[code]}" for code in codes]
    kind, codes = classify_skeleton(garment.part, target, rests(garment))
    other_bones = "skeleton_structure_mismatch" in codes
    if kind == "exact":
        said.append("The garment is on the target skeleton already; `plan` takes it as it is.")
    elif other_bones and mapping is None and not drafting:
        said.append("The garment's skeleton has other bones or another hierarchy than the "
                    "target's. A person has to say which bone answers to which: `convert "
                    "--propose-mapping FILE` drafts a file to go through, and `convert "
                    "--mapping FILE` takes it.")
    elif not other_bones and (mapping is not None or drafting):
        said.append("Both skeletons have the same bones, so each answers to the one of its "
                    "name and no mapping file is taken.")
    elif not other_bones and codes != ["bind_pose_mismatch"]:
        said += [f"The garment: {REASONS[code]}" for code in codes]
    if not said and not drafting:
        said += contradictions(equal_names(garment.skeleton) if mapping is None else mapping,
                               garment.skeleton, garment.pose, target, body.pose)
        if said:
            said.append("Where the pairs are right, the pose profile of one of the two took "
                        "other bones for arms or legs, such as those of a skirt or a sleeve. "
                        "Such a character cannot be used here: where it stands is measured "
                        "from the same bones.")
    return said


def load_mapping(path: Path, garment: Side, target: Mapping[str, Any]
                 ) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """The bones of a person's mapping file, and what the record says of the file."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise cli.UsageError(f"Mapping file not found: {path}")
    if garment.skeleton is None:
        raise cli.UsageError("The garment's skeleton profile is not in its workspace.")
    try:
        document = cli.read_json(path)
        bones = parse_mapping(document, garment.skeleton, target)
    except (ConversionError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise cli.UsageError(f"Mapping file {path.name} cannot be used: {error}.") from error
    return bones, {"by": "file", "file": path.name, "sha256": sha256_file(path),
                   "reviewed_by": document["reviewed_by"].strip()}


def skeleton_wanted(profile: Mapping[str, Any]) -> dict[str, Any]:
    return {"target_structural": profile["skeleton_fingerprint"],
            "target_bind_pose": profile["bind_pose_fingerprint"],
            "target_rest_matrices": profile_rest_matrices(profile)}


def run_script(job: dict[str, Any], staging: Path, garment: Side, body: Side,
               config: PipelineConfig) -> dict[str, Any]:
    blender = find_blender(config.blender.executable)
    job_path, result_path = staging / "job.json", staging / "result.json"
    write_json(job_path, job)
    run_blender_script(
        blender, script_path("blender_convert.py"),
        ["--job", str(job_path), "--result", str(result_path)],
        timeout_seconds=config.blender.timeout_seconds,
        **cli.blender_log(staging, "convert", config, blender,
                          (garment.folder, "<garment>"), (body.folder, "<target>")))
    result = cli.read_json(result_path)
    for side in (garment, body):
        if sha256_file(side.file) != side.part["file"]["sha256"]:
            raise BlenderRunError(f"The part file of the {side.whose} changed while it was "
                                  f"converted: {side.file}")
    return result


def draw_pictures(staging: Path, garment: Side, body: Side, trial: Mapping[str, Any],
                  part_id: str, limits: Mapping[str, Any], config: PipelineConfig,
                  mapping: Mapping[str, str | None] | None = None
                  ) -> list[dict[str, str]]:
    """Draw the converted garment beside the one it was made from, for the person who
    reviews it. Returns the sheets' names and what each shows, or nothing when this Blender
    cannot draw here: the pictures judge nothing and the conversion does not depend on them."""
    folder = staging / "pictures"
    job_path, result_path = staging / "pictures-job.json", staging / "pictures-result.json"
    write_json(job_path, {
        "review": str(staging / "review.blend"), "source": str(garment.file),
        "output_dir": str(folder), "part_id": part_id, "body_part_id": body.part["part_id"],
        "bend": worst_bend(trial), "bend_degrees": limits["bend_degrees"],
        "mapping": mapping, "limit": limits["max_pose_edge_stretch"], "width": 384, "height": 480})
    try:
        blender = find_blender(config.blender.executable)
        run_blender_script(
            blender, script_path("blender_convert_pictures.py"),
            ["--job", str(job_path), "--result", str(result_path)], timeout_seconds=600,
            **cli.blender_log(staging, "convert_pictures", config, blender,
                              (garment.folder, "<garment>"), (body.folder, "<target>")))
        sheets = cli.read_json(result_path)["pictures"]
        if not sheets or any(sheet["blank"] or not (folder / sheet["file"]).is_file()
                             for sheet in sheets):
            return []           # empty pictures: no display driver
        return [{"file": f"{cli.REVIEW_DIR}/{sheet['file']}", "shows": sheet["shows"],
                 "sha256": sha256_file(folder / sheet["file"])} for sheet in sheets]
    except (BlenderRunError, OSError, KeyError, json.JSONDecodeError):
        return []


def converted_part(raw: dict[str, Any], garment: Side, body: Side, target: Mapping[str, Any],
                   record: Mapping[str, Any], asset_id: str, file_sha256: str
                   ) -> dict[str, Any]:
    """The part record of the converted garment. It rests on the target's bones, so its
    pose is the target's; what it is called stays the garment's."""
    source = garment.part
    raw["file"] = {"path": f"{cli.PARTS_DIR}/{raw['file']['name']}", "format": "blend"}
    part = build_part_record(
        raw, asset_id=asset_id,
        source={"sha256": source["file"]["sha256"], "file_name": Path(source["file"]["path"]).name,
                "format": source["file"]["format"]},
        unit_scale=source["transform"]["unit_scale"],
        material_textures={material["name"]: material.get("textures") or []
                           for material in source["attributes"].get("materials") or []},
        skeleton_profiles={raw["rig"]["armature"]: target},
        pose={"pose_profile_id": body.part["pose_profile_id"],
              "status": body.part["pose_status"], "label": body.part["transform"]["pose"]},
        file_sha256=file_sha256)
    part.update(category=source["category"], subcategory=source.get("subcategory"),
                category_source=source.get("category_source"))
    # How the garment was told apart from the rest of its asset was reviewed there.
    part["segmentation"] = {"method": "conversion", "model": None, "confidence": None,
                            "review_required": False, "mask_domain": "object"}
    part["rig"]["conversion"] = {
        "conversion_id": record["conversion_id"], "record": RECORD_NAME,
        "algorithm_version": record["algorithm_version"], "method": record["method"],
        "source": {key: record["source"][key] for key in ("asset_id", "part_id", "file_sha256")},
        "body": {key: record["target"]["body"][key]
                 for key in ("asset_id", "part_id", "file_sha256")}}
    part["warnings"].append("The skin weights are not the author's; they were taken from the "
                            f"body {body.part['part_id']}.")
    if record["fit"]:
        part["warnings"].append("The shape is not the author's; it was fitted to the target's "
                                "joints.")
    return part


def stands(workspace: Path, wanted: Mapping[str, Any]) -> dict[str, Any] | None:
    """The record of an earlier conversion from exactly these inputs whose files are as it
    left them; None otherwise. Converting again would end the approval of it. A record of
    an earlier version of this tool stands: the same inputs made it. So does one whose
    mapping file had another name; what was in it is part of the ID."""
    try:
        record = cli.read_json(workspace / RECORD_NAME)
        part = cli.read_json(workspace / cli.PARTS_DIR / f"{record['output']['part_id']}.json")
        file = workspace / part["file"]["path"]
        same = (record["status"] == "needs_review"
                and all(record.get(key) == value for key, value in wanted.items()
                        if key not in ("schema_version", "tool_version", "mapping"))
                and sha256_file(file) == record["output"]["file_sha256"]
                == part["file"]["sha256"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        return None
    return record if same else None


def write_workspace(workspace: Path, staging: Path, record: dict[str, Any],
                    part: dict[str, Any] | None, target: Mapping[str, Any], garment: Side,
                    config: PipelineConfig, blender_version: str | None,
                    fitted_edges: list[list[float]] | None = None) -> None:
    """The derived asset. What an earlier conversion left is replaced; approvals stay on
    record and no longer apply, because the files they name are others."""
    manifest_path = workspace / cli.MANIFEST_NAME
    earlier = cli.read_json(manifest_path) if manifest_path.is_file() else {}
    for name in (earlier.get("stages") or {}).get("conversion", {}).get("files", []):
        old = (workspace / name).resolve()
        if workspace in old.parents:
            old.unlink(missing_ok=True)
    workspace.mkdir(parents=True, exist_ok=True)
    files = [RECORD_NAME]

    def bring(name: str, path: Path) -> None:
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        path.replace(workspace / name)
        files.append(name)

    for name in ("convert.log", "convert_pictures.log"):
        if (staging / cli.LOGS_DIR / name).is_file():
            bring(f"{cli.LOGS_DIR}/{name}", staging / cli.LOGS_DIR / name)
    if part is not None:
        bring(part["file"]["path"], staging / Path(part["file"]["path"]).name)
        bring(REVIEW_FILE, staging / "review.blend")
        # So that `approve --reviewed` knows which part file it was drawn of.
        pictures = f"{cli.REVIEW_DIR}/{cli.PICTURES_OF_NAME}"
        shown = [REVIEW_FILE, *(picture["file"] for picture in record["pictures"])]
        for name in shown[1:]:
            bring(name, staging / "pictures" / Path(name).name)
        write_json(workspace / pictures, {Path(name).stem: part["file"]["sha256"]
                                          for name in shown})
        write_json(workspace / cli.PARTS_DIR / f"{part['part_id']}.json", part)
        skeleton = f"{cli.SKELETONS_DIR}/{target['skeleton_profile_id']}.json"
        write_json(workspace / skeleton, target)
        files += [pictures, f"{cli.PARTS_DIR}/{part['part_id']}.json", skeleton]
        # Without it `validate` compares the open edges by count, and a person looks.
        # Nor is it written for a fitted garment whose edges were not found again.
        if (not record["fit"] or fitted_edges is not None) and (edges := carried_over(
                garment.baseline, record["source"], asset_id=workspace.name,
                part_id=part["part_id"], sha256=part["file"]["sha256"],
                scale=record["scale"]["factor"], offset=record["offset"],
                conversion_id=record["conversion_id"], tool_version=__version__,
                fitted=fitted_edges)):
            write_json(workspace / BASELINE_NAME, edges)
            files.append(BASELINE_NAME)
    write_json(workspace / RECORD_NAME, record)
    source = {"file_name": Path(garment.part["file"]["path"]).name,
              "format": garment.part["file"]["format"],
              "sha256": garment.part["file"]["sha256"]}
    write_json(workspace / cli.CHARACTER_NAME, {
        "schema_version": CHARACTER_SCHEMA_VERSION, "asset_id": workspace.name,
        "source": source,
        "inspection": {"object_count": 2, "mesh_count": 1, "armature_count": 1,
                       "unit_scale": garment.part["transform"]["unit_scale"], "warnings": []},
        "parts": [{"part_id": part["part_id"], "category": part["category"],
                   "subcategory": part["subcategory"],
                   "record": f"{cli.PARTS_DIR}/{part['part_id']}.json",
                   "file": part["file"]["path"]}] if part else [],
        "skeleton_profiles": [{
            **{key: target[key] for key in ("skeleton_profile_id", "profile_kind",
                                            "fingerprint_version", "skeleton_fingerprint",
                                            "bind_pose_fingerprint", "source_armature_name")},
            "record": f"{cli.SKELETONS_DIR}/{target['skeleton_profile_id']}.json"}]
        if part else []})
    files.append(cli.CHARACTER_NAME)
    done = cli.now()
    write_json(manifest_path, {
        "schema_version": cli.MANIFEST_SCHEMA_VERSION, "asset_id": workspace.name,
        "source": source,
        "derived_from": {"asset_id": garment.part["source_asset_id"],
                         "sha256": garment.part["file"]["sha256"],
                         "conversion_id": record["conversion_id"]},
        "tool": {"name": "modularcharacter", "version": __version__},
        "updated_at": done,
        "config": {"conversion": config.conversion.model_dump(mode="json")},
        "stages": {"conversion": {
            "status": "completed" if part else "failed", "completed_at": done,
            "result": record["status"], "conversion_id": record["conversion_id"],
            "blender_version": blender_version, "record": RECORD_NAME, "files": sorted(files),
            **({} if part else {"error": " ".join(record["reasons"])})}},
        "files": {path.relative_to(workspace).as_posix(): sha256_file(path)
                  for path in sorted(workspace.rglob("*"))
                  if path.is_file() and path.name != cli.MANIFEST_NAME}})


def convert(garment_workspace: Path, part_id: str, target_workspace: Path, body_id: str,
            config: PipelineConfig, *, scale: float | None = None, check: bool = False,
            again: bool = False, mapping: Path | None = None) -> tuple[dict[str, Any], Path | None]:
    """Convert one garment for one target skeleton and reference body.

    Returns the conversion record and the derived workspace, or with `check` a report of
    what a conversion would rest on and None. When these inputs were converted before and
    nothing changed since, that record is returned and nothing is written, unless `again`.
    `mapping` is the file that says which bones answer to each other, where the skeletons
    have other bones."""
    garment = Side(garment_workspace, part_id, "garment")
    body = Side(target_workspace, body_id, "reference body")
    target = cli.load_target_profile(cli.asset_folder(target_workspace))
    bones, mapped = load_mapping(mapping, garment, target) if mapping else (None, {
        # Equal structural fingerprints: every deform bone has one of its name.
        "by": "equal_names", "file": None, "sha256": None})
    pairs = {bone: said["target"] for bone, said in bones.items()} if bones else None
    said = refusals(garment, body, target, pairs)
    if said:
        raise cli.UsageError("This garment is not converted. " + " ".join(said))
    settings = config.conversion.recorded()
    try:
        marks = marks_of(garment.pose), marks_of(body.pose)
        placed = place(garment.skeleton, target, *marks, scale)
        fit = (fit_limbs(garment.skeleton, garment.pose, *marks, placed)
               if config.conversion.fit_limbs else None)
    except ConversionError as error:
        raise cli.UsageError(f"This garment is not converted. {error}") from error

    identity = digest(garment.part["file"]["sha256"], body.part["file"]["sha256"],
                      target["skeleton_profile_id"], settings, scale, mapped["sha256"])
    asset_id = f"asset-{identity}"
    workspace = (config.output_root / asset_id).expanduser().resolve()
    extraction = garment.part.get("extraction") or {}
    new_id = make_part_id(asset_id, "conversion", str(extraction.get("object_name")),
                          extraction.get("material_name"))
    limits = {**{key: getattr(config.validation, key) for key in (
        "bend_degrees", "max_pose_edge_stretch", "weight_sum_tolerance", "follow_tolerance")},
        "tear": config.deformation.model_dump()}
    record: dict[str, Any] = {
        "schema_version": RECORD_SCHEMA_VERSION,
        "conversion_id": f"conversion-{identity}",
        "algorithm_version": ALGORITHM_VERSION,
        "tool_version": __version__,
        "source": garment.recorded(),
        "target": {**{key: target[key] for key in (
            "skeleton_profile_id", "skeleton_fingerprint", "bind_pose_fingerprint")},
            "body": body.recorded()},
        "author_skinning": "replaced",
        "method": settings["method"], "settings": settings,
        "scale": placed["scale"],
        "offset": placed["offset"],
        "fit": fit,
        "mapping": mapped,
        "limits": limits,
    }
    if not check and not again and (standing := stands(workspace, record)):
        return standing, workspace

    staging = workspace.parent / f".converting-{asset_id}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    job = {
        "garment": str(garment.file), "body": str(body.file),
        "source_skeleton": skeleton_wanted(garment.skeleton),
        "target_skeleton": skeleton_wanted(target),
        "scale": placed["scale"]["factor"], "offset": placed["offset"],
        "target_height": placed["scale"]["target_height"], "settings": settings,
        "limits": limits, "weld_tolerance": config.inspection.weld_tolerance,
        "tiny_island_polygons": config.extraction.tiny_island_polygons,
        "cut_edges": garment.part["geometry"].get("cut_boundary_edge_count") or 0,
        "source_limbs": limbs_by_bone(garment.skeleton, garment.pose),
        "target_limbs": limbs_by_bone(target, body.pose),
        "mapping": pairs, "fit": fit,
        "open_edges": (seam_baseline(garment.baseline, garment.part["part_id"],
                                     garment.part["file"]["sha256"]) or {}).get("edges") or [],
        "part_id": new_id, "body_part_id": body_id,
        "extraction": {"method": "conversion", "object_name": extraction.get("object_name")
                       or part_id, "material_name": extraction.get("material_name")},
        "output": None if check else str(staging / f"{new_id}.blend"),
        "review": None if check else str(staging / "review.blend"),
    }
    try:
        part, version, failed = None, None, []
        try:
            result = run_script(job, staging, garment, body, config)
            if result["refused"]:
                raise cli.UsageError(f"This garment is not converted. {result['refused']}")
            version = result["blender"]["version"]
        except (BlenderRunError, OSError, ValueError, KeyError) as error:
            if check:
                raise
            result, failed = {}, [f"The conversion did not finish: {error}"]
        record.update(
            blender_version=version,
            preconditions={"joint_distances": placed["joint_distances"]},
            measurements=result.get("measurements"), trial=result.get("trial"), output=None,
            comparison=None, pictures=[])
        found = (findings(record["measurements"], record["scale"], settings, fit)
                 if record["measurements"] else [])
        if check:
            return {**record, "status": "checked", "reasons": [item["text"] for item in found],
                    "findings": found}, None
        if output := result.get("output"):
            record["measurements"].update(
                preservation=output["preservation"], written_weights=output["weights"])
            failed += failures(output, result["trial"], new_id,
                               weight_sum_tolerance=limits["weight_sum_tolerance"],
                               follow_tolerance=limits["follow_tolerance"])
            if result["trial"]:
                record["comparison"] = against_author(result["trial"], new_id, pairs)
                found += comparison_findings(record["comparison"])
                found += trial_findings(result["trial"], new_id)
            if not failed:
                record["pictures"] = draw_pictures(staging, garment, body, result["trial"],
                                                   new_id, limits, config, pairs)
                if not record["pictures"]:
                    found.append({"code": "no_pictures", "text": NO_PICTURES})
        record.update(findings=found, converted_at=cli.now(),
                      status="failed" if failed else "needs_review",
                      reasons=failed or [REPLACED, *(item["text"] for item in found)])
        profile = {**target, "schema_version": SKELETON_PROFILE_SCHEMA_VERSION,
                   "profile_kind": "converted", "source_asset_id": asset_id,
                   "converted_from": garment.part["rig"]["skeleton_profile_id"],
                   "conversion_id": record["conversion_id"]}
        if not failed:
            file_hash = sha256_file(staging / f"{new_id}.blend")
            part = converted_part(result["output"]["part"], garment, body, profile, record,
                                  asset_id, file_hash)
            record["output"] = {"part_id": new_id, "file_sha256": file_hash,
                                "review_file": REVIEW_FILE}
        write_workspace(workspace, staging, record, part, profile, garment, config, version,
                        result.get("fitted_edges"))
        return record, workspace
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def draft_mapping(garment_workspace: Path, part_id: str, target_workspace: Path, body_id: str,
                  path: Path, scale: float | None = None) -> dict[str, Any]:
    """Write a mapping file with a guess for every bone, for a person to correct. No
    Blender. A file that is there is never written over: somebody may have been through it."""
    path = path.expanduser().resolve()
    if path.exists():
        raise cli.UsageError(f"{path} is there already and is not written over.")
    garment = Side(garment_workspace, part_id, "garment")
    body = Side(target_workspace, body_id, "reference body")
    target = cli.load_target_profile(cli.asset_folder(target_workspace))
    if said := refusals(garment, body, target, drafting=True):
        raise cli.UsageError("No mapping is drafted. " + " ".join(said))
    try:
        placed = place(garment.skeleton, target, marks_of(garment.pose), marks_of(body.pose),
                       scale)
    except ConversionError as error:
        raise cli.UsageError(f"No mapping is drafted. {error}") from error
    document = propose(garment.skeleton, garment.pose, target, body.pose, placed)
    write_json(path, document)
    return document


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter convert",
        description="Fit a garment to another character's skeleton: scale a copy of it and "
                    "take its skin weights from that character's body. The result always "
                    "needs a person's review.")
    parser.add_argument("workspace", type=Path, help="workspace with the garment's part")
    parser.add_argument("--part", required=True, help="part ID of the garment")
    parser.add_argument("--target", type=Path, required=True,
                        help="workspace of the character to fit it to")
    parser.add_argument("--body", required=True,
                        help="part ID of the target's body, whose weights are taken")
    parser.add_argument("--scale", type=float,
                        help="scale the garment by this factor, not by the skeletons' heights")
    parser.add_argument("--fit-limbs", action="store_true",
                        help="also turn and lengthen the garment between the joints to those "
                             "of the target; the same as conversion.fit_limbs in the "
                             "configuration")
    parser.add_argument("--mapping", type=Path, metavar="FILE",
                        help="JSON file in which a person says which bone of the target "
                             "answers to which of the garment's; needed where the skeletons "
                             "have other bones")
    parser.add_argument("--propose-mapping", type=Path, metavar="FILE",
                        help="convert nothing and write a draft of such a file, to be "
                             "corrected by a person")
    parser.add_argument("--check", action="store_true",
                        help="measure what a conversion would rest on and convert nothing")
    parser.add_argument("--output", type=Path,
                        help="with --check: a JSON file to write the measurements to")
    parser.add_argument("--again", action="store_true",
                        help="convert again although the same conversion is there and "
                             "unchanged; that ends its approval")
    parser.add_argument("--config", type=Path, help="YAML configuration file")
    parser.add_argument("--output-root", type=Path, help="override output_root")
    parser.add_argument("--blender", type=Path, help="override blender.executable")
    return parser


def main(argv: Sequence[str]) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.output and not args.check:
            raise cli.UsageError("--output goes with --check.")
        if args.check and args.again:
            raise cli.UsageError("--check converts nothing, so there is nothing to do again.")
        if args.propose_mapping:
            if args.mapping or args.check or args.again or args.fit_limbs:
                raise cli.UsageError("--propose-mapping only writes a draft; it does not go "
                                     "with --mapping, --check, --again or --fit-limbs.")
            bones = draft_mapping(args.workspace, args.part, args.target, args.body,
                                  args.propose_mapping, args.scale)["bones"]
            print(f"Draft of a mapping: {args.propose_mapping}")
            print(f"  {sum(bone['target'] is not None for bone in bones)} of {len(bones)} bones "
                  f"have a guess, {sum(bone['role'] is not None for bone in bones)} of them by "
                  "where the arms and legs were found.")
            print("  Every guess can be wrong; fingers often are. Go through all of them, give "
                  "a bone without counterpart \"policy\": \"drop\", and put your name into "
                  "reviewed_by. Until then `convert --mapping` refuses the file.")
            return 0
        config = load_config(args.config)
        if args.output_root:
            config.output_root = args.output_root
        if args.fit_limbs:
            config.conversion.fit_limbs = True
        if args.blender:
            config.blender.executable = args.blender
        record, workspace = convert(args.workspace, args.part, args.target, args.body, config,
                                    scale=args.scale, check=args.check, again=args.again,
                                    mapping=args.mapping)
        scale = record["scale"]
        print(f"Garment {args.part} on body {args.body}: scale {scale['factor']:.4g} "
              + ("(given)." if scale["from"] == "given" else
                 f"(skeleton heights {scale['source_height']:.4g} and "
                 f"{scale['target_height']:.4g})."))
        if measured := record.get("measurements"):
            distance = measured["transfer_distance"]
            print(f"  distance to the body, in shares of the height: half within "
                  f"{distance['median']:.3g}, 99 % within {distance['p99']:.3g}, farthest "
                  f"{distance['largest']:.3g}")
        if workspace is None:
            for reason in record["reasons"]:
                print(f"  {reason}")
            if args.output:
                write_json(args.output.expanduser().resolve(), record)
                print(f"Measurements: {args.output}")
            print("Checked only; nothing was converted.")
            return 0
        print(f"Conversion {record['conversion_id']}: {record['status']}.")
        for reason in record["reasons"]:
            print(f"  {reason}")
        if record["status"] == "needs_review":
            print(f"  part: {record['output']['part_id']}")
            for picture in record.get("pictures") or []:
                print(f"  to look at: {workspace / picture['file']}")
                print(f"    {picture['shows']}")
            print(f"  to open in Blender: {workspace / record['output']['review_file']}")
            print("  When it is good: approve <workspace> --subject conversion --reviewer NAME "
                  "--reviewed <what was looked at>")
        print(f"Workspace: {workspace}")
        return 0 if record["status"] == "needs_review" else 1
    except (ConfigError, cli.UsageError, BlenderNotFoundError, FileNotFoundError,
            json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except BlenderRunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
