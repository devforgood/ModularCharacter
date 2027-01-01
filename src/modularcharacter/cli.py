"""Command line entry point: `python -m modularcharacter <command>`.

Each run works in a job workspace, <output_root>/<asset_id>/, where asset_id is
derived from the source file's SHA-256:

    manifest.json     what was run, with which settings, and a hash of every output
    inspection.json   inspection report
    character.json    character record, listing the extracted parts
    parts/            one part file and one part record per part

The source file is read in place and never modified.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter.adapters.process_log import LOGS_DIR
from modularcharacter.adapters.blender.runner import (
    SCRIPTS_DIR,
    BlenderNotFoundError,
    BlenderRunError,
    find_blender,
    run_blender_script,
    script_path,
)
from modularcharacter.config import ConfigError, PipelineConfig, load_config
from modularcharacter.core.assembly.anchors import (
    BONE_ANCHOR, AnchorError, parse_anchors, scene_transform,
)
from modularcharacter.core.assembly.order import assembly_order, category_findings
from modularcharacter.core.assembly.slots import GARMENT_SLOTS, judge_slots
from modularcharacter.core.approval.records import (
    KINDS, SUBJECTS, UNRECORDED_KIND, ApprovalError, check_pose, check_segmentation, make_approval,
    standing_approvals, with_approval, without_approval,
)
from modularcharacter.core.conversion.mapping import (
    MappingError, mapped_skeletons, parse_mapping,
)
from modularcharacter.core.conversion.record import (
    RECORD_NAME as CONVERSION_NAME, ConversionError, check_conversion, crossing_at_rest,
    transferred_sentence,
)
from modularcharacter.core.approval.body_reconstruction_store import (
    body_region_open_items, current_artifact_hashes, standing_body_region_approvals,
)
from modularcharacter.core.approval.validation import (
    CHECKS as APPROVABLE_CHECKS, VALIDATION_APPROVALS_NAME, check_validation,
    make_validation_approval, open_reviews, standing_validation_approvals,
    with_validation_approval, without_validation_approval,
)
from modularcharacter.core.compatibility.gate import (
    REASONS, approval_entry, approval_kind_warnings, build_plan, difference_text,
)
from modularcharacter.core.customization.bones import bone_bindings, judge_measurements
from modularcharacter.core.customization.catalog import load_catalog
from modularcharacter.core.customization.character import (
    combine_profiles,
    missing_morph_targets,
)
from modularcharacter.core.customization.preset import (
    PRESET_SCHEMA_VERSION,
    RESULT_SCHEMA_VERSION,
    judge_preview,
    operations,
    preset_id,
    resolve_values,
)
from modularcharacter.core.customization.profile import build_deformation_profile
from modularcharacter.core.export.fbx import fbx_options
from modularcharacter.core.export.naming import EXPORT_SCHEMA_VERSION, export_plan
from modularcharacter.core.extraction.parts import build_part_record
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.jsonfile import (
    ChangedSinceRead, read_json_guarded, replace_json, write_json,
)
from modularcharacter.core.review.requests import request_id as review_request_id
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.inspection.record import (
    asset_id_from_sha256,
    character_record_from_report,
)
from modularcharacter.core.pose.profile import (
    TARGET_POSE,
    build_conversion_profile,
    build_pose_profile,
    conversion_profile_id,
    derived_asset_id,
    part_pose,
    rig_class_from_report,
)
from modularcharacter.core.rigging.fingerprint import (
    FINGERPRINT_VERSION,
    profile_rest_matrices,
    profiles_from_report,
    skeleton_problems,
)
from modularcharacter.core.rigging.status import asset_rig_class, part_rig_class
from modularcharacter.core.rigging.stray import limbs_of
from modularcharacter.adapters.blender.baseline import measure_parts
from modularcharacter.core.validation.assembly import (
    engine_notes,
    evaluate_assembly,
    evaluate_engine_import,
)
from modularcharacter.core.validation.weight_storage import judge_storage, storage_note
from modularcharacter.core.validation.baseline import (
    APPROVED_PAIR, BASELINE_NAME, baseline_pair, make_baseline, seam_baseline,
)
from modularcharacter.core.validation.pairs import (
    CHECK as PAIR_CHECK, PAIRS_DIR, candidates, pair_id, pairs_to_keep, rested_on,
    standing_pair, with_pair, without_approval_of,
)

MANIFEST_SCHEMA_VERSION = "1.4"
REPORT_SCHEMA_VERSION = "1.4"
MANIFEST_NAME = "manifest.json"
INSPECTION_NAME = "inspection.json"
CHARACTER_NAME = "character.json"
PARTS_DIR = "parts"
SKELETONS_DIR = "skeletons"
STAGING_DIR = ".extraction-staging"
ASSEMBLIES_DIR = "assemblies"
PLAN_NAME = "assembly-plan.json"
POSE_PROFILE_NAME = "pose-profile.json"
SEGMENTATION_REPORT_NAME = "segmentation-report.json"
DERIVED_DIR = "derived"
EXPORT_DIR = "export"
EXPORT_MANIFEST_NAME = "export.json"
DEFORMATION_PROFILE_NAME = "deformation-profile.json"
CUSTOMIZED_DIR = "customized"
REVIEW_DIR = "review"
SEAM_BASELINE_NAME = "seam-baseline.json"


# The format of what the single steps print with `--json` (`step_result`).
STEP_VERSION = "1.0"

APPROVALS_NAME = "approvals.json"
# Written beside the pictures `run` draws for a review: the SHA-256 of the file each
# picture was drawn of, by the picture's name without `.png`.
PICTURES_OF_NAME = "pictures.json"
POSE_PROFILE_NAME = "pose-profile.json"


class UsageError(Exception):
    """The request cannot be carried out as given."""


class StaleRequestError(UsageError):
    """What is there to review is no longer what the decision was given for."""


def still_asked(request_id: str | None, subject: str, scope_id: str, check: str | None,
                files: dict[str, str], accepted: list[str]) -> None:
    """Refuse an approval given for a review request that is not the one there is now."""
    if request_id and review_request_id(subject, scope_id, check, files, accepted) != request_id:
        raise StaleRequestError(
            f"Request {request_id} is not what there is to review now: the files or the "
            "findings changed since. Nothing was recorded; list the requests again.")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def blender_log(folder: Path, stage: str, config: PipelineConfig, blender: Path,
                *more: tuple[Path, str]) -> dict[str, Any]:
    """Where everything Blender prints in a stage is kept, as arguments for the runner.

    The file is `logs/<stage>.log` in `folder`. Unless absolute paths were asked for,
    the folders of this machine that Blender names are replaced by a label.
    """
    redact: list[tuple[Path, str]] = []
    if not config.inspection.include_absolute_paths:
        redact = [*more, (folder.resolve(), "<workspace>"),
                  (config.output_root.resolve(), "<output>"),
                  (SCRIPTS_DIR.parent, "<repository>"), (blender.resolve().parent, "<blender>"),
                  (Path.home(), "<home>")]
    return {"log_path": folder / LOGS_DIR / f"{stage}.log", "redact": redact}


def note_log(record: dict[str, Any], folder: Path, stage: str) -> None:
    """Write into a plan which log a stage left, with its hash; nothing if it left none."""
    path = folder / LOGS_DIR / f"{stage}.log"
    logs = record.setdefault("logs", {})
    if path.is_file():
        logs[stage] = {"path": f"{LOGS_DIR}/{stage}.log", "sha256": sha256_file(path)}
    else:
        logs.pop(stage, None)


class Job:
    """One source asset and its workspace."""

    def __init__(
        self,
        source: Path,
        config: PipelineConfig,
        *,
        asset_id: str | None = None,
        derived_from: dict[str, Any] | None = None,
        pose_profile: dict[str, Any] | None = None,
    ) -> None:
        """`asset_id`, `derived_from` and `pose_profile` are given for the output of a
        pose conversion, which keeps the ID and the profile the conversion gave it."""
        source = source.expanduser().resolve()
        if not source.is_file():
            raise UsageError(f"Input file not found: {source}")
        extension = source.suffix.lower()
        if extension != ".blend" and extension not in IMPORT_EXTENSIONS:
            raise UsageError(f"Unsupported input format: {source.suffix}")
        self.source = source
        self.config = config
        self.is_blend = extension == ".blend"
        self.sha256 = sha256_file(source)
        self.asset_id = asset_id or asset_id_from_sha256(self.sha256)
        self.derived_from = derived_from
        # The file a pose conversion made this one from, while that is known.
        self.converted_from: Path | None = None
        self.pose_profile = pose_profile
        self.workspace = (config.output_root / self.asset_id).resolve()
        self.blender = find_blender(config.blender.executable)

    def run_script(self, name: str, script_args: list[str]) -> None:
        if not self.is_blend:
            script_args = ["--input", str(self.source), *script_args]
        run_blender_script(
            self.blender, script_path(name), script_args,
            startup_file=self.source if self.is_blend else None,
            timeout_seconds=self.config.blender.timeout_seconds,
            **blender_log(self.workspace, Path(name).stem.removeprefix("blender_"),
                          self.config, self.blender, (self.source.parent, "<source>")),
        )
        if sha256_file(self.source) != self.sha256:
            raise BlenderRunError(
                f"The source file changed while {name} was running: {self.source}"
            )

    # -- manifest ---------------------------------------------------------

    def load_manifest(self) -> dict[str, Any]:
        path = self.workspace / MANIFEST_NAME
        if path.is_file():
            manifest = read_json(path)
            manifest["schema_version"] = MANIFEST_SCHEMA_VERSION
            return manifest
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            **({"derived_from": self.derived_from} if self.derived_from else {}),
            "asset_id": self.asset_id,
            "source": {
                "file_name": self.source.name,
                "format": self.source.suffix.lower().lstrip("."),
                "sha256": self.sha256,
            },
            "stages": {},
            "files": {},
        }

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        manifest["tool"] = {"name": "modularcharacter", "version": __version__}
        # A converted file is written anew by every conversion and hashes differently.
        manifest["source"]["sha256"] = self.sha256
        manifest["updated_at"] = now()
        manifest["config"] = self.recorded_config()
        manifest["files"] = {
            path.relative_to(self.workspace).as_posix(): sha256_file(path)
            for path in sorted(self.workspace.rglob("*"))
            if path.is_file() and path.name != MANIFEST_NAME
        }
        write_json(self.workspace / MANIFEST_NAME, manifest)

    def recorded_config(self) -> dict[str, Any]:
        """The settings used, without machine-specific paths unless asked for."""
        # `convert` keeps its settings in its own record; nothing here depends on them.
        recorded = self.config.model_dump(mode="json", exclude={"conversion"})
        if not self.config.inspection.include_absolute_paths:
            recorded["blender"]["executable"] = None
            if self.config.output_root.is_absolute():
                recorded["output_root"] = None
            catalog = self.config.customization.catalog
            if catalog is not None and catalog.is_absolute():
                recorded["customization"]["catalog"] = None
        return recorded

    # -- stages -----------------------------------------------------------

    def inspect(self) -> dict[str, Any]:
        report_path = self.workspace / INSPECTION_NAME
        script_args = [
            "--output", str(report_path),
            "--weld-tolerance", repr(self.config.inspection.weld_tolerance),
        ]
        if self.config.inspection.include_absolute_paths:
            script_args.append("--include-absolute-paths")
        self.run_script("blender_inspect.py", script_args)
        report = read_json(report_path)

        character_path = self.workspace / CHARACTER_NAME
        record = character_record_from_report(report, asset_id=self.asset_id)
        if character_path.is_file():  # keep parts and license from earlier runs
            previous = read_json(character_path)
            record["parts"] = previous.get("parts", [])
            record["source"]["license"] = previous.get("source", {}).get("license")

        manifest = self.load_manifest()
        profiles = profiles_from_report(report, self.asset_id)
        self.remove_recorded_files(manifest, "skeleton_profiling", SKELETONS_DIR)
        skeleton_files = []
        for profile in {p["skeleton_profile_id"]: p for p in profiles.values()}.values():
            name = f"{SKELETONS_DIR}/{profile['skeleton_profile_id']}.json"
            write_json(self.workspace / name, profile)
            skeleton_files.append(name)
        record["skeleton_profiles"] = [
            {
                "skeleton_profile_id": profile["skeleton_profile_id"],
                "profile_kind": profile["profile_kind"],
                "fingerprint_version": profile["fingerprint_version"],
                "skeleton_fingerprint": profile["skeleton_fingerprint"],
                "bind_pose_fingerprint": profile["bind_pose_fingerprint"],
                "source_armature_name": armature_name,
                "record": f"{SKELETONS_DIR}/{profile['skeleton_profile_id']}.json",
            }
            for armature_name, profile in profiles.items()
        ]
        write_json(character_path, record)

        manifest["stages"]["skeleton_profiling"] = {
            "status": "completed",
            "completed_at": now(),
            "fingerprint_version": FINGERPRINT_VERSION,
            "profile_count": len(skeleton_files),
            "files": skeleton_files,
        }
        manifest["stages"]["inspection"] = {
            "status": "completed",
            "completed_at": now(),
            "blender_version": report["blender"]["version"],
            "report": INSPECTION_NAME,
            "character_record": CHARACTER_NAME,
            "warning_count": len(report["warnings"]),
        }
        self.save_manifest(manifest)
        return report

    def current_report(self) -> dict[str, Any]:
        """The inspection report of this source, inspecting again if it is stale."""
        report_path = self.workspace / INSPECTION_NAME
        if report_path.is_file():
            report = read_json(report_path)
            if (report["source"].get("sha256") == self.sha256
                    and report.get("schema_version") == REPORT_SCHEMA_VERSION):
                return report
        return self.inspect()

    def classify_pose(self, report: dict[str, Any] | None = None) -> dict[str, Any]:
        """Write the asset's pose profile. The asset itself is not changed."""
        report = report or self.current_report()
        profile = self.pose_profile  # set when this asset is the output of a conversion
        if profile is None:
            profiles = profiles_from_report(report, self.asset_id)
            distinct = list({p["skeleton_profile_id"]: p for p in profiles.values()}.values())
            settings = self.config.pose
            profile = build_pose_profile(
                asset_id=self.asset_id,
                source_sha256=self.sha256,
                rig_status=rig_class_from_report(report),
                skeleton_profiles=distinct,
                parameters={key: getattr(settings, key) for key in (
                    "t_pose_max_angle", "a_pose_min_angle", "a_pose_max_angle",
                    "max_side_difference", "max_elbow_bend", "min_confidence")},
                tool_versions={"modularcharacter": __version__,
                               "blender": report["blender"]["version"]},
            )
        self.record_pose(profile, [])
        return profile

    def record_pose(self, profile: dict[str, Any], extra_files: list[str]) -> None:
        manifest = self.load_manifest()
        self.remove_recorded_files(manifest, "pose_normalization", DERIVED_DIR)
        write_json(self.workspace / POSE_PROFILE_NAME, profile)
        converted_here = bool(extra_files)
        manifest["stages"]["pose_normalization"] = {
            "status": "completed",
            "completed_at": now(),
            "result": profile["status"],
            "pose_profile_id": profile["pose_profile_id"],
            "source_pose": profile["source_pose"],
            "result_pose": profile["result_pose"],
            "rig_status": profile["rig_status"],
            "normalization_method": profile["normalization_method"],
            "derived_asset_id": profile["derived_asset_id"] if converted_here else None,
            "derived_file": extra_files[0] if converted_here else None,
            "record": POSE_PROFILE_NAME,
            "files": [POSE_PROFILE_NAME, *extra_files],
        }
        self.save_manifest(manifest)

    def normalize_pose(self, report: dict[str, Any] | None = None) -> tuple[Job, dict[str, Any]]:
        """Classify the pose and, where turning the arms is enough, convert a copy to A-pose.

        Returns the job the later stages continue with, which is this one or the
        job of the converted asset, and the pose profile. An asset in A-pose already
        keeps its pose; a copy is made only when cloth in it gets bones of its own.
        """
        profile = self.classify_pose(report)
        arm_bones = profile["parameters"].get("arm_bones")
        settings = self.config.pose
        as_it_is = profile["source_pose"] == TARGET_POSE and profile["status"] == "passed"
        wanted = (settings.cape_bones or settings.skirt_bones if as_it_is
                  else profile["parameters"].get("convertible"))
        if self.pose_profile is not None or not settings.convert or not wanted:
            return self, profile

        target = None if as_it_is else settings.target_arm_angle
        angles = profile["parameters"]["arm_angles"]
        new_id = derived_asset_id(conversion_profile_id(
            profile, target, settings.repair_stray_weights,
            settings.cape_bones, settings.skirt_bones))
        relative = f"{DERIVED_DIR}/{new_id}.blend"
        derived_file = self.workspace / relative
        job_path = self.workspace / ".pose-job.json"
        result_path = self.workspace / ".pose-result.json"
        write_json(job_path, {
            "armature": profile["parameters"]["source_armature_name"],
            "edge_stretch_limit": settings.max_edge_stretch,
            "tear_limits": self.config.deformation.model_dump(),
            "limbs": limbs_of(profile["parameters"], profile["joint_landmarks"]),
            "repair_stray_weights": settings.repair_stray_weights,
            "cape_bones": settings.cape_bones,
            "skirt_bones": settings.skirt_bones,
            "rotations": [] if as_it_is else [
                # About +Y a positive angle turns +X down, so the right arm turns the other way.
                {"bone": arm_bones["left"],
                 "degrees": settings.target_arm_angle - angles["left"]},
                {"bone": arm_bones["right"],
                 "degrees": -(settings.target_arm_angle - angles["right"])},
            ],
        })
        review_relative = f"{REVIEW_DIR}/pose_conversion.blend"
        review_file = self.workspace / review_relative
        review_file.unlink(missing_ok=True)
        try:
            self.run_script("blender_pose_convert.py", [
                "--job", str(job_path), "--output", str(derived_file),
                "--result", str(result_path), "--review-file", str(review_file),
            ])
            conversion = read_json(result_path)
            if as_it_is and not any((conversion.get(kind) or {}).get("bones")
                                    for kind in ("cape", "skirt")):
                derived_file.unlink(missing_ok=True)
                profile["warnings"].append(
                    "No cloth was found that needs bones of its own; the asset was left as it is.")
                self.record_pose(profile, [])
                return self, profile
            derived = Job(
                derived_file, self.config, asset_id=new_id,
                derived_from={"asset_id": self.asset_id, "sha256": self.sha256,
                              "pose_profile_id": conversion_profile_id(
                                  profile, target,
                                  settings.repair_stray_weights, settings.cape_bones,
                                  settings.skirt_bones)},
            )
            skeletons = list({p["skeleton_profile_id"]: p for p in profiles_from_report(
                derived.inspect(), new_id).values()}.values())
        except (BlenderRunError, OSError, ValueError, KeyError) as error:
            derived_file.unlink(missing_ok=True)
            review_file.unlink(missing_ok=True)
            failed = {**profile, "status": "needs_review", "review_required": True}
            failed["warnings"] = [*profile["warnings"], f"Conversion to A-pose failed: {error}"]
            failed["validation"] = {**profile["validation"], "reasons": failed["warnings"]}
            self.record_pose(failed, [])
            return self, failed
        finally:
            job_path.unlink(missing_ok=True)
            result_path.unlink(missing_ok=True)

        converted = build_conversion_profile(
            profile,
            derived_sha256=derived.sha256,
            derived_skeleton=skeletons[0] if len(skeletons) == 1 else None,
            conversion=conversion,
            target_arm_angle=target,
            max_edge_stretch=settings.max_edge_stretch,
            tear_limits=self.config.deformation.model_dump(),
            accept_converted=settings.accept_converted,
        )
        reviewed = bool(conversion.get("review_file")) and review_file.is_file()
        converted["parameters"]["review_file"] = review_relative if reviewed else None
        self.record_pose(converted, [relative, *([review_relative] if reviewed else [])])
        derived.pose_profile = converted
        derived.converted_from = self.source
        derived.classify_pose()
        return derived, converted

    def remove_recorded_files(self, manifest: dict[str, Any], stage: str, directory: str) -> None:
        """Delete the files a previous run of a stage recorded, and nothing else."""
        target = (self.workspace / directory).resolve()
        for relative in manifest["stages"].get(stage, {}).get("files", []):
            path = (self.workspace / relative).resolve()
            if path.parent == target and path.is_file():
                path.unlink()

    def extract(self) -> tuple[Job, list[dict[str, Any]]]:
        """Normalize the pose, then extract parts. Returns the job the parts belong
        to, which is the converted asset's when the pose was converted."""
        job, profile = self.normalize_pose()
        job.pose = part_pose(profile)
        return job, job.extract_stage()

    def extract_stage(self) -> list[dict[str, Any]]:
        report = self.current_report()
        profiles = profiles_from_report(report, self.asset_id)

        settings = self.config.extraction
        manifest = self.load_manifest()
        # Results of an earlier run do not describe this one, whether or not it succeeds.
        self.remove_recorded_files(manifest, "extraction", PARTS_DIR)
        # A deformation profile describes the parts it was made from.
        (self.workspace / DEFORMATION_PROFILE_NAME).unlink(missing_ok=True)
        manifest["stages"].pop("deformation", None)
        (self.workspace / BASELINE_NAME).unlink(missing_ok=True)  # it measured the old parts
        character_path = self.workspace / CHARACTER_NAME
        character = read_json(character_path)
        character["parts"] = []
        write_json(character_path, character)

        staging = self.workspace / STAGING_DIR
        shutil.rmtree(staging, ignore_errors=True)
        try:
            records, stage = self.extract_parts(report, profiles, staging)
        except (BlenderRunError, OSError, ValueError, KeyError) as error:
            shutil.rmtree(staging, ignore_errors=True)
            manifest["stages"]["extraction"] = {
                "status": "failed",
                "completed_at": now(),
                "mode": settings.mode,
                "export_format": settings.export_format,
                "error": str(error) or type(error).__name__,
                "part_count": 0,
                "files": [],
            }
            self.save_manifest(manifest)
            raise BlenderRunError(f"Extraction failed, no parts were kept: {error}") from error

        character["parts"] = [
            {
                "part_id": record["part_id"],
                "category": record["category"],
                "subcategory": record["subcategory"],
                "record": f"{PARTS_DIR}/{record['part_id']}.json",
                "file": record["file"]["path"],
            }
            for record in records
        ]
        write_json(character_path, character)
        stage["files"] += self.record_baseline(records)
        manifest["stages"]["extraction"] = stage
        self.save_manifest(manifest)
        return records

    def record_baseline(self, records: list[dict[str, Any]]) -> list[str]:
        """Measure where the parts just extracted cut into each other and write it
        beside them. Returns the file written, or nothing when the measurement could
        not be made: validation then has no baseline and reviews every crossing."""
        try:
            measured = measure_parts(
                self.blender,
                [(record["part_id"], self.workspace / record["file"]["path"])
                 for record in records],
                timeout_seconds=self.config.blender.timeout_seconds,
                converted=(self.converted_from, self.source) if self.converted_from else None,
                asset=None if self.derived_from else self.source,
                weld_tolerance=self.config.inspection.weld_tolerance,
                **blender_log(self.workspace, "crossing_baseline", self.config, self.blender,
                              (self.source.parent, "<source>")))
            write_json(self.workspace / BASELINE_NAME, make_baseline(
                asset_id=self.asset_id,
                measured_on="derived_copy" if self.derived_from else "source",
                part_files={record["part_id"]: record["file"]["sha256"] for record in records},
                measured=measured, measured_at=now(), tool_version=__version__,
                converted_from=self.derived_from if self.converted_from else None))
        except (BlenderRunError, OSError, ValueError, KeyError) as error:
            print(f"warning: the parts' crossings were not measured: {error}", file=sys.stderr)
            return []
        return [BASELINE_NAME]

    def extract_parts(
        self, report: dict[str, Any], profiles: dict[str, Any], staging: Path
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Extract into a staging directory and move the parts in only if all is well."""
        settings = self.config.extraction
        parts_dir = self.workspace / PARTS_DIR
        result_path = staging / "extraction-result.json"
        self.run_script("blender_extract.py", [
            "--output-dir", str(staging),
            "--result", str(result_path),
            "--asset-id", self.asset_id,
            "--mode", settings.mode,
            "--export-format", settings.export_format,
            "--weld-tolerance", repr(self.config.inspection.weld_tolerance),
            "--tiny-island-polygons", str(settings.tiny_island_polygons),
        ])
        result = read_json(result_path)

        source_polygons = sum(obj["polygon_count"] for obj in result["objects"])
        part_polygons = sum(raw["geometry"]["polygon_count"] for raw in result["parts"])
        if part_polygons != source_polygons:
            raise ValueError(
                f"geometry was lost: the source has {source_polygons} polygons, "
                f"the parts have {part_polygons}"
            )
        part_ids = [raw["part_id"] for raw in result["parts"]]
        if len(set(part_ids)) != len(part_ids):
            raise ValueError("two parts were given the same part ID")
        for raw in result["parts"]:
            part_file = staging / raw["file"]["name"]
            if not part_file.is_file() or part_file.stat().st_size == 0:
                raise ValueError(f"part file was not written: {raw['file']['name']}")

        textures = {
            material["name"]: material.get("textures", [])
            for obj in report["objects"]
            for material in obj["materials"]
            if material
        }
        rules = [rule.model_dump() for rule in settings.category_rules]
        records, written = [], []
        for raw in result["parts"]:
            file_name = raw["file"]["name"]
            raw["file"] = {"path": f"{PARTS_DIR}/{file_name}", "format": raw["file"]["format"]}
            record = build_part_record(
                raw,
                asset_id=self.asset_id,
                source=report["source"],
                unit_scale=report["scene"].get("scale_length"),
                category_rules=rules,
                material_textures=textures,
                skeleton_profiles=profiles,
                pose=self.pose,
                file_sha256=sha256_file(staging / file_name),
            )
            write_json(staging / f"{raw['part_id']}.json", record)
            records.append(record)
            written += [record["file"]["path"], f"{PARTS_DIR}/{raw['part_id']}.json"]

        parts_dir.mkdir(parents=True, exist_ok=True)
        for name in written:
            (staging / Path(name).name).replace(self.workspace / name)
        shutil.rmtree(staging)

        stage = {
            "status": "completed",
            "completed_at": now(),
            "blender_version": result["blender"]["version"],
            "mode": settings.mode,
            "export_format": settings.export_format,
            "part_count": len(records),
            "source_polygon_count": source_polygons,
            "part_polygon_count": part_polygons,
            "skipped": result["skipped"],
            "rig_status": asset_rig_class(
                part_rig_class(record["rig"]["status"], record["rig"]["weight_status"])
                for record in records
            ),
            "files": written,
        }
        return records, stage


def load_target_profile(target: Path) -> dict[str, Any]:
    """Read the target skeleton profile from a profile file or a job workspace."""
    target = target.expanduser().resolve()
    if target.is_file():
        profile = read_json(target)
    elif (target / CHARACTER_NAME).is_file():
        listed = read_json(target / CHARACTER_NAME).get("skeleton_profiles", [])
        records = sorted({entry["record"] for entry in listed})
        if not records:
            raise UsageError(
                f"{target} has no skeleton: no part of this asset is weighted to bones, and "
                "nothing here makes a rig. Give the character bones and weights first, or "
                "pass the skeleton of another asset as --target for parts with an anchor."
            )
        if len(records) != 1:
            raise UsageError(
                f"{target} has {len(records)} skeleton profiles; "
                "pass the profile file of the one to use as --target."
            )
        profile = read_json(target / records[0])
    else:
        raise UsageError(f"Target is neither a skeleton profile nor a job workspace: {target}")
    if not isinstance(profile, dict) or "skeleton_profile_id" not in profile:
        raise UsageError(f"Not a skeleton profile: {target}")
    return profile


def load_workspace_parts(workspace: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Read the part records of a job workspace and check each part file's hash.

    The segmentation folder of a workspace is read as the parts `segment --separate`
    cut out by face labels, in place of the parts `extract` made.
    """
    workspace = workspace.expanduser().resolve()
    if (workspace / SEGMENTATION_REPORT_NAME).is_file():
        report = read_json(workspace / SEGMENTATION_REPORT_NAME)
        listed = (report.get("separation") or {}).get("parts") or []
        if (report.get("separation") or {}).get("status") != "separated" or not listed:
            raise UsageError(f"No separated parts in {workspace}; run `segment --separate`.")
        parts, states = [], {}
        for entry in listed:
            record = read_json(workspace / entry["record"])
            # Paths in these records start at the asset's folder, the one above.
            part_file = workspace.parent / record["file"]["path"]
            states[record["part_id"]] = (
                "missing" if not part_file.is_file() else
                "ok" if sha256_file(part_file) == record["file"].get("sha256") else "changed")
            parts.append(record)
        return parts, states
    if not (workspace / CHARACTER_NAME).is_file():
        raise UsageError(f"Not a job workspace (no {CHARACTER_NAME}): {workspace}")
    manifest_path = workspace / MANIFEST_NAME
    stages = read_json(manifest_path)["stages"] if manifest_path.is_file() else {}
    if (stages.get("conversion") or {}).get("status") == "failed":
        raise UsageError(f"The conversion in {workspace} failed; it has no part "
                         f"({CONVERSION_NAME} says why).")
    if (stages.get("extraction") or stages.get("conversion") or {}).get("status") != "completed":
        raise UsageError(f"No completed extraction in {workspace}; run `extract` first.")
    parts, states = [], {}
    for entry in read_json(workspace / CHARACTER_NAME).get("parts", []):
        record = read_json(workspace / entry["record"])
        part_file = workspace / record["file"]["path"]
        if not part_file.is_file():
            states[record["part_id"]] = "missing"
        elif sha256_file(part_file) != record["file"].get("sha256"):
            states[record["part_id"]] = "changed"
        else:
            states[record["part_id"]] = "ok"
        parts.append(record)
    return parts, states


def part_skeletons(workspace: Path, parts: list[dict[str, Any]]) -> dict[str, dict]:
    """By part ID, the skeleton profile the part's asset recorded for it; parts whose
    profile is not there are left out."""
    folder = asset_folder(workspace)
    found = {}
    for part in parts:
        name = (part.get("rig") or {}).get("skeleton_profile_id")
        path = folder / SKELETONS_DIR / f"{name}.json"
        if name and path.is_file():
            found[part["part_id"]] = read_json(path)
    return found


def asset_folder(workspace: Path) -> Path:
    """The folder of the asset a workspace belongs to: itself, or the one above the
    segmentation folder."""
    workspace = workspace.expanduser().resolve()
    return workspace.parent if (workspace / SEGMENTATION_REPORT_NAME).is_file() else workspace


def approval_subject(folder: Path, subject: str) -> tuple[list[str], dict[str, str], dict]:
    """What an approval of `subject` would accept in this asset folder, the files it
    would be about with their hashes, and figures to record. Raises ApprovalError."""
    if subject == "pose":
        path = folder / POSE_PROFILE_NAME
        if not path.is_file():
            raise ApprovalError(f"No pose profile in {folder}; run `pose` or `extract`.")
        profile = read_json(path)
        return check_pose(profile), {POSE_PROFILE_NAME: sha256_file(path)}, {
            "pose_profile_id": profile.get("pose_profile_id"),
            "source_pose": profile.get("source_pose"), "result_pose": profile.get("result_pose"),
            "normalization_method": profile.get("normalization_method")}
    if subject == "conversion":
        return conversion_subject(folder)
    directory = folder / "segmentation"
    path = directory / SEGMENTATION_REPORT_NAME
    if not path.is_file():
        raise ApprovalError(f"No segmentation in {folder}; run `segment --job-workspace`.")
    report = read_json(path)
    accepted = check_segmentation(report)
    files = {f"segmentation/{SEGMENTATION_REPORT_NAME}": sha256_file(path)}
    for part in report["separation"]["parts"]:
        for name in (part["file"], part["record"]):
            if not (directory / name).is_file():
                raise ApprovalError(f"Part file missing: {directory / name}")
            files[f"segmentation/{name}"] = sha256_file(directory / name)
        record = read_json(directory / part["record"])
        if files[f"segmentation/{part['file']}"] != record["file"].get("sha256"):
            raise ApprovalError(f"Part file {part['file']} is not the one its record describes.")
    return accepted, files, {
        "confidence": report.get("confidence"), "target_object": report.get("target_object"),
        "part_ids": [part["part_id"] for part in report["separation"]["parts"]],
        "label_source": (report.get("label_source") or {}).get("kind")}


def conversion_subject(folder: Path) -> tuple[list[str], dict[str, str], dict]:
    """`approval_subject` for a garment whose skin weights were converted."""
    path = folder / CONVERSION_NAME
    if not path.is_file():
        raise ApprovalError(f"No conversion in {folder}; run `convert`.")
    record = read_json(path)
    try:
        accepted = check_conversion(record)
    except ConversionError as error:
        raise ApprovalError(str(error)) from error
    part_id = record["output"]["part_id"]
    listed = f"{PARTS_DIR}/{part_id}.json"
    if not (folder / listed).is_file():
        raise ApprovalError(f"Part record missing: {folder / listed}")
    name = read_json(folder / listed)["file"]["path"]
    files = {CONVERSION_NAME: sha256_file(path), listed: sha256_file(folder / listed)}
    if not (folder / name).is_file():
        raise ApprovalError(f"Part file missing: {folder / name}")
    files[name] = sha256_file(folder / name)
    if files[name] != record["output"]["file_sha256"]:
        raise ApprovalError(f"Part file {name} is not the one the conversion made.")
    return accepted, files, {
        "conversion_id": record["conversion_id"], "part_id": part_id,
        "method": record["method"], "garment_part_id": record["source"]["part_id"],
        "body_part_id": record["target"]["body"]["part_id"]}


def reviewed_pictures(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """The pictures a reviewer names as looked at: file name, SHA-256, and the hash
    of the file each was drawn of when a `pictures.json` beside it says so. Only
    the name is kept: where the pictures lie is not part of the record."""
    found = []
    for path in paths:
        path = path.expanduser().resolve()
        if not path.is_file():
            raise UsageError(f"No such picture: {path}")
        drawn: Any = {}
        try:
            drawn = read_json(path.parent / PICTURES_OF_NAME)
        except (OSError, json.JSONDecodeError):
            pass
        of = drawn.get(path.stem) if isinstance(drawn, dict) else None
        found.append({"name": path.name, "sha256": sha256_file(path),
                      "of": of if isinstance(of, str) else None})
    return found


def approve(workspace: Path, subject: str, reviewer: str | None, note: str | None,
            withdraw: bool, kind: str = "human",
            reviewed: Sequence[Path] = (), *,
            request_id: str | None = None) -> tuple[dict[str, Any] | None, Path]:
    """Record the approval of a reviewed result of an asset, or withdraw it. With
    `request_id`, only when that review request is still what there is to approve."""
    folder = asset_folder(workspace)
    manifest = folder / MANIFEST_NAME
    if not manifest.is_file():
        raise UsageError(f"Not a job workspace (no {MANIFEST_NAME}): {folder}")
    asset_id = read_json(manifest)["asset_id"]
    path = folder / APPROVALS_NAME
    document, token = read_json_guarded(path)
    try:
        if withdraw:
            replace_json(path, without_approval(document or {}, subject), token)
            return None, path
        accepted, files, details = approval_subject(folder, subject)
        still_asked(request_id, subject, asset_id, None, files, accepted)
        approval = make_approval(subject, reviewer or "", note, accepted, files, now(),
                                 __version__, details, kind=kind,
                                 reviewed=reviewed_pictures(reviewed))
        replace_json(path, with_approval(document, asset_id, approval), token)
    except ApprovalError as error:
        raise UsageError(str(error)) from error
    return approval, path


def reviewed_files(directory: Path, plan: dict[str, Any]) -> dict[str, str | None]:
    """The files an approval of a validation check is about, by their path from the
    plan's folder, with the hash each has now (None when it is gone): the assembled
    file, and the record of where the parts' open edges were."""
    names = [plan["output"]["path"]]
    if (plan.get("assembly") or {}).get("seam_baseline"):
        names.append(plan["assembly"]["seam_baseline"]["path"])
    return {name: sha256_file(directory / name) if (directory / name).is_file() else None
            for name in names}


def validation_approvals(plan_path: Path, plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The approvals of validation checks that still apply to a plan, by check."""
    path = plan_path.parent / VALIDATION_APPROVALS_NAME
    try:
        document = read_json(path) if path.is_file() else None
    except (OSError, json.JSONDecodeError):
        return {}
    return standing_validation_approvals(
        document, plan["assembly_id"], reviewed_files(plan_path.parent, plan),
        plan.get("validation") or {})


def pairs_folder(plan_path: Path, output_root: Path | None = None) -> Path | None:
    """Where the crossings a person asked to keep are: in the output root the plan lies in
    (`<output root>/assemblies/<id>/`). A plan written elsewhere is compared with those of
    `output_root` and keeps none (None): a decision about it could not find them again."""
    assemblies = plan_path.parent.parent
    if assemblies.name == ASSEMBLIES_DIR:
        return assemblies.parent / PAIRS_DIR
    return output_root.expanduser().resolve() / PAIRS_DIR if output_root else None


def keep_pairs(folder: Path, plan: dict[str, Any], crossings: Sequence[dict[str, Any]],
               approval: dict[str, Any]) -> list[Path]:
    """Keep the crossings of a plan that `approval` accepted, one file for each pair."""
    hashes = {entry["part_id"]: (entry.get("file") or {}).get("sha256")
              for entry in plan["parts"]}
    written = []
    for pair in crossings:
        path = folder / (pair_id((hashes[pair["a"]], hashes[pair["b"]]),
                                 plan["target_skeleton_profile_id"]) + ".json")
        document, token = read_json_guarded(path)
        replace_json(path, with_pair(document, plan, pair, approval, __version__), token)
        written.append(path)
    return written


def end_pairs(folder: Path | None, approvals: Sequence[str]) -> list[Path]:
    """End every kept crossing that rests on one of these approvals (their IDs)."""
    ended = []
    for path in sorted(folder.glob("pair-*.json")) if folder and folder.is_dir() else []:
        try:
            document, token = read_json_guarded(path)
            after = without_approval_of(document, approvals, now())
        except (ValueError, KeyError, TypeError, AttributeError):
            continue            # not a record; nothing is taken from it either
        if after is not None:
            replace_json(path, after, token)
            ended.append(path)
    return ended


def kept_pairs(folder: Path | None, plan: dict[str, Any],
               baselines: Mapping[tuple[str, str], Mapping[str, Any]]
               ) -> dict[tuple[str, str], dict[str, Any]]:
    """The crossings kept in `folder` that speak for pairs of a plan, by the two parts."""
    found = {}
    for identity, files in candidates(plan, baselines) if folder else []:
        path = folder / f"{identity}.json"
        try:
            pair = standing_pair(read_json(path), files, plan["target_skeleton_profile_id"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue            # no record, or one that cannot be read: the crossing is asked about
        if pair is not None:
            found[pair["a"], pair["b"]] = pair
    return found


def lapsed_pairs(folder: Path | None, plan: dict[str, Any]) -> list[str]:
    """The kept crossings a validated plan rests on whose approval no longer stands."""
    used = plan["validation"].get("approved_pairs") or []
    standing = kept_pairs(folder, plan, {}) if used else {}
    return [f"{entry['a']} and {entry['b']} ({entry['pair_id']})" for entry in used
            if (standing.get((entry["a"], entry["b"])) or {}).get("approval", {}).get(
                "approval_id") != entry["approval"]["approval_id"]]


def approve_validation(plan_path: Path, check: str, reviewer: str | None, note: str | None,
                       withdraw: bool, kind: str = "human",
                       reviewed: Sequence[Path] = (), *,
                       request_id: str | None = None, keep: bool = False
                       ) -> tuple[dict[str, Any] | None, Path, list[Path]]:
    """Record the approval of one check that validation sent to review, or withdraw
    it. `plan_path` is the plan or its folder. With `keep`, the approved crossings of parts
    of different assets are kept for other assemblies (`pairs_folder`). Withdrawing ends
    what was kept. The last value is the pair records that were written."""
    plan_path = plan_path.expanduser().resolve()
    if plan_path.is_dir():
        plan_path = plan_path / "assembly-plan.json"
    if not plan_path.is_file():
        raise UsageError(f"Plan not found: {plan_path}")
    plan = read_json(plan_path)
    if not isinstance(plan, dict) or "assembly_id" not in plan:
        raise UsageError(f"Not an assembly plan: {plan_path}")
    path = plan_path.parent / VALIDATION_APPROVALS_NAME
    document, token = read_json_guarded(path)
    try:
        folder = pairs_folder(plan_path)
        if withdraw:
            remaining = without_validation_approval(document or {}, check)
            # Before the approval: what is kept must never rest on one that is gone.
            ended = end_pairs(folder, approval_ids(document, check))
            replace_json(path, remaining, token)
            return None, path, ended
        if plan.get("status") != "assembled" or "result" not in plan.get("validation", {}):
            raise ApprovalError("Only an assembled plan that `validate` sent to review has "
                                "anything to approve.")
        accepted = check_validation(plan["validation"], check)
        crossings: list[dict[str, Any]] = []
        if keep:
            crossings = crossings_to_keep(plan, check, folder)
        files = reviewed_files(plan_path.parent, plan)
        if files[plan["output"]["path"]] != plan["output"]["sha256"]:
            raise ApprovalError("The assembled file is missing or not the one the plan "
                                "describes; assemble and validate again.")
        present = {name: digest for name, digest in files.items() if digest}
        still_asked(request_id, "validation", plan["assembly_id"], check, present, accepted)
        approval = make_validation_approval(
            check, reviewer or "", note, accepted, present, now(), __version__,
            kind=kind, reviewed=reviewed_pictures(reviewed))
        replace_json(path, with_validation_approval(document, plan["assembly_id"], approval),
                     token)
        written = keep_pairs(folder, plan, crossings, approval) if crossings else []
    except ApprovalError as error:
        raise UsageError(str(error)) from error
    return approval, path, written


def approval_ids(document: Mapping[str, Any] | None, check: str) -> list[str]:
    """Every approval of a check there is or was in an assembly's approvals."""
    return [entry["approval_id"] for name in ("approvals", "superseded")
            for entry in (document or {}).get(name) or [] if entry.get("check") == check]


def crossings_to_keep(plan: dict[str, Any], check: str, folder: Path | None
                      ) -> list[dict[str, Any]]:
    """The crossings an approval of `check` can keep; an ApprovalError when there are none."""
    if check != PAIR_CHECK:
        raise ApprovalError(f"Only an approval of {PAIR_CHECK} can keep pairs, not of {check}.")
    if folder is None:
        raise ApprovalError("Pairs are kept in the output root of an assembly, and this plan "
                            f"does not lie in an output root's {ASSEMBLIES_DIR} folder. "
                            "Approve them without keeping them.")
    crossings, left = pairs_to_keep(plan)
    if not crossings:
        raise ApprovalError("None of these crossings can be kept for other assemblies"
                            + (": " + " ".join(left) if left else ".")
                            + " Approve them without keeping them.")
    return crossings


def standing_in(folder: Path) -> dict[str, dict[str, Any]]:
    """The approvals in an asset's folder that still apply, by subject."""
    path = folder / APPROVALS_NAME
    if not path.is_file():
        return {}
    document = read_json(path)
    current = {name: (sha256_file(folder / name) if (folder / name).is_file() else None)
               for approval in document.get("approvals", [])
               for name in approval.get("files") or {}}
    return standing_approvals(document, current)


def approvals_for(workspace: Path, parts: list[dict[str, Any]]) -> dict[str, dict]:
    """The standing approvals that apply to each of a workspace's parts, by part ID.

    An approval stands while every file it was about has the hash it had. The
    pose approval is of the profile the part names; the segmentation approval
    names the parts it covers, the conversion approval the one part it made.
    """
    standing = standing_in(asset_folder(workspace))
    found: dict[str, dict] = {}
    for part in parts:
        mine = {}
        pose = standing.get("pose")
        if pose and pose["details"].get("pose_profile_id") == part.get("pose_profile_id"):
            mine["pose"] = pose
        cut = standing.get("segmentation")
        if cut and part["part_id"] in (cut["details"].get("part_ids") or []):
            mine["segmentation"] = cut
        made = standing.get("conversion")
        if made and part["part_id"] == made["details"].get("part_id"):
            mine["conversion"] = made
        if mine:
            found[part["part_id"]] = mine
    return found


def conversions_of(workspace: Path, parts: list[dict[str, Any]], roots: Sequence[Path]
                   ) -> tuple[dict[str, dict], dict[str, dict]]:
    """For the parts of a workspace whose skin weights were converted: the conversion
    record by part ID, where there is one, and the standing approval of the pose they rest
    in. That pose is the target character's, so its approval is looked for in the folder
    of the asset the reference body is of, among `roots`."""
    folder = asset_folder(workspace)
    records: dict[str, dict] = {}
    poses: dict[str, dict] = {}
    for part in parts:
        said = (part.get("rig") or {}).get("conversion")
        if not said:
            continue
        try:
            records[part["part_id"]] = read_json(folder / CONVERSION_NAME)
        except (OSError, json.JSONDecodeError):
            pass                # the gate rejects a converted part without its record
        body_asset = (said.get("body") or {}).get("asset_id")
        for root in (*roots, folder.parent / str(body_asset)):
            pose = standing_in(root).get("pose") if root.name == body_asset else None
            if pose and pose["details"].get("pose_profile_id") == part.get("pose_profile_id"):
                poses[part["part_id"]] = pose
                break
    return records, poses


def load_anchors(path: Path, profile: dict[str, Any]) -> tuple[dict[str, dict], dict[str, Any]]:
    """The anchors of an anchor file by part ID, and what the plan says of the file."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise UsageError(f"Anchor file not found: {path}")
    try:
        anchors = parse_anchors(read_json(path), profile["skeleton_profile_id"])
    except (AnchorError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise UsageError(f"Anchor file {path.name} cannot be used: {error}.") from error
    return anchors, {"file_name": path.name, "sha256": sha256_file(path)}


def load_bone_mappings(paths: Sequence[Path]) -> list[dict[str, Any]]:
    """The mapping files of bones (`convert --mapping`) that were given, each with its
    absolute path, its hash and the skeletons it is for. Whether its bones are theirs shows
    where the skeletons are at hand."""
    found: list[dict[str, Any]] = []
    for path in paths:
        path = path.expanduser().resolve()
        if not path.is_file():
            raise UsageError(f"Mapping file not found: {path}")
        try:
            document = read_json(path)
            source, target = mapped_skeletons(document)
        except (MappingError, json.JSONDecodeError, UnicodeDecodeError) as error:
            raise UsageError(f"Mapping file {path.name} cannot be used: {error}.") from error
        if other := next((entry["path"].name for entry in found
                          if entry["source_skeleton_profile_id"] == source), None):
            raise UsageError(f"Mapping files {other} and {path.name} are for one skeleton "
                             f"({source}); only one of them can hold.")
        found.append({"path": path, "document": document, "sha256": sha256_file(path),
                      "source_skeleton_profile_id": source,
                      "target_skeleton_profile_id": target})
    return found


def mapping_entry(mapping: Mapping[str, Any]) -> dict[str, str]:
    """What a plan and a run report say of a mapping file."""
    return {"file_name": mapping["path"].name, "sha256": mapping["sha256"],
            "source_skeleton_profile_id": mapping["source_skeleton_profile_id"]}


def mapped_parts(mappings: Sequence[Mapping[str, Any]], skeletons: Mapping[str, dict],
                 target: dict[str, Any]) -> set[str]:
    """The parts whose skeleton one of the mapping files leads to the target from. A file
    that fits no part, or not these skeletons, is refused: it would say nothing."""
    parts: set[str] = set()
    for mapping in mappings:
        those = {name for name, profile in skeletons.items()
                 if profile["skeleton_profile_id"] == mapping["source_skeleton_profile_id"]}
        try:
            if not those:
                raise MappingError(f"no part is on its skeleton "
                                   f"{mapping['source_skeleton_profile_id']}")
            parse_mapping(mapping["document"], skeletons[min(those)], target)
        except MappingError as error:
            raise UsageError(f"Mapping file {mapping['path'].name} cannot be used: "
                             f"{error}.") from error
        parts |= those
    return parts


def assembly_stands(path: Path, planned: dict[str, Any], config: PipelineConfig
                    ) -> dict[str, Any] | None:
    """The plan at `path` when it was assembled from exactly what `planned` plans and
    its assembled file is still the one it describes; None otherwise."""
    try:
        earlier = read_json(path) if path.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None
    if (not isinstance(earlier, dict) or earlier.get("status") not in ("assembled", "validated")
            or any(earlier.get(key) != planned.get(key) for key in (
                "schema_version", "assembly_id", "parts", "policy", "tool",
                "target_skeleton_fingerprint", "target_bind_pose_fingerprint"))):
        return None
    made = earlier.get("output") or {}
    file = path.parent / str(made.get("path"))
    if (made.get("format") != config.assembly.export_format or not file.is_file()
            or sha256_file(file) != made.get("sha256")):
        return None
    return earlier


class UnknownPartError(UsageError):
    """A part was chosen that the given workspaces do not have."""


def part_name(part: dict[str, Any]) -> str:
    """A part as a person can tell it from the others: ID, category and source objects."""
    said = [part.get("category") or "unknown", *(part.get("source_objects") or [])]
    return f"{part['part_id']} ({', '.join(said)})"


def plan(
    workspaces: list[Path], target: Path, config: PipelineConfig, output: Path | None,
    only: list[str] | None = None, anchor_file: Path | None = None,
    keep_assembled: bool = False, variant: str | None = None,
    mapping_files: Sequence[Path] = (),
) -> tuple[dict[str, Any], Path]:
    """Run the compatibility gate over the parts of some workspaces; write the plan.

    With `keep_assembled`, a plan that was already assembled from the same parts with
    the same decisions, and whose assembled file is unchanged, is left as it is and
    returned: what was decided about that assembly then still holds.

    `variant` keeps a plan that carries more than its parts (a body reconstruction
    binding) in a folder of its own, away from the plan of the same parts without it.

    `mapping_files` say which bones of a garment's skeleton answer to the target's. They
    let no part pass; such a garment is `convertible`."""
    profile = load_target_profile(target)
    mappings = load_bone_mappings(mapping_files)
    anchors, anchor_source = (load_anchors(anchor_file, profile) if anchor_file is not None
                              else ({}, None))
    parts: list[dict[str, Any]] = []
    states: dict[str, str] = {}
    approvals: dict[str, dict] = {}
    skeletons: dict[str, dict] = {}
    conversions: dict[str, dict] = {}
    roots = [asset_folder(path) for path in (*workspaces, target) if path.is_dir()]
    for workspace in workspaces:
        found, found_states = load_workspace_parts(workspace)
        parts += found
        states.update(found_states)
        approvals.update(approvals_for(workspace, found))
        skeletons.update(part_skeletons(workspace, found))
        records, poses = conversions_of(workspace, found, roots)
        conversions.update(records)
        for part_id, pose in poses.items():
            approvals.setdefault(part_id, {})["pose"] = pose
    if stray := sorted(set(anchors) - {part["part_id"] for part in parts}):
        raise UsageError("Anchors for parts that are not in the given workspaces: "
                         + ", ".join(stray))
    if only:
        unknown = sorted(set(only) - {part["part_id"] for part in parts})
        if unknown:
            raise UnknownPartError(
                f"No such part in the given workspaces: {', '.join(unknown)}. They have "
                + ", ".join(map(part_name, parts)) + ".")
        parts = [part for part in parts if part["part_id"] in only]
    mapped = mapped_parts(mappings, skeletons, profile)
    try:
        result = build_plan(
            parts, profile,
            require_pose_profile=config.compatibility.require_pose_profile,
            file_states=states, approvals=approvals, anchors=anchors,
            rests={name: profile_rest_matrices(found) for name, found in skeletons.items()},
            skeletons=skeletons, conversions=conversions, mapped=mapped,
        )
    except ValueError as error:
        raise UsageError(str(error)) from error
    if anchor_source is not None:
        result["anchor_source"] = anchor_source
    if mappings:
        result["bone_mappings"] = [mapping_entry(mapping) for mapping in mappings]
    result["tool"] = {"name": "modularcharacter", "version": __version__}
    if output is None:
        folder = result["assembly_id"] + (f"-{variant}" if variant else "")
        output = config.output_root / ASSEMBLIES_DIR / folder / PLAN_NAME
    output = output.expanduser().resolve()
    if keep_assembled and (standing := assembly_stands(output, result, config)):
        return standing, output
    write_json(output, result)
    return result, output


def generate_bone_parameters(
    workspace: Path, parts: list[dict[str, Any]], config: PipelineConfig
) -> dict[str, Any] | None:
    """Make bone-driven parameters from the workspace's rig and measure them in Blender."""
    settings = config.customization.bone_parameters
    if not settings.enabled:
        return None
    recorded = settings.model_dump(exclude={"enabled", "accept_generated"})
    generated: dict[str, Any] = {"settings": recorded, "accepted": settings.accept_generated,
                                 "bindings": {}, "checks": {}, "rejected": [], "warnings": []}
    pose_path = workspace / POSE_PROFILE_NAME
    landmarks = read_json(pose_path).get("joint_landmarks", []) if pose_path.is_file() else []
    listed = read_json(workspace / CHARACTER_NAME).get("skeleton_profiles", [])
    records = sorted({entry["record"] for entry in listed})
    if not landmarks or len(records) != 1:
        generated["warnings"].append(
            "No bone-driven parameters were generated: they need one skeleton whose pose "
            "profile found the limbs of a humanoid.")
        return generated
    amounts = {name: recorded[name] for name in ("shoulder_width", "hip_width")}
    bindings, warnings = bone_bindings(landmarks, read_json(workspace / records[0]), amounts)
    generated["warnings"] += warnings
    if not bindings:
        return generated

    blender = find_blender(config.blender.executable)
    job_path = workspace / ".bone-parameters-job.json"
    result_path = workspace / ".bone-parameters-result.json"
    write_json(job_path, {
        "parameters": bindings,
        "parts": [{"part_id": part["part_id"], "file": str(workspace / part["file"]["path"])}
                  for part in parts],
    })
    try:
        run_blender_script(
            blender, script_path("blender_bone_parameters.py"),
            ["--job", str(job_path), "--result", str(result_path)],
            timeout_seconds=config.blender.timeout_seconds,
            **blender_log(workspace, "bone_parameters", config, blender),
        )
        measured = read_json(result_path)["parts"]
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    checks, rejected = judge_measurements(bindings, measured, settings.max_edge_stretch)
    generated.update(bindings=bindings, checks=checks, rejected=rejected)
    generated["warnings"] += [
        f"Generated parameter {entry['parameter_id']!r} was rejected: {entry['reason']}."
        for entry in rejected]
    return generated


def parameters(workspace: Path, config: PipelineConfig) -> tuple[dict[str, Any], Path]:
    """Map the shape keys of a workspace's parts to catalog parameters.

    Writes the asset's deformation profile into the workspace and records it in
    the manifest. It reads the part records; Blender is needed only when bone-driven
    parameters are generated, to measure them on the part files.
    """
    workspace = workspace.expanduser().resolve()
    parts, states = load_workspace_parts(workspace)
    stale = sorted(part_id for part_id, state in states.items() if state != "ok")
    if stale:
        raise UsageError("Part files are missing or changed; run `extract` again: "
                         + ", ".join(stale))
    manifest = read_json(workspace / MANIFEST_NAME)
    try:
        catalog = load_catalog(config.customization.catalog)
        generated = generate_bone_parameters(workspace, parts, config)
        profile = build_deformation_profile(
            parts, catalog,
            [rule.model_dump() for rule in config.customization.shape_key_rules],
            asset_id=manifest["asset_id"], generated=generated,
        )
    except ValueError as error:
        raise UsageError(str(error)) from error
    profile["created_at"] = now()
    profile["tool"] = {"name": "modularcharacter", "version": __version__}
    path = workspace / DEFORMATION_PROFILE_NAME
    write_json(path, profile)

    manifest["schema_version"] = MANIFEST_SCHEMA_VERSION
    manifest["stages"]["deformation"] = {
        "status": "completed",
        "completed_at": profile["created_at"],
        "result": profile["status"],
        "deformation_profile_id": profile["deformation_profile_id"],
        "catalog": profile["catalog"],
        "record": DEFORMATION_PROFILE_NAME,
        "files": [DEFORMATION_PROFILE_NAME],
    }
    manifest["tool"] = profile["tool"]
    manifest["updated_at"] = profile["created_at"]
    manifest["files"] = {
        file.relative_to(workspace).as_posix(): sha256_file(file)
        for file in sorted(workspace.rglob("*"))
        if file.is_file() and file.name != MANIFEST_NAME
    }
    write_json(workspace / MANIFEST_NAME, manifest)
    return profile, path


def find_part_file(entry: dict[str, Any], roots: list[Path]) -> Path:
    """Locate a planned part's file in the workspace of the asset it came from."""
    recorded = entry.get("file") or {}
    if not recorded.get("path") or not recorded.get("sha256"):
        raise UsageError(f"The plan does not record a file for {entry['part_id']}.")
    for root in roots:
        candidate = root / recorded["path"]
        if root.name == entry.get("source_asset_id") and candidate.is_file():
            if sha256_file(candidate) != recorded["sha256"]:
                raise UsageError(f"Part file changed since the plan was made: {candidate}")
            return candidate
    raise UsageError(
        f"Part file of {entry['part_id']} not found; pass the workspace of "
        f"{entry.get('source_asset_id')} with --workspace."
    )


def recorded_triangulation(part_file: Path) -> dict | None:
    """The triangles a part had when extracted; None for a record older than part 1.2."""
    record_path = part_file.with_suffix(".json")
    if not record_path.is_file():
        return None
    return (read_json(record_path).get("geometry") or {}).get("triangulated")


def approved_pair(files: dict[str, Path], hashes: dict[str, str],
                  target_skeleton_profile_id: str | None) -> dict[str, Any] | None:
    """What a plan records of two parts (`files`) of which one was converted to be worn on
    the other: how they crossed then, and the approval of that conversion. None when
    neither was, when the approval does not stand, or when a file or the skeleton is
    another now."""
    for path in files.values():
        folder = path.parent.parent
        try:
            approval = standing_in(folder).get("conversion")
            if approval is None or CONVERSION_NAME not in approval["files"]:
                continue
            pair = crossing_at_rest(read_json(folder / CONVERSION_NAME), hashes,
                                    target_skeleton_profile_id)
        except (OSError, json.JSONDecodeError):
            continue
        if pair is not None:
            return {"measured_on": APPROVED_PAIR, "pair": pair,
                    "approval": approval_entry(approval)}
    return None


def known_baselines(parts: list[dict[str, Any]], files: dict[str, Path],
                    target_skeleton_profile_id: str | None = None) -> list[dict[str, Any]]:
    """For every pair of planned parts that one baseline describes as they are: what
    it says of the pair, and what it was measured on. Of parts of different assets only a
    converted garment and the body it was converted to have one, from the conversion a
    person approved. Parts whose files are not the ones measured have none. Neither has a
    part an anchor placed: the baseline is of where it was in its asset, not of where it
    is now."""
    cache: dict[Path, dict | None] = {}

    def baseline_of(part_id: str) -> tuple[Path, dict | None]:
        # Beside the folder of the part files: the asset's workspace, or its segmentation.
        path = files[part_id].parent.parent / BASELINE_NAME
        if path not in cache:
            try:
                cache[path] = read_json(path) if path.is_file() else None
            except (OSError, json.JSONDecodeError):
                cache[path] = None
        return path, cache[path]

    parts = [entry for entry in parts if entry.get("attachment_anchor") != BONE_ANCHOR]
    hashes = {entry["part_id"]: entry["file"]["sha256"] for entry in parts}
    found = []
    for index, first in enumerate(parts):
        for second in parts[index + 1:]:
            a, b = sorted((first["part_id"], second["part_id"]))
            (here, baseline), (there, _) = baseline_of(a), baseline_of(b)
            pair = baseline_pair(baseline, a, b, hashes) if here == there else None
            if pair is not None:
                found.append({"a": a, "b": b, "measured_on": baseline["measured_on"],
                              "pair": pair})
                continue
            if here != there and (worn := approved_pair(
                    {part: files[part] for part in (a, b)},
                    {part: hashes[part] for part in (a, b)}, target_skeleton_profile_id)):
                found.append({"a": a, "b": b, **worn})
    return found


def garments_and_body(parts: list[dict[str, Any]], marks: Sequence[float]) -> dict[str, Any]:
    """Which parts of a plan `validate` measures the fit of: every garment to the body.
    With no body, or several, there is nothing to say which one a garment is worn on."""
    named = {category: sorted(entry["part_id"] for entry in parts
                              if entry.get("category") == category)
             for category in ("body", "clothing")}
    return {"bodies": named["body"], "garments": named["clothing"], "marks": list(marks)}


def known_seams(parts: list[dict[str, Any]], files: dict[str, Path]) -> dict[str, Any]:
    """For every planned part whose baseline compared its open edges with the asset as
    it was given: where those edges are and which of them that asset does not have.
    A part an anchor placed has none, as in `known_baselines`."""
    found = {}
    for entry in parts:
        if entry.get("attachment_anchor") == BONE_ANCHOR:
            continue
        path = files[entry["part_id"]].parent.parent / BASELINE_NAME
        try:
            baseline = read_json(path) if path.is_file() else None
        except (OSError, json.JSONDecodeError):
            baseline = None
        seams = seam_baseline(baseline, entry["part_id"], entry["file"]["sha256"])
        if seams is not None:
            found[entry["part_id"]] = seams
    return found


def anchor_job(entry: dict[str, Any], part_file: Path, result: dict[str, Any]
               ) -> dict[str, Any] | None:
    """What the assembler needs to attach a rigid part; None for a skinned one."""
    if entry.get("attachment_anchor") != BONE_ANCHOR:
        return None
    anchor, rests = entry.get("anchor") or {}, result.get("target_rest_matrices") or {}
    if anchor.get("bone") not in rests:
        raise UsageError(f"The plan does not say which bone {entry['part_id']} is attached to.")
    matrix = scene_transform(anchor, rests)
    if entry.get("local_transform") != matrix:
        raise UsageError(f"The plan's local_transform of {entry['part_id']} is not where its "
                         "anchor puts it; make the plan again.")
    record_path = part_file.with_suffix(".json")
    record = read_json(record_path) if record_path.is_file() else {}
    try:
        return {"bone": anchor["bone"], "matrix": matrix,
                "recorded_matrix": record["transform"]["matrix_world"],
                "recorded_bounds": record["geometry"]["bounds_local"]}
    except KeyError as error:
        raise UsageError(f"The record of {entry['part_id']} is missing or does not say what "
                         f"coordinates the part has: {record_path}") from error


def assemble(
    plan_path: Path, config: PipelineConfig, workspaces: list[Path]
) -> tuple[dict[str, Any], Path]:
    """Assemble the parts of a planned assembly plan on their shared skeleton.

    The result is written beside the plan, and the plan is updated with what
    happened. Only a plan the gate marked "planned" is assembled.
    """
    plan_path = plan_path.expanduser().resolve()
    if not plan_path.is_file():
        raise UsageError(f"Plan not found: {plan_path}")
    result = read_json(plan_path)
    if not isinstance(result, dict) or "assembly_id" not in result:
        raise UsageError(f"Not an assembly plan: {plan_path}")
    if result.get("status") not in ("planned", "assembled", "validated", "failed"):
        raise UsageError(
            f"Plan {result['assembly_id']} is {result.get('status')}; only a planned "
            "assembly can be assembled."
        )
    entries = result.get("parts", [])
    if not entries or not all(entry.get("accepted") for entry in entries):
        raise UsageError(f"Plan {result['assembly_id']} lists parts that were not accepted.")
    roots = [path.expanduser().resolve() for path in workspaces]
    roots += [(config.output_root / str(entry.get("source_asset_id"))).resolve()
              for entry in entries]
    ordered = assembly_order(entries)
    files = {entry["part_id"]: find_part_file(entry, roots) for entry in ordered}
    anchors = {entry["part_id"]: anchor_job(entry, files[entry["part_id"]], result)
               for entry in ordered}
    candidate = None
    if result.get("body_reconstruction") is not None:
        _, _, artifacts = body_reconstruction_evidence(plan_path, result)
        asset = result["body_reconstruction"]["asset_id"]
        candidate = {"source_mesh": str(artifacts["source_mesh"]),
                     "candidate_mesh": str(artifacts["candidate_mesh"]),
                     "parts": [entry["part_id"] for entry in ordered
                               if entry.get("source_asset_id") == asset]}
    blender = find_blender(config.blender.executable)

    export_format = config.assembly.export_format
    directory = plan_path.parent
    output = directory / f"{result['assembly_id']}.{export_format}"
    job_path, result_path = directory / ".assembly-job.json", directory / ".assembly-result.json"
    for old in directory.glob(f"{result['assembly_id']}.*"):
        old.unlink()  # an earlier result does not describe this run
    (directory / SEAM_BASELINE_NAME).unlink(missing_ok=True)
    shutil.rmtree(directory / EXPORT_DIR, ignore_errors=True)
    shutil.rmtree(directory / CUSTOMIZED_DIR, ignore_errors=True)
    shutil.rmtree(directory / REVIEW_DIR, ignore_errors=True)
    shutil.rmtree(directory / LOGS_DIR, ignore_errors=True)
    result.pop("export", None)
    result.pop("logs", None)
    write_json(job_path, {
        "skeleton_name": "Skeleton",
        "target_skeleton_fingerprint": result["target_skeleton_fingerprint"],
        "target_bind_pose_fingerprint": result["target_bind_pose_fingerprint"],
        "target_rest_matrices": result.get("target_rest_matrices"),
        "export_format": export_format,
        "output": str(output),
        "weld_tolerance": config.inspection.weld_tolerance,
        "parts": [{"part_id": entry["part_id"], "file": str(files[entry["part_id"]]),
                   "triangulated": recorded_triangulation(files[entry["part_id"]]),
                   "anchor": anchors[entry["part_id"]]}
                  for entry in ordered],
        "body_candidate": candidate,
    })
    try:
        try:
            run_blender_script(
                blender, script_path("blender_assemble.py"),
                ["--job", str(job_path), "--result", str(result_path)],
                timeout_seconds=config.blender.timeout_seconds,
                **blender_log(directory, "assemble", config, blender),
            )
        finally:
            note_log(result, directory, "assemble")
        done = read_json(result_path)
        if not output.is_file() or output.stat().st_size == 0:
            raise ValueError("the assembled file was not written")
        if [part["part_id"] for part in done["parts"]] != [e["part_id"] for e in ordered]:
            raise ValueError("the assembled parts are not the planned parts")
        for part in done["parts"]:
            if part.get("body_candidate"):
                part["body_candidate"].update({
                    f"{label}_sha256": result["body_reconstruction"]["hashes"][label]
                    for label in ("source_mesh", "candidate_mesh")})
        if sum("body_candidate" in part for part in done["parts"]) != (candidate is not None):
            raise ValueError("the body candidate was not applied to one part")
        for part in done["parts"]:  # what the part was like when extracted, for validate
            record_path = files[part["part_id"]].with_suffix(".json")
            geometry = (read_json(record_path).get("geometry") or {}
                        if record_path.is_file() else {})
            if "boundary_edge_count" in geometry:
                part["source_geometry"] = {
                    "boundary_edge_count": geometry["boundary_edge_count"],
                    "cut_boundary_edge_count": geometry.get("cut_boundary_edge_count", 0),
                    "weld_tolerance": geometry.get("weld_tolerance"),
                }
        done["intersection_baselines"] = known_baselines(
            ordered, files, result.get("target_skeleton_profile_id"))
        # The open edges the parts had, by place, for validate to compare with: kept
        # beside the plan, which names the file and its hash.
        seams = known_seams(ordered, files)
        (directory / SEAM_BASELINE_NAME).unlink(missing_ok=True)
        done["seam_baseline"] = None
        if seams:
            write_json(directory / SEAM_BASELINE_NAME, {"parts": seams})
            done["seam_baseline"] = {
                "path": SEAM_BASELINE_NAME,
                "sha256": sha256_file(directory / SEAM_BASELINE_NAME),
                "parts": sorted(seams)}
    except (BlenderRunError, OSError, ValueError, KeyError) as error:
        output.unlink(missing_ok=True)
        (directory / SEAM_BASELINE_NAME).unlink(missing_ok=True)
        result.update(status="failed", error=str(error) or type(error).__name__, output=None)
        write_json(plan_path, result)
        raise BlenderRunError(f"Assembly failed, nothing was kept: {error}") from error
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)

    findings = category_findings(entries)
    garments = judge_slots(entries, config.assembly.garment_slots)
    experimental = bool(result.get("policy", {}).get("experimental_override"))
    result.pop("error", None)
    result.update(
        status="assembled",
        output={"path": output.name, "format": export_format, "sha256": sha256_file(output)},
        assembly={
            "completed_at": now(),
            "blender_version": done["blender"]["version"],
            "order": [entry["part_id"] for entry in ordered],
            "skeleton": done["skeleton"],
            "parts": done["parts"],
            "intersection_baselines": done["intersection_baselines"],
            "seam_baseline": done["seam_baseline"],
        },
        validation={
            "shared_skeleton": "passed",
            "weight_integrity": "passed",
            "bone_influences": "not_run",
            "engine_import": "not_run",
            "categories": "needs_review" if findings else "passed",
            "category_findings": findings,
            GARMENT_SLOTS: garments["result"],
            "garment_slot_parts": garments["parts"],
            "findings": {GARMENT_SLOTS: garments["findings"]} if garments["findings"] else {},
            "seams": "not_run",
            "intersections": "not_run",
            "pose_deformation": "not_run",
            "pose_profiles": "not_run" if experimental else "passed",
        },
    )
    result["tool"] = {"name": "modularcharacter", "version": __version__}
    write_json(plan_path, result)
    return result, output


def slot_sentences(validation: dict[str, Any]) -> list[str]:
    """What there is to say of the garments' places: the findings, and what was not judged."""
    note = (validation.get("garment_slot_parts") or {}).get("note")
    return [*(validation.get("findings") or {}).get(GARMENT_SLOTS, []), *([note] if note else [])]


def validate(plan_path: Path, config: PipelineConfig) -> dict[str, Any]:
    """Measure an assembled character in Blender and record the verdicts in its plan.

    The plan becomes "validated" only when every check passed. Otherwise it
    stays "assembled" and the plan says which checks need review or failed.
    """
    plan_path = plan_path.expanduser().resolve()
    if not plan_path.is_file():
        raise UsageError(f"Plan not found: {plan_path}")
    result = read_json(plan_path)
    if not isinstance(result, dict) or result.get("status") not in ("assembled", "validated"):
        raise UsageError(f"Only an assembled plan can be validated: {plan_path}")
    output = plan_path.parent / result["output"]["path"]
    if not output.is_file():
        raise UsageError(f"Assembled file not found: {output}")
    if sha256_file(output) != result["output"]["sha256"]:
        raise UsageError(f"Assembled file changed since it was assembled: {output}")
    blender = find_blender(config.blender.executable)

    tear_limits = config.deformation.model_dump()
    limits = {**config.validation.model_dump(), **tear_limits}
    result_path = plan_path.parent / ".validation-result.json"
    review_dir = plan_path.parent / REVIEW_DIR
    shutil.rmtree(review_dir, ignore_errors=True)  # an earlier run's files are not this one's
    review_file = review_dir / "pose_deformation.blend"
    crossing_file = review_dir / "intersections.blend"
    seam_review_file = review_dir / "seams.blend"
    script_args = ["--result", str(result_path), "--bend-degrees", repr(limits["bend_degrees"]),
                   "--review-file", str(review_file),
                   "--intersection-review-file", str(crossing_file),
                   "--seam-review-file", str(seam_review_file),
                   "--edge-stretch-limit", repr(limits["max_pose_edge_stretch"]),
                   "--tear-limits", json.dumps(tear_limits),
                   "--weld-tolerance", repr(config.inspection.weld_tolerance),
                   "--fit", json.dumps(garments_and_body(result["parts"],
                                                         config.conversion.distance_marks))]
    attachments = {part["part_id"]: part["attachment"]
                   for part in result.get("assembly", {}).get("parts", [])
                   if part.get("attachment")}
    if attachments:
        script_args += ["--anchored", json.dumps({name: attachment["bone"] for name, attachment
                                                  in attachments.items()})]
    # Without the file, or with one that is not the one assembly wrote, open edges
    # are compared by count only and reviewed.
    seams = result.get("assembly", {}).get("seam_baseline")
    if seams:
        seam_file = plan_path.parent / seams["path"]
        if seam_file.is_file() and sha256_file(seam_file) == seams["sha256"]:
            script_args += ["--seam-baseline", str(seam_file)]
    is_blend = output.suffix.lower() == ".blend"
    try:
        try:
            run_blender_script(
                blender, script_path("blender_validate.py"),
                script_args if is_blend else ["--input", str(output), *script_args],
                startup_file=output if is_blend else None,
                timeout_seconds=config.blender.timeout_seconds,
                **blender_log(plan_path.parent, "validate", config, blender),
            )
        finally:
            note_log(result, plan_path.parent, "validate")
        measured = read_json(result_path)
    finally:
        result_path.unlink(missing_ok=True)
    if sha256_file(output) != result["output"]["sha256"]:
        raise BlenderRunError(f"The assembled file changed while it was validated: {output}")

    # A plan assembled before baselines were recorded has none: every crossing is then
    # reviewed as it was. Kept pairs are looked up now, not when it was assembled: one
    # whose approval was withdrawn since no longer counts.
    baselines, on_record = None, {}
    if "intersection_baselines" in result.get("assembly", {}):
        baselines = {(entry["a"], entry["b"]): entry
                     for entry in result["assembly"]["intersection_baselines"]}
        on_record = kept_pairs(pairs_folder(plan_path, config.output_root), result, baselines)
        baselines |= on_record
    verdict = evaluate_assembly(
        measured,
        expected_parts=[entry["part_id"] for entry in result["parts"]],
        target_fingerprints=(result.get("target_skeleton_fingerprint"),
                             result.get("target_bind_pose_fingerprint")),
        target_rest_matrices=result.get("target_rest_matrices"),
        part_geometry={part["part_id"]: part["source_geometry"]
                       for part in result.get("assembly", {}).get("parts", [])
                       if part.get("source_geometry")},
        intersection_baselines=baselines,
        limits=limits, attachments=attachments,
        deform_bones_only=config.export.deform_bones_only,
    )
    kept = {key: result["validation"][key] for key in
            ("shared_skeleton", "categories", "category_findings", "pose_profiles")
            if key in result.get("validation", {})}
    storage = judge_storage(measured.get("pose"), measured.get("compound_poses"))
    # Checks made at assembly time count too: a plan is validated only if all passed.
    earlier = [kept.get(key, "not_run") for key in ("shared_skeleton", "categories",
                                                    "pose_profiles")]
    # Judged again from the plan: an assembly from before the check has no result, and the
    # slots are those of the configuration in use now.
    garments = judge_slots(result["parts"], config.assembly.garment_slots)
    if garments["findings"]:
        verdict["findings"][GARMENT_SLOTS] = garments["findings"]
    all_passed = (verdict["overall"] == garments["result"] == "passed"
                  and all(value == "passed" for value in earlier))
    result["validation"] = {
        **kept,
        **verdict["results"],
        GARMENT_SLOTS: garments["result"],
        "garment_slot_parts": garments["parts"],
        "findings": verdict["findings"],
        "engine_notes": engine_notes(
            measured["meshes"], measured.get("skeleton"),
            storage_measured=storage["largest_distance_cm"] is not None) + storage_note(storage),
        # No check depends on it: it is a setting of the import, not a fault of the mesh.
        "unreal_import": storage,
        "seam_origins": verdict["seam_origins"],
        "intersection_origins": verdict["intersection_origins"],
        "approved_pairs": rested_on(verdict["intersection_origins"], on_record),
        "review_files": [
            {"file": f"{REVIEW_DIR}/{path.name}", "sha256": sha256_file(path),
             "check": check, "description": description}
            for path, check, description in (
                (review_file, "pose_deformation",
                 "The mesh that tears most, in the pose that tears it, "
                 "coloured by edge change (attribute edge_change)."),
                (crossing_file, "intersections",
                 "The parts that cut into each other, at rest; the faces that cross "
                 "another part are red (attribute intersection)."),
                (seam_review_file, "seams",
                 "The meshes whose open edges are not all plainly the asset's own; the "
                 "ends of open edges are blue where the asset as it was given has the "
                 "edge, yellow where it does not or that is not known, red where the "
                 "edge ends at a fold (attribute open_edges)."),
            ) if path.is_file()],
        "limits": verdict["limits"],
        "result": "passed" if all_passed else (
            "failed" if verdict["overall"] == "failed" else "needs_review"),
        "validated_at": now(),
        "blender_version": measured["blender"]["version"],
        "bones_tested": (measured.get("pose") or {}).get("bones_tested", 0),
        "measurements": {
            "meshes": measured["meshes"],
            "pose": measured.get("pose"),
            # Several bones posed at once, and left against right: recorded, not judged.
            "compound_poses": measured.get("compound_poses"),
            "weight_symmetry": measured.get("weight_symmetry"),
            "intersections": measured.get("intersections", []),
            # How far the garments lie from the body: recorded, not judged.
            "fit": measured.get("fit"),
            **({"attachments": measured.get("attachments")} if attachments else {}),
            # Without the bone names: the skeleton profile has them.
            "skeleton": {key: value for key, value in (measured.get("skeleton") or {}).items()
                         if key != "bones"} or None,
        },
    }
    result["status"] = "validated" if all_passed else "assembled"
    result["tool"] = {"name": "modularcharacter", "version": __version__}
    write_json(plan_path, result)
    return result


def load_customization(
    result: dict[str, Any], names: dict[str, Any], roots: list[Path]
) -> dict[str, Any] | None:
    """Combine the deformation profiles found for the assets of a plan's parts."""
    by_id = {entry["part_id"]: entry for entry in result["parts"]}
    parts = [{
        "part_id": part["part_id"],
        "source_asset_id": by_id[part["part_id"]].get("source_asset_id"),
        "file_sha256": (by_id[part["part_id"]].get("file") or {}).get("sha256"),
        "mesh_name": part["mesh_name"],
        "file": part["file"],
    } for part in names["parts"]]
    profiles = {}
    for asset in sorted({part["source_asset_id"] for part in parts if part["source_asset_id"]}):
        for root in roots:
            path = root / DEFORMATION_PROFILE_NAME
            if root.name == asset and path.is_file():
                profiles[asset] = read_json(path)
                break
    try:
        return combine_profiles(profiles, parts, result.get("target_skeleton_profile_id"))
    except ValueError as error:
        raise UsageError(str(error)) from error


def body_reconstruction_export_gate(plan_path: Path, plan: dict[str, Any]) -> list[str]:
    """Apply the body-region approval gate when a plan explicitly carries its evidence.

    Contract: plan.body_reconstruction contains workspace, report, asset_id,
    four artifact paths and their pinned hashes. Paths are relative to the plan
    folder unless absolute; the report asset must occur in plan.parts.
    """
    waiting, closed = body_reconstruction_open_items(plan_path, plan)
    if waiting or closed:
        raise UsageError("Body reconstruction approval gate: " + "; ".join(closed + waiting) + ".")
    return []


def body_reconstruction_open_items(plan_path: Path, plan: Any) -> tuple[list[str], list[str]]:
    """What the body evidence a plan carries still lacks for an export: what a person can
    approve and has not, and what nobody can. Both empty when the plan carries none.
    Raises when the evidence is not what the plan was bound to."""
    if not isinstance(plan, dict) or plan.get("body_reconstruction") is None:
        return [], []
    return body_region_open_items(*body_reconstruction_evidence(plan_path, plan))


def body_reconstruction_evidence(plan_path: Path, plan: dict[str, Any]
                                 ) -> tuple[Path, dict[str, Any], dict[str, Path]]:
    """The workspace, the report and the four files a plan is bound to, unchanged since."""
    binding = plan["body_reconstruction"]
    if not isinstance(binding, dict) or not isinstance(binding.get("artifacts"), dict):
        raise UsageError("Plan body_reconstruction must name workspace and artifact paths.")
    if not binding.get("workspace") or not binding.get("report"):
        raise UsageError("Plan body_reconstruction must name workspace and report.")
    root = plan_path.parent

    def resolved(value: Any) -> Path:
        try:
            path = Path(value).expanduser()
            return path.resolve() if path.is_absolute() else (root / path).resolve()
        except (TypeError, ValueError, OSError) as error:
            raise UsageError("Plan body_reconstruction contains an invalid artifact path.") from error

    report_path = resolved(binding["report"])
    artifact_paths = {key: resolved(value) for key, value in binding["artifacts"].items()}
    if artifact_paths.get("report") != report_path:
        raise UsageError("Plan body_reconstruction report must match artifacts.report.")
    if set(artifact_paths) != {"report", "source_mesh", "candidate_mesh", "topology"}:
        raise UsageError("Plan body_reconstruction must bind report, source_mesh, candidate_mesh and topology.")
    expected_hashes = binding.get("hashes")
    if not isinstance(expected_hashes, dict) or set(expected_hashes) != set(artifact_paths):
        raise UsageError("Plan body_reconstruction must pin hashes for all four artifacts.")
    try:
        current_hashes = current_artifact_hashes(artifact_paths)
    except ApprovalError as error:
        raise UsageError(f"Body reconstruction artifacts are unavailable: {error}") from error
    if current_hashes != expected_hashes:
        raise UsageError("Body reconstruction artifacts changed after this run was planned; run it again.")
    if not report_path.is_file():
        raise UsageError(f"Body reconstruction report is missing: {report_path}")
    try:
        report = read_json(report_path)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise UsageError(f"Body reconstruction report cannot be read: {report_path}") from error
    if not isinstance(report, dict) or report.get("schema_version") != "1.1":
        raise UsageError("Body reconstruction export requires a schema 1.1 report.")
    source = report.get("source")
    if not isinstance(source, dict):
        raise UsageError("Body reconstruction report source must be an object.")
    asset_id = source.get("asset_id")
    if binding.get("asset_id") != asset_id:
        raise UsageError("Body reconstruction binding asset_id does not match its report.")
    planned_assets = {part.get("source_asset_id") for part in plan.get("parts", [])
                      if isinstance(part, dict)}
    if asset_id not in planned_assets:
        raise UsageError("Body reconstruction report asset is not among the planned source assets.")
    return resolved(binding["workspace"]), report, artifact_paths


def applied_body_candidate(plan_path: Path, plan: dict[str, Any]) -> dict[str, Any] | None:
    """What the export manifest says of the body candidate a plan is bound to; None for a
    plan without one. Refuses an assembly that does not hold the candidate."""
    if plan.get("body_reconstruction") is None:
        return None
    hashes = plan["body_reconstruction"]["hashes"]
    holding = [part for part in (plan.get("assembly") or {}).get("parts", [])
               if part.get("body_candidate")]
    if len(holding) != 1 or any(holding[0]["body_candidate"].get(f"{label}_sha256")
                                != hashes[label] for label in ("source_mesh", "candidate_mesh")):
        raise UsageError("The assembled file does not hold the body candidate this plan is "
                         "bound to; assemble the plan again.")
    standing = standing_body_region_approvals(*body_reconstruction_evidence(plan_path, plan))
    return {"part_id": holding[0]["part_id"], **holding[0]["body_candidate"],
            "approvals": [{key: approval.get(key) for key in (
                "approval_id", "region_id", "reviewer", "approved_at", "kind")}
                for _, approval in sorted(standing.items())]}


def export(
    plan_path: Path, config: PipelineConfig, name: str | None,
    workspaces: list[Path] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Export an assembled character as FBX files and a review GLB, with a manifest.

    Files are written to a staging directory, checked, and only then moved to
    `export/` beside the plan. A plan that is not validated is refused unless a
    person approved every check that validation sent to review, or
    export.require_validated is off; the manifest says which it was.
    """
    plan_path = plan_path.expanduser().resolve()
    if not plan_path.is_file():
        raise UsageError(f"Plan not found: {plan_path}")
    result = read_json(plan_path)
    body_reconstruction_export_gate(plan_path, result)
    status = result.get("status") if isinstance(result, dict) else None
    if status not in ("assembled", "validated"):
        raise UsageError(f"Only an assembled plan can be exported: {plan_path}")
    validated = status == "validated"
    # A validation that needs review counts when a person approved every check that
    # does; the plan stays "assembled" and the export names the approvals.
    reviews: list[dict[str, Any]] = []
    if not validated and result["validation"].get("result") == "needs_review":
        standing = validation_approvals(plan_path, result)
        waiting, closed = open_reviews(result["validation"], standing)
        if not waiting and not closed:
            reviews = [standing[check] for check in sorted(standing)]
        elif config.export.require_validated:
            raise UsageError(
                f"Plan {result['assembly_id']} is not validated: "
                + "; ".join(
                    ([", ".join(waiting) + " need review and no approval of them stands "
                      "(`approve <plan> --subject validation --check <check>`)"]
                     if waiting else [])
                    + ([", ".join(closed) + " did not pass and cannot be approved"]
                       if closed else []))
                + ". Or pass --allow-unvalidated to export it marked as not validated.")
    if not validated and not reviews and config.export.require_validated:
        raise UsageError(
            f"Plan {result['assembly_id']} is not validated (validation "
            f"{result['validation'].get('result', 'not run')}). Run `validate`, or pass "
            "--allow-unvalidated to export it marked as not validated."
        )
    # Which bones are written is a setting of the export, so it can differ from the one
    # validation judged by, and a plan validated before this check existed has none.
    if validated or reviews:
        measured = result["validation"].get("measurements") or {}
        engine, said = evaluate_engine_import(
            measured.get("meshes", []), measured.get("skeleton"),
            deform_bones_only=config.export.deform_bones_only)
        if engine != "passed" and said != (
                result["validation"].get("findings") or {}).get("engine_import"):
            if config.export.require_validated:
                raise UsageError(
                    f"Validation did not judge what this export writes: {' '.join(said)} Run "
                    "`validate` again with the same configuration, or pass "
                    "--allow-unvalidated to export it marked as not validated.")
            validated, reviews = False, []
        if lapsed := lapsed_pairs(pairs_folder(plan_path, config.output_root), result):
            if config.export.require_validated:
                raise UsageError(
                    "Validation rested on crossings a person had approved, and that approval "
                    f"no longer stands: {', '.join(lapsed)}. Run `validate` again, or pass "
                    "--allow-unvalidated to export it marked as not validated.")
            validated, reviews = False, []
    body_candidate = applied_body_candidate(plan_path, result)
    assembled = plan_path.parent / result["output"]["path"]
    if not assembled.is_file() or sha256_file(assembled) != result["output"]["sha256"]:
        raise UsageError(f"Assembled file is missing or changed: {assembled}")
    try:
        names = export_plan(name or "Character_" + result["assembly_id"][-8:], result["parts"])
    except ValueError as error:
        raise UsageError(str(error)) from error
    roots = [path.expanduser().resolve() for path in workspaces or []]
    output_root = config.output_root.expanduser().resolve()
    if output_root.is_dir():
        roots += sorted(path for path in output_root.iterdir() if path.is_dir())
    customization = load_customization(result, names, roots)
    anchored = {entry["part_id"]: {"bone": entry["anchor"]["bone"],
                                   "local_transform": entry["local_transform"]}
                for entry in result["parts"] if entry.get("attachment_anchor") == BONE_ANCHOR}
    blender = find_blender(config.blender.executable)

    directory = plan_path.parent
    staging = directory / ".export-staging"
    target = directory / EXPORT_DIR
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(target, ignore_errors=True)  # an earlier export does not describe this run
    shutil.rmtree(directory / CUSTOMIZED_DIR, ignore_errors=True)  # nor do previews of it
    result.pop("export", None)
    settings = {"deform_bones_only": config.export.deform_bones_only,
                "mesh_smooth_type": config.export.mesh_smooth_type}
    job_path, result_path = directory / ".export-job.json", directory / ".export-result.json"
    parts_job = [{**part, "anchor_bone": anchored.get(part["part_id"], {}).get("bone")}
                 for part in names["parts"]]
    write_json(job_path, {**names, "parts": parts_job, "output_dir": str(staging), "fbx": settings,
                          "weld_tolerance": config.inspection.weld_tolerance})
    script_args = ["--job", str(job_path), "--result", str(result_path)]
    is_blend = assembled.suffix.lower() == ".blend"
    try:
        try:
            run_blender_script(
                blender, script_path("blender_export.py"),
                script_args if is_blend else ["--input", str(assembled), *script_args],
                startup_file=assembled if is_blend else None,
                timeout_seconds=config.blender.timeout_seconds,
                **blender_log(directory, "export", config, blender),
            )
        finally:
            note_log(result, directory, "export")
        done = read_json(result_path)
        for file_name, found in done["files"].items():
            problems = list(found["problems"]) + skeleton_problems(
                found, target_structural=result.get("target_skeleton_fingerprint"),
                target_bind_pose=result.get("target_bind_pose_fingerprint"),
                target_rest_matrices=result.get("target_rest_matrices"))
            if problems:
                raise ValueError(f"{file_name}: " + "; ".join(problems))
        lost = missing_morph_targets(customization, done["files"], names["combined"])
        if lost:
            raise ValueError("; ".join(lost))
        textures = done.get("textures", [])
        produced = sorted(path.name for path in staging.iterdir())
        expected_names = [*done["files"], names["review"], *(["textures"] if textures else [])]
        if produced != sorted(expected_names):
            raise ValueError(f"unexpected export files: {produced}")
        if textures and sorted(f"textures/{path.name}" for path in
                               (staging / "textures").iterdir()) != sorted(
                                   texture["file"] for texture in textures):
            raise ValueError("unexpected texture files")
    except (BlenderRunError, OSError, ValueError, KeyError) as error:
        shutil.rmtree(staging, ignore_errors=True)
        write_json(plan_path, result)
        raise BlenderRunError(f"Export failed, nothing was kept: {error}") from error
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
    staging.replace(target)

    by_id = {entry["part_id"]: entry for entry in result["parts"]}
    manifest = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "assembly_id": result["assembly_id"],
        "name": names["name"],
        "exported_at": now(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "blender_version": done["blender"]["version"],
        "validated": validated,
        "validation_result": result["validation"].get("result", "not_run"),
        "compatibility_policy_version": result["compatibility_policy_version"],
        "experimental_override": bool(result.get("policy", {}).get("experimental_override")),
        # Reviews a person approved, without which a part would not have been planned.
        "approvals_used": list({approval["approval_id"]: {
            **{key: approval.get(key) for key in
               ("approval_id", "subject", "reviewer", "approved_at")},
            # A plan from before kinds were recorded does not say.
            "kind": approval.get("kind") or UNRECORDED_KIND}
            for entry in result["parts"] for approval in entry.get("approvals") or []}.values()),
        # Parts whose skin weights were taken from another body, from what and by what.
        "conversions": [{"part_id": entry["part_id"], **entry["conversion"]}
                        for entry in result["parts"] if entry.get("conversion")],
        "skeleton": {
            "skeleton_profile_id": result["target_skeleton_profile_id"],
            "fingerprint_version": result.get("target_fingerprint_version"),
            "skeleton_fingerprint": result.get("target_skeleton_fingerprint"),
            "bind_pose_fingerprint": result.get("target_bind_pose_fingerprint"),
            "armature_name": names["armature"],
            "bone_count": done["files"][names["combined"]]["bone_count"],
        },
        "source": {"path": f"../{assembled.name}", "sha256": result["output"]["sha256"]},
        "combined": {"file": names["combined"],
                     "sha256": sha256_file(target / names["combined"])},
        "review": {"file": names["review"], "sha256": sha256_file(target / names["review"])},
        "parts": [
            {
                "part_id": part["part_id"],
                "source_asset_id": by_id[part["part_id"]].get("source_asset_id"),
                "category": by_id[part["part_id"]]["category"],
                "subcategory": by_id[part["part_id"]].get("subcategory"),
                "pose_profile_id": by_id[part["part_id"]].get("pose_profile_id"),
                # The bone a person attached a rigid part to, and where in the scene.
                "anchor": anchored.get(part["part_id"]),
                "mesh_name": part["mesh_name"],
                # Whose skin weights the mesh has: its author's, ones taken from another
                # body, or the one bone an anchor names.
                "skinning": ("anchor" if part["part_id"] in anchored else
                             "transferred" if by_id[part["part_id"]].get("conversion")
                             else "author"),
                "file": part["file"],
                "sha256": sha256_file(target / part["file"]),
                **{key: done["files"][part["file"]]["meshes"][part["mesh_name"]][key]
                   for key in ("vertex_count", "polygon_count", "materials",
                               "max_bone_influences", "vertices_over_8_bone_influences",
                               "small_weight_count", "bone_influence_counts")},
            }
            for part in names["parts"]
        ],
        "fbx_settings": {**settings, "add_leaf_bones": False, "bake_anim": False,
                         "object_types": ["ARMATURE", "MESH"],
                         # blender_export.py: without_bind_poses
                         "bind_pose_list": False,
                         "options": fbx_options(
                             deform_bones_only=settings["deform_bones_only"],
                             mesh_smooth_type=settings["mesh_smooth_type"])},
        "textures": [{**texture, "sha256": sha256_file(target / texture["file"])}
                     for texture in textures],
        "materials": done["materials"],
        # How to import the files into Unreal; its answer is null where the plan was not
        # validated since this is measured.
        "unreal_import": result["validation"].get("unreal_import") or judge_storage(None, None),
        "customization": customization,
        # The part whose vertices were moved to an approved body candidate, or null.
        "body_candidate": body_candidate,
        # Checks validation sent to review that a person approved; without them the
        # plan would not have been exported.
        "validation_approvals": [
            {**{key: approval.get(key) for key in
                ("approval_id", "check", "reviewer", "approved_at", "kind")},
             "accepted": list(approval.get("accepted") or [])}
            for approval in reviews],
        # Crossings of parts of different assets that nobody was asked about, because a
        # person had approved them in an earlier assembly and asked to keep them.
        "approved_pairs": [
            {**{key: entry[key] for key in ("a", "b", "pair_id", "assembly_id")},
             **{key: entry["approval"].get(key) for key in
                ("approval_id", "reviewer", "approved_at", "kind")}}
            for entry in result["validation"].get("approved_pairs") or []]
        if validated or reviews else [],
        "warnings": [] if validated else [
            "Validation sent " + ", ".join(approval["check"] for approval in reviews)
            + " to review, and a person approved: the plan is not validated by the "
            "checks alone."] if reviews else [
            "Exported from a plan that is not validated. Not a production export."],
    }
    manifest["warnings"] += sorted({
        f"{file_name} does not connect {lost['file']} to material {lost['material']} "
        f"({lost['inputs']}); FBX did not carry that link. The texture file is exported."
        for file_name, found in done["files"].items()
        for lost in found.get("unreferenced_textures", [])})
    manifest["warnings"] += [transferred_sentence(entry["part_id"], entry)
                             for entry in manifest["conversions"]]
    manifest["warnings"] += result["validation"].get("engine_notes", [])
    manifest["warnings"] += [
        warning + (" Not a production export." if "development" in warning else "")
        for warning in approval_kind_warnings(
            [approval["kind"] for approval in manifest["approvals_used"]]
            + [approval["kind"] for approval in manifest["validation_approvals"]]
            + [pair["kind"] for pair in manifest["approved_pairs"]]
            + [approval["kind"] for approval in (body_candidate or {}).get("approvals", [])])]
    if customization and customization["status"] == "needs_review":
        manifest["warnings"].append(
            "A deformation profile needs review: a parameter has more than one shape key "
            "for the same part and direction, or a generated parameter was not reviewed.")
    write_json(target / EXPORT_MANIFEST_NAME, manifest)
    result["export"] = {
        "manifest": f"{EXPORT_DIR}/{EXPORT_MANIFEST_NAME}",
        "sha256": sha256_file(target / EXPORT_MANIFEST_NAME),
        "validated": validated,
        "validation_approvals": [approval["approval_id"] for approval in reviews],
    }
    write_json(plan_path, result)
    return manifest, target


def customize(
    plan_path: Path, config: PipelineConfig, preset_path: Path | None,
    assignments: list[str] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Apply parameter values to an exported character; write a preset and a preview.

    The exported files are not changed. The preset holds the values; the preview
    is the changed shape as plain meshes, measured against the unchanged character.
    """
    plan_path = plan_path.expanduser().resolve()
    if not plan_path.is_file():
        raise UsageError(f"Plan not found: {plan_path}")
    plan_record = read_json(plan_path)
    exported = plan_record.get("export") if isinstance(plan_record, dict) else None
    if not exported:
        raise UsageError(f"Plan has no export; run `export` first: {plan_path}")
    directory = plan_path.parent
    manifest_path = directory / exported["manifest"]
    if not manifest_path.is_file() or sha256_file(manifest_path) != exported["sha256"]:
        raise UsageError(f"Export manifest is missing or changed: {manifest_path}")
    manifest = read_json(manifest_path)
    customization = manifest.get("customization")
    if not customization:
        raise UsageError(
            "The export has no customization parameters. Run `parameters` on the source "
            "workspaces, then `export` again.")
    review = manifest_path.parent / manifest["review"]["file"]
    if not review.is_file() or sha256_file(review) != manifest["review"]["sha256"]:
        raise UsageError(f"Exported review file is missing or changed: {review}")

    requested: dict[str, Any] = {}
    if preset_path is not None:
        preset_path = preset_path.expanduser().resolve()
        if not preset_path.is_file():
            raise UsageError(f"Preset not found: {preset_path}")
        loaded = read_json(preset_path)
        if not isinstance(loaded, dict) or not isinstance(loaded.get("values"), dict):
            raise UsageError(f"Not a preset (no values): {preset_path}")
        requested.update(loaded["values"])
        requested.update(loaded.get("asset_values") or {})
    for assignment in assignments or []:
        name, separator, text = assignment.partition("=")
        try:
            requested[name.strip()] = float(text)
        except ValueError:
            separator = ""
        if not separator or not name.strip():
            raise UsageError(f"Expected NAME=NUMBER, got {assignment!r}")
    try:
        resolved = resolve_values(customization, requested)
    except ValueError as error:
        raise UsageError(str(error)) from error
    todo = operations(customization, resolved)
    identity = preset_id(manifest["assembly_id"], customization["catalog"]["fingerprint"],
                         resolved)
    blender = find_blender(config.blender.executable)

    target = directory / CUSTOMIZED_DIR / identity
    staging = directory / CUSTOMIZED_DIR / (".staging-" + identity)
    shutil.rmtree(staging, ignore_errors=True)
    shutil.rmtree(target, ignore_errors=True)
    staging.mkdir(parents=True)
    job_path, result_path = staging / "job.json", staging / "measured.json"
    write_json(job_path, {**todo, "preview": str(staging / "preview.glb")})
    try:
        run_blender_script(
            blender, script_path("blender_customize.py"),
            ["--input", str(review), "--job", str(job_path), "--result", str(result_path)],
            timeout_seconds=config.blender.timeout_seconds,
            **blender_log(directory, "customize", config, blender),
        )
        measured = read_json(result_path)
        verdict, checks, findings = judge_preview(
            measured, max_edge_stretch=config.customization.preview_max_edge_stretch,
            source_status=customization["status"], validated=bool(manifest["validated"]),
        )
        if verdict == "failed":
            raise ValueError("; ".join(findings))
        if sha256_file(review) != manifest["review"]["sha256"]:
            raise ValueError("the exported review file changed while it was read")
    except (BlenderRunError, OSError, ValueError, KeyError) as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise BlenderRunError(f"Customization failed, nothing was kept: {error}") from error
    job_path.unlink()
    result_path.unlink()

    stamp = {"created_at": now(), "tool": {"name": "modularcharacter", "version": __version__}}
    write_json(staging / "preset.json", {
        "schema_version": PRESET_SCHEMA_VERSION,
        "preset_id": identity,
        "assembly_id": manifest["assembly_id"],
        "character_name": manifest["name"],
        "catalog": customization["catalog"],
        "values": resolved["values"],
        "asset_values": resolved["asset_values"],
        **stamp,
    })
    result = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "preset_id": identity,
        "assembly_id": manifest["assembly_id"],
        "export_manifest_sha256": exported["sha256"],
        "source": {"file": f"../../{EXPORT_DIR}/{review.name}",
                   "sha256": manifest["review"]["sha256"]},
        "requested": {name: float(value) for name, value in sorted(requested.items())},
        "ignored": resolved["ignored"],
        "clamped": resolved["clamped"],
        "operations": todo,
        "measurements": {"meshes": measured["meshes"],
                         "intersections": measured["intersections"]},
        "limits": {"max_edge_stretch": config.customization.preview_max_edge_stretch},
        "checks": checks,
        "result": verdict,
        "findings": findings,
        "preview": {"file": "preview.glb", "sha256": sha256_file(staging / "preview.glb"),
                    "kind": "static_meshes"},
        "blender_version": measured["blender"]["version"],
        **stamp,
    }
    write_json(staging / "result.json", result)
    staging.replace(target)
    return result, target


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter", description="Character part extraction pipeline."
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    def add_common(command: argparse.ArgumentParser) -> None:
        command.add_argument("input", type=Path, help="FBX, OBJ, GLB, glTF or .blend file")
        command.add_argument("--config", type=Path, help="YAML configuration file")
        command.add_argument("--output-root", type=Path, help="override output_root")
        command.add_argument("--blender", type=Path, help="override blender.executable")
        add_json(command)

    def add_json(command: argparse.ArgumentParser) -> None:
        command.add_argument("--json", action="store_true",
                             help="print one JSON object that says how the command ended, "
                                  "for a program, in place of the sentences (docs/RUN.md)")

    add_common(commands.add_parser("inspect", help="write an inspection report"))
    extract = commands.add_parser("extract", help="extract parts into separate files")
    add_common(extract)
    extract.add_argument("--mode", choices=["objects", "materials"], help="override the mode")
    extract.add_argument("--keep-unchanged", action="store_true",
                         help="do not extract again what was extracted before from the same "
                              "file with the same settings and is unchanged since, as `run` "
                              "does: extracting again ends the approvals of those files")

    add_common(commands.add_parser(
        "pose", help="classify the asset's pose and write its pose profile"
    ))

    planner = commands.add_parser(
        "plan", help="check extracted parts against a target skeleton and write an assembly plan"
    )
    planner.add_argument("workspaces", type=Path, nargs="+", metavar="workspace",
                         help="job workspace whose parts to check")
    planner.add_argument("--target", type=Path, required=True,
                         help="skeleton profile JSON, or a job workspace with one skeleton")
    planner.add_argument("--config", type=Path, help="YAML configuration file")
    planner.add_argument("--output-root", type=Path, help="override output_root")
    planner.add_argument("--output", type=Path, help="where to write the plan")
    planner.add_argument("--part", action="append", metavar="PART_ID",
                         help="check only this part; may be given several times")
    planner.add_argument("--anchors", type=Path, metavar="FILE",
                         help="JSON file that says which bone each part without skin weights is "
                              "attached to, and where (docs/ASSEMBLY.md)")
    planner.add_argument("--mapping", type=Path, action="append", default=[], metavar="FILE",
                         help="mapping file of a garment's bones (`convert --mapping`), to be "
                              "told which garments can be converted; it lets nothing pass and "
                              "may be given several times")
    planner.add_argument("--allow-unknown-pose", action="store_true",
                         help="do not reject parts for lacking a pose profile")
    planner.add_argument("--require-pose-profile", action="store_true",
                         help="require a pose profile of every part whatever the "
                              "configuration says, as `run` does; not together with "
                              "--allow-unknown-pose")
    planner.add_argument("--keep-assembled", action="store_true",
                         help="leave a plan as it is that was already assembled from the same "
                              "parts with the same decisions and whose assembled file is "
                              "unchanged, as `run` does: approvals of its validation are of "
                              "that file")
    add_json(planner)

    approver = commands.add_parser(
        "approve", help="record a person's approval of a result that needs review")
    approver.add_argument("workspace", type=Path,
                          help="job workspace of the asset; for --subject validation the "
                               "assembly plan or its folder")
    approver.add_argument("--subject", required=True, choices=(*SUBJECTS, "validation"),
                          help="what was reviewed: the pose profile, the segmentation, "
                               "the conversion of a garment, or a check that validation sent to review")
    approver.add_argument("--check", choices=APPROVABLE_CHECKS,
                          help="with --subject validation: the check that was reviewed")
    approver.add_argument("--reviewer", help="who reviewed it")
    approver.add_argument(
        "--kind", choices=KINDS, default="human",
        help="who stands behind it: a person who looked (human, the default), a tool or "
             "agent a person let decide (delegated), or a stand-in entered while developing "
             "or testing (development). Recorded as given, not verified")
    approver.add_argument(
        "--reviewed", type=Path, nargs="+", default=[], metavar="PICTURE",
        help="the pictures that were looked at; their hashes are recorded")
    approver.add_argument("--note", help="what was looked at and why it may pass")
    approver.add_argument("--withdraw", action="store_true",
                          help="withdraw the approval of that subject, and end the pairs that "
                               "were kept with it")
    approver.add_argument("--keep-pairs", action="store_true",
                          help="with --check intersections: keep the approved crossings of "
                               "parts of different assets, so that another assembly of the "
                               "same files on the same skeleton is not asked about them "
                               "unless they are larger there")
    approver.add_argument("--config", type=Path, help="YAML configuration file")
    approver.add_argument("--output-root", type=Path, help="override output_root")
    mapper = commands.add_parser(
        "parameters",
        help="map the shape keys of extracted parts to customization parameters",
    )
    mapper.add_argument("workspace", type=Path, help="job workspace with extracted parts")
    mapper.add_argument("--config", type=Path, help="YAML configuration file")
    mapper.add_argument("--output-root", type=Path, help="override output_root")
    mapper.add_argument("--blender", type=Path, help="override blender.executable")
    mapper.add_argument("--bone-parameters", action="store_true",
                        help="also generate bone-driven body parameters (needs Blender)")

    assembler = commands.add_parser(
        "assemble", help="assemble the parts of a planned assembly plan on their skeleton"
    )
    assembler.add_argument("plan", type=Path, help="assembly-plan.json written by `plan`")
    assembler.add_argument("--workspace", type=Path, action="append", default=[],
                           help="job workspace holding planned parts, if not under output_root")
    assembler.add_argument("--config", type=Path, help="YAML configuration file")
    assembler.add_argument("--output-root", type=Path, help="override output_root")
    assembler.add_argument("--blender", type=Path, help="override blender.executable")
    assembler.add_argument("--format", choices=["glb", "fbx", "blend"],
                           help="override assembly.export_format")
    assembler.add_argument("--keep-assembled", action="store_true",
                           help="do not assemble again a plan that is assembled and whose "
                                "file is the one it describes, as `run` does")
    add_json(assembler)

    validator = commands.add_parser(
        "validate", help="check an assembled character and record the results in its plan"
    )
    validator.add_argument("plan", type=Path, help="assembly-plan.json of an assembled plan")
    validator.add_argument("--config", type=Path, help="YAML configuration file")
    validator.add_argument("--output-root", type=Path, help="override output_root")
    validator.add_argument("--blender", type=Path, help="override blender.executable")
    validator.add_argument("--review-pictures", action="store_true",
                           help="when checks need review, draw the assembled character and "
                                "what each check marks into review/validation beside the "
                                "plan, as `run` draws them into its folder")
    add_json(validator)

    customizer = commands.add_parser(
        "customize",
        help="apply parameter values to an exported character and write a preview",
    )
    customizer.add_argument("plan", type=Path, help="assembly-plan.json of an exported plan")
    customizer.add_argument("--preset", type=Path, help="preset JSON with values to apply")
    customizer.add_argument("--set", action="append", default=[], metavar="NAME=NUMBER",
                            dest="assignments", help="set one parameter; may be repeated")
    customizer.add_argument("--config", type=Path, help="YAML configuration file")
    customizer.add_argument("--output-root", type=Path, help="override output_root")
    customizer.add_argument("--blender", type=Path, help="override blender.executable")

    exporter = commands.add_parser(
        "export", help="export a validated assembly as FBX files for Unreal and a review GLB"
    )
    exporter.add_argument("plan", type=Path, help="assembly-plan.json of a validated plan")
    exporter.add_argument("--name", help="character name used in file and mesh names")
    exporter.add_argument("--workspace", type=Path, action="append", default=[],
                          help="job workspace with a deformation profile, if not under "
                               "output_root")
    exporter.add_argument("--allow-unvalidated", action="store_true",
                          help="export a plan whose validation did not pass, marked as such")
    exporter.add_argument("--require-validated", action="store_true",
                          help="refuse a plan that is not validated and has checks without "
                               "a standing approval, whatever the configuration says, as "
                               "`run` does; not together with --allow-unvalidated")
    exporter.add_argument("--config", type=Path, help="YAML configuration file")
    exporter.add_argument("--output-root", type=Path, help="override output_root")
    exporter.add_argument("--blender", type=Path, help="override blender.executable")
    add_json(exporter)
    return parser


STEP_FACTS = ("result", "kept", "workspace", "asset_id", "source_file", "converted_from",
              "part_count", "plan", "assembly_id", "output", "export", "validated",
              "validation_approvals", "pictures")


def step_result(command: str, code: int, facts: dict[str, Any]) -> dict[str, Any]:
    """What a single step prints with `--json`: one object that tells a program how
    the command ended, which the exit code alone does not (1 is both a plan the
    gate rejected and a Blender that failed).

    `status` is `completed` (exit 0), `stopped` when the command did its work and
    the result is not one that passes (a rejected plan, a validation that needs
    review or failed; exit 1), `failed` when the work could not be done (Blender
    failed, a record changed meanwhile; exit 1) and `error` when it could not be
    carried out as given (exit 2; `reason` `bad_input` or `blender_not_found`).
    `result` is the word of the record the step wrote: the pose profile's status
    for `extract` and `pose`, the plan's status for `plan` and `assemble`, the
    validation's result for `validate`. `kept` says that nothing was done again
    because what was there still stands. Nothing here is decided: the fields are
    what the command printed as sentences."""
    failure = facts.get("failure")
    return {"step_version": STEP_VERSION, "command": command,
            "status": ("error" if code == 2 else "failed") if failure
            else "completed" if code == 0 else "stopped",
            "reason": failure[0] if failure else None,
            "message": failure[1] if failure else None,
            **{name: facts.get(name) for name in STEP_FACTS}}


def assembled_already(plan_path: Path, config: PipelineConfig
                      ) -> tuple[dict[str, Any], Path] | None:
    """The plan and its assembled file when the plan is assembled, in the format
    asked for, and the file is still the one the plan describes; None otherwise."""
    plan_path = plan_path.expanduser().resolve()
    try:
        earlier = read_json(plan_path) if plan_path.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(earlier, dict) or earlier.get("status") not in ("assembled", "validated"):
        return None
    made = earlier.get("output") or {}
    file = plan_path.parent / str(made.get("path"))
    if (made.get("format") != config.assembly.export_format or not file.is_file()
            or sha256_file(file) != made.get("sha256")):
        return None
    return earlier, file


def main(argv: list[str] | None = None) -> int:
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    if effective_argv[:1] == ["body-review"]:
        from modularcharacter.body_review_cli import main as body_review_main
        return body_review_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-candidate"]:
        from modularcharacter.body_prior_candidate_cli import main as body_prior_candidate_main
        return body_prior_candidate_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-register"]:
        from modularcharacter.body_prior_register_cli import main as body_prior_register_main
        return body_prior_register_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-transfer"]:
        from modularcharacter.body_prior_transfer_cli import main as body_prior_transfer_main
        return body_prior_transfer_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-validate"]:
        from modularcharacter.body_prior_mesh_validation_cli import main as body_prior_mesh_validation_main
        return body_prior_mesh_validation_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-seam"]:
        from modularcharacter.body_prior_seam_cli import main as body_prior_seam_main
        return body_prior_seam_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-reconstruct"]:
        from modularcharacter.body_prior_reconstruction_cli import main as body_prior_reconstruction_main
        return body_prior_reconstruction_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-edge-split"]:
        from modularcharacter.body_prior_edge_split_cli import main as body_prior_edge_split_main
        return body_prior_edge_split_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-boundary"]:
        from modularcharacter.body_prior_boundary_cli import main as body_prior_boundary_main
        return body_prior_boundary_main(effective_argv[1:])
    if effective_argv[:1] == ["body-prior-correspond"]:
        from modularcharacter.body_prior_correspondence_cli import main as body_prior_correspondence_main
        return body_prior_correspondence_main(effective_argv[1:])
    if effective_argv[:1] == ["body-fit"]:
        from modularcharacter.body_fit_cli import main as body_fit_main
        return body_fit_main(effective_argv[1:])
    if effective_argv[:1] == ["body-template"]:
        from modularcharacter.body_template_cli import main as body_template_main
        return body_template_main(effective_argv[1:])
    if effective_argv[:1] == ["material"]:
        from modularcharacter.material_cli import main as material_main
        return material_main(effective_argv[1:])
    if effective_argv[:1] == ["face"]:
        from modularcharacter.face_cli import main as face_main
        return face_main(effective_argv[1:])
    if effective_argv[:1] == ["texture-contamination"]:
        from modularcharacter.contamination_cli import main as contamination_main
        return contamination_main(effective_argv[1:])
    if effective_argv[:1] == ["segment-score"]:
        from modularcharacter.segment_score_cli import main as score_main
        return score_main(effective_argv[1:])
    if effective_argv[:1] in (["reviews"], ["decide"]):
        from modularcharacter.review_cli import main as review_main
        return review_main(effective_argv)
    if effective_argv[:1] == ["versions"]:
        from modularcharacter.review_cli import versions_main
        return versions_main(effective_argv[1:])
    if effective_argv[:1] == ["run"]:
        from modularcharacter.run_cli import main as run_main
        return run_main(effective_argv[1:])
    if effective_argv[:1] == ["resume"]:
        from modularcharacter.run_cli import resume_main
        return resume_main(effective_argv[1:])
    if effective_argv[:1] == ["stop"]:
        from modularcharacter.run_cli import stop_main
        return stop_main(effective_argv[1:])
    if effective_argv[:1] == ["convert"]:
        from modularcharacter.convert_cli import main as convert_main
        return convert_main(effective_argv[1:])
    if effective_argv[:1] == ["segment"]:
        from modularcharacter.segment_cli import main as segment_main
        return segment_main(effective_argv[1:])
    args = build_parser().parse_args(argv)
    facts: dict[str, Any] = {}
    if not getattr(args, "json", False):
        return carry_out(args, facts)
    # The one thing on standard output is the object; the sentences go to standard error.
    printed = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        code = carry_out(args, facts)
    print(json.dumps(step_result(args.command, code, facts), indent=2, ensure_ascii=False),
          file=printed)
    return code


def carry_out(args: argparse.Namespace, facts: dict[str, Any]) -> int:
    """Do what a command line asks for and print what came of it: the exit code.
    `facts` is given what `--json` prints of it."""
    try:
        config = load_config(args.config)
        if args.output_root:
            config.output_root = args.output_root
        if getattr(args, "blender", None):
            config.blender.executable = args.blender
        if getattr(args, "mode", None):
            config.extraction.mode = args.mode
        if args.command == "plan":
            if args.allow_unknown_pose and args.require_pose_profile:
                raise UsageError("--require-pose-profile and --allow-unknown-pose contradict "
                                 "each other.")
            if args.allow_unknown_pose:
                config.compatibility.require_pose_profile = False
            if args.require_pose_profile:
                config.compatibility.require_pose_profile = True
            result, path = plan(args.workspaces, args.target, config, args.output, args.part,
                                args.anchors, keep_assembled=args.keep_assembled,
                                mapping_files=args.mapping)
            kept = result["status"] in ("assembled", "validated")
            facts.update(plan=str(path), assembly_id=result["assembly_id"],
                         result=result["status"], kept=kept)
            summary = result["summary"]
            if not config.compatibility.require_pose_profile:
                print("EXPERIMENTAL: pose profiles were not required. This plan is for "
                      "diagnostics, not a production assembly.")
            print(f"Assembly plan {result['assembly_id']}: {result['status']}, "
                  f"{summary['accepted']} of {summary['part_count']} parts accepted.")
            for entry in result["parts"]:
                if not entry["accepted"]:
                    print(f"  rejected {entry['part_id']} ({entry['compatibility_class']}): "
                          + ", ".join(entry["reason_codes"]))
                    if told := difference_text(entry):
                        print(f"    {told}")
                    if "conversion_required" in entry["reason_codes"]:
                        print(f"    {REASONS['conversion_required']}")
                if entry["attachment_anchor"] == BONE_ANCHOR:
                    print(f"  {entry['part_id']}: attached to {entry['anchor']['bone']} by the "
                          "anchor file")
                if entry["conversion"]:
                    print("  " + transferred_sentence(entry["part_id"], entry["conversion"]))
                for approval in entry["approvals"]:
                    print(f"  {entry['part_id']}: {approval['subject']} approved by "
                          f"{approval['reviewer']} ({approval['approval_id']}, "
                          f"{approval['kind']})")
            if kept:
                print("  assembled before from the same parts with the same decisions and "
                      "unchanged since; the plan was left as it is.")
            print(f"Plan: {path}")
            return 0 if result["status"] == "planned" or kept else 1
        if args.command == "approve":
            if not args.withdraw and not (args.reviewer or "").strip():
                raise UsageError("Say who reviewed it with --reviewer.")
            if (args.subject == "validation") != bool(args.check):
                raise UsageError("--check goes with --subject validation, and that needs it.")
            if args.keep_pairs and (args.withdraw or args.check != PAIR_CHECK):
                raise UsageError(f"--keep-pairs goes with an approval of --check {PAIR_CHECK}.")
            pairs: list[Path] = []
            if args.subject == "validation":
                approval, path, pairs = approve_validation(
                    args.workspace, args.check, args.reviewer, args.note, args.withdraw,
                    args.kind, args.reviewed, keep=args.keep_pairs)
            else:
                approval, path = approve(args.workspace, args.subject, args.reviewer,
                                         args.note, args.withdraw, args.kind, args.reviewed)
            subject = f"validation check {args.check}" if args.check else args.subject
            if approval is None:
                print(f"Approval of the {subject} withdrawn.")
            else:
                print(f"Approval {approval['approval_id']} ({approval['kind']}): "
                      f"{subject} approved by {approval['reviewer']}.")
                if approval["kind"] == "development":
                    print("  A development approval is no sign-off; what rests on it is "
                          "not a production result.")
                if approval["reviewed"]:
                    print("  Pictures looked at: "
                          + ", ".join(picture["name"] for picture in approval["reviewed"]))
                for item in approval["accepted"]:
                    print(f"  accepted: {item}")
                print("  It holds while these files are unchanged: "
                      + ", ".join(approval["files"]))
            for pair in pairs:
                print(f"  {'no longer kept' if approval is None else 'kept'} for other "
                      f"assemblies: {pair}")
            print(f"Approvals: {path}")
            return 0
        if args.command == "parameters":
            if args.bone_parameters:
                config.customization.bone_parameters.enabled = True
            profile, path = parameters(args.workspace, config)
            summary = profile["summary"]
            print(f"Deformation profile {profile['deformation_profile_id']}: "
                  f"{profile['status']}, {summary['supported']} of "
                  f"{summary['catalog_parameters']} catalog parameters supported, "
                  f"{summary['asset_parameters']} asset parameters.")
            for warning in profile["warnings"]:
                print(f"  warning: {warning}")
            print(f"Profile: {path}")
            return 0
        if args.command == "assemble":
            if args.format:
                config.assembly.export_format = args.format
            standing = assembled_already(args.plan, config) if args.keep_assembled else None
            result, path = standing or assemble(args.plan, config, args.workspace)
            facts.update(plan=str(args.plan.expanduser().resolve()), output=str(path),
                         assembly_id=result["assembly_id"], result=result["status"],
                         kept=standing is not None)
            if standing:
                print(f"Assembly {result['assembly_id']}: assembled before and unchanged "
                      "since, not assembled again.")
                print(f"Output: {path}")
                return 0
            if result["validation"]["pose_profiles"] != "passed":
                print("EXPERIMENTAL: assembled from a plan that did not require pose "
                      "profiles. Not a production assembly.")
            print(f"Assembly {result['assembly_id']}: {len(result['parts'])} parts on one "
                  f"skeleton, categories {result['validation']['categories']}.")
            for finding in result["validation"]["category_findings"]:
                print(f"  review: {finding}")
            for sentence in slot_sentences(result["validation"]):
                print(f"  garments: {sentence}")
            print(f"Output: {path}")
            return 0
        if args.command == "export":
            if args.allow_unvalidated and args.require_validated:
                raise UsageError("--require-validated and --allow-unvalidated contradict "
                                 "each other.")
            if args.allow_unvalidated:
                config.export.require_validated = False
            if args.require_validated:
                config.export.require_validated = True
            manifest, path = export(args.plan, config, args.name, args.workspace)
            facts.update(plan=str(args.plan.expanduser().resolve()), export=str(path),
                         assembly_id=manifest.get("assembly_id"), result="exported",
                         validated=manifest["validated"],
                         validation_approvals=[approval["check"] for approval
                                               in manifest["validation_approvals"]])
            if manifest["validation_approvals"]:
                print("Validated with approvals: the checks alone did not pass the plan; what "
                      "they sent to review was approved, as listed here.")
            elif not manifest["validated"]:
                print("NOT VALIDATED: exported from a plan whose validation did not pass. "
                      "Not a production export.")
            for entry in manifest["conversions"]:
                print(transferred_sentence(entry["part_id"], entry))
            for approval in manifest["approvals_used"]:
                print(f"Rests on an approval: {approval['subject']} approved by "
                      f"{approval['reviewer']} ({approval['approval_id']}, {approval['kind']}).")
            for approval in manifest["validation_approvals"]:
                print(f"Rests on an approval: {approval['check']} of validation approved by "
                      f"{approval['reviewer']} ({approval['approval_id']}, {approval['kind']}).")
            for pair in manifest["approved_pairs"]:
                print(f"Rests on an approval: {pair['a']} and {pair['b']} cross as approved by "
                      f"{pair['reviewer']} in {pair['assembly_id']} ({pair['approval_id']}, "
                      f"{pair['kind']}).")
            if any(approval["kind"] == "development" for approval in
                   (*manifest["approvals_used"], *manifest["validation_approvals"],
                    *manifest["approved_pairs"])):
                print("DEVELOPMENT APPROVAL: nobody signed off. Not a production export.")
            print(f"Exported {manifest['name']}: {len(manifest['parts'])} part files, "
                  f"{manifest['combined']['file']}, {manifest['review']['file']}.")
            custom = manifest["customization"]
            if custom:
                supported = [entry["parameter_id"] for entry in custom["parameters"]
                             if entry["status"] == "supported"]
                print(f"Customization {custom['status']}: {len(supported)} catalog parameters, "
                      f"{len(custom['asset_parameters'])} asset parameters.")
            print(f"Export: {path}")
            return 0
        if args.command == "customize":
            result, path = customize(args.plan, config, args.preset, args.assignments)
            print(f"Preset {result['preset_id']}: {result['result']}, "
                  f"{len(result['operations']['morph_targets'])} morph targets, "
                  f"{len(result['operations']['bones'])} bones moved.")
            for entry in result["ignored"]:
                print(f"  ignored {entry['name']}: {entry['reason']}")
            for entry in result["clamped"]:
                print(f"  clamped {entry['name']}: {entry['requested']:g} -> "
                      f"{entry['applied']:g}")
            for finding in result["findings"]:
                print(f"  review: {finding}")
            print(f"Preview: {path / 'preview.glb'}")
            return 0 if result["result"] == "passed" else 1
        if args.command == "validate":
            result = validate(args.plan, config)
            checks = result["validation"]
            print(f"Assembly {result['assembly_id']}: validation {checks['result']}.")
            for check, found in checks["findings"].items():
                for finding in found:
                    print(f"  {checks[check]} {check}: {finding}")
            if note := (checks.get("garment_slot_parts") or {}).get("note"):
                print(f"  garments: {note}")
            for pair in checks.get("approved_pairs", []):
                print(f"  {pair['a']} and {pair['b']} cross as {pair['approval']['reviewer']} "
                      f"approved in {pair['assembly_id']} ({pair['pair_id']}, "
                      f"{pair['approval']['kind']})")
            for check in ("categories", "pose_profiles"):
                if checks.get(check) != "passed":
                    print(f"  {checks.get(check, 'not_run')} {check}")
            plan_path = args.plan.expanduser().resolve()
            for review in checks.get("review_files", []):
                print(f"  to look at ({review['check']}): {plan_path.parent / review['file']}")
            pictures: list[Path] = []
            # As `run` draws them: only while a check waits for a person or cannot be
            # approved. Once every one is approved the pictures a person named stay.
            if args.review_pictures and checks["result"] == "needs_review" and any(
                    open_reviews(checks, validation_approvals(plan_path, result))):
                from modularcharacter.run_cli import validation_pictures
                pictures = validation_pictures({"plan": plan_path, "run_dir": plan_path.parent},
                                               result, config)
                print(f"  pictures: {pictures[0].parent} "
                      f"({', '.join(picture.name for picture in pictures)})" if pictures else
                      "  pictures of what is to be reviewed could not be drawn by this Blender.")
            facts.update(plan=str(plan_path), assembly_id=result["assembly_id"],
                         result=checks["result"],
                         pictures=[picture.name for picture in pictures])
            return 0 if result["status"] == "validated" else 1
        job = Job(args.input, config)
        source_job = job
        before = None
        if args.command == "extract" and args.keep_unchanged:
            from modularcharacter.run_cli import extracted_before
            before = extracted_before(job)
        if before is not None:
            # Extracting again would write the same parts under new dates, and end
            # every approval a person gave for the files as they are.
            workspace, manifest = before
            derived = workspace != job.workspace
            pose = manifest["stages"].get("pose_normalization", {})
            count = manifest["stages"]["extraction"]["part_count"]
            facts.update(
                workspace=str(workspace), asset_id=manifest["asset_id"], kept=True,
                result=pose.get("result"), part_count=count,
                source_file=str(job.workspace / DERIVED_DIR / f"{manifest['asset_id']}.blend"
                                if derived else job.source),
                converted_from=str(job.source) if derived else None)
            print(f"Asset {manifest['asset_id']}: {count} parts, pose "
                  f"{pose.get('result_pose')} ({pose.get('result')}); extracted before with "
                  "the same settings and unchanged since, not extracted again.")
            print(f"Workspace: {workspace}")
            return 0
        if args.command == "pose":
            job, profile = job.normalize_pose()
            print(f"Asset {source_job.asset_id}: rig {profile['rig_status']}, pose "
                  f"{profile['source_pose']}, profile {profile['status']}.")
            if job is not source_job:
                print(f"Converted to {profile['result_pose']}: derived asset {job.asset_id}.")
            for reason in profile["validation"]["reasons"]:
                print(f"  {reason}")
        elif args.command == "inspect":
            report = job.inspect()
            print(f"Asset {job.asset_id}: {report['scene']['mesh_count']} meshes, "
                  f"{len(report['warnings'])} warnings.")
        else:
            job, records = job.extract()
            warned = sum(1 for record in records if record["warnings"])
            if job is not source_job:
                done = ("given bones for its cloth" if job.pose_profile["source_pose"]
                        == TARGET_POSE else "converted to A-pose")
                print(f"Asset {source_job.asset_id} was {done}; parts were extracted from "
                      f"the derived asset.")
            print(f"Asset {job.asset_id}: {len(records)} parts, {warned} with warnings.")
            print(f"Pose: {job.pose['label']}, profile {job.pose['status']}.")
        conversion_review = source_job.workspace / REVIEW_DIR / "pose_conversion.blend"
        if args.command != "inspect" and conversion_review.is_file():
            print(f"  to look at (pose conversion): {conversion_review}")
        print(f"Workspace: {job.workspace}")
        facts.update(workspace=str(job.workspace), asset_id=job.asset_id, kept=False)
        if args.command == "extract":
            facts.update(result=job.pose["status"], part_count=len(records),
                         source_file=str(job.source),
                         converted_from=str(job.converted_from) if job.converted_from
                         else None)
        elif args.command == "pose":
            facts.update(result=profile["status"])
    except BlenderNotFoundError as error:
        facts["failure"] = ("blender_not_found", str(error))
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (ConfigError, UsageError, FileNotFoundError, json.JSONDecodeError) as error:
        facts["failure"] = ("bad_input", str(error))
        print(f"error: {error}", file=sys.stderr)
        return 2
    except ChangedSinceRead as error:
        facts["failure"] = ("conflict", str(error))
        print(f"error: {error}", file=sys.stderr)
        return 1
    except BlenderRunError as error:
        facts["failure"] = ("blender_failed", str(error))
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
