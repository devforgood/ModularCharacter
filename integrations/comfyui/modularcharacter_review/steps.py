"""The pipeline's single steps for the nodes: `extract`, `segment`, `plan`,
`assemble`, `validate`, `export`, and two commands that only measure
(`texture-contamination inspect`, `face diagnose`).

A step node passes on a reference, as the run nodes do (`pipeline.py`):

- A workspace reference names one asset workspace under an output root (root
  number and asset ID) and carries the hash of its `manifest.json` as it was,
  and which parts a plan is to be made of: those `extract` wrote, or those
  `segment --separate` cut.
- A plan reference names one assembly plan under an output root (root number
  and assembly ID) and carries the hash of `assembly-plan.json` as it was, with
  the plan's status and where it stands with a person.

Every function that is given one asks Core again (`reviews --workspace`,
`reviews --plan`) and refuses a reference whose manifest or plan is no longer
the file it was made of: it is stale, and what it said may no longer be so.
What it gives back is a new reference.

Nothing here approves, and nothing here lets a result through. Whether a part
is accepted, whether a plan may be assembled and whether it may be exported are
Core's own commands' to say, given without the two options that relax them:
`plan` is always given `--require-pose-profile` and `export`
`--require-validated`, which hold whatever a configuration file says. What Core
did before and what still stands is not done again (`--keep-unchanged`,
`--keep-assembled`), because doing it again ends the approvals of those files.

Which files may be touched is as in `pipeline.py`: inputs only under an input
root, outputs only under an output root named by its number. Standard library
only. No import of ComfyUI or `modularcharacter`.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import pipeline, service
from .pipeline import Host, Long, run_long
from .service import Problem
from .settings import Settings

WORKSPACE_KIND, PLAN_KIND = "modularcharacter.workspace", "modularcharacter.plan"
# Which parts of a workspace a plan is made of.
PARTS_FROM = ("extraction", "segmentation")
SEGMENTATION_DIR = "segmentation"
# How `segment` is asked for each kind of label file, and how its report names
# the file: as `run` asks (Core's `run_cli.SEGMENT_OPTIONS`; a test holds the two
# together). Words are for local models: only shells the masks agree on get a
# label, and the rest stay unknown for a person.
LABEL_OPTIONS = {
    "labels": ("file", ("--labels",), ()),
    "shell-labels": ("shells", ("--shell-labels",), ()),
    "words": ("text", ("--sam2-text",),
              ("--unmasked-label", "unknown", "--shell-vote", "--shell-unit", "raw")),
}
ANCHOR_EXTENSIONS = (".json",)
# Where the commands that only measure write: apart from the asset workspaces,
# so that nothing an approval rests on is near.
ANALYSIS_DIR = "analysis"
# The commands that only measure: Core's command, the folder and the report it
# writes under `<output root>/analysis/<asset ID>/`, and whether it takes labels.
ANALYSES = {
    "contamination": (("texture-contamination", "inspect"),
                      "texture-contamination/texture-contamination.json", True),
    "face": (("face", "diagnose"), "face/face-regions.json", False),
}
FACE_DIAGNOSIS = "face-diagnosis.json"
ANALYSIS_SECONDS = 3600


# --- references ----------------------------------------------------------------------------

def _listed(settings: Settings, index: Any, identity: Any, kind: str, runner: service.Runner
            ) -> tuple[Path, dict[str, Any]]:
    """The folder of a workspace or a plan and what Core lists of it now."""
    folder = service.locate_item(settings, index, identity, kind)
    listing = service.reviews(settings, folder, runner, kind=kind)
    if not isinstance(listing.get(kind), dict):
        raise Problem("core_unavailable", f"ModularCharacter did not describe the {kind} "
                      f"{folder.name}.", 502)
    return folder, listing


def _waiting(listing: dict[str, Any]) -> int:
    return sum(1 for request in listing["requests"]
               if request.get("state") == "review_required")


def open_shells(listing: dict[str, Any]) -> int:
    """How many shells of a workspace's segmentation a vote of local models left
    without a label. Parts with a share nobody named are not planned."""
    shells = ((listing.get("workspace") or {}).get("segmentation") or {}).get("shells") or {}
    try:
        return max(0, int(shells.get("count") or 0) - int(shells.get("decided") or 0))
    except (TypeError, ValueError):
        return 0


def workspace_reference(settings: Settings, index: Any, asset_id: Any,
                        parts_from: str = "extraction",
                        runner: service.Runner = service.run_core
                        ) -> tuple[dict[str, Any], dict[str, Any]]:
    """The reference to an asset workspace as it is now, and Core's listing."""
    if parts_from not in PARTS_FROM:
        raise Problem("bad_reference", "The reference does not say which parts it means.", 400)
    folder, listing = _listed(settings, index, asset_id, "workspace", runner)
    found = listing["workspace"]
    segmentation = found.get("segmentation") or None
    reference = {
        "kind": WORKSPACE_KIND, "version": pipeline.REFERENCE_VERSION,
        "output_root": int(index), "asset_id": folder.name,
        "manifest_sha256": found.get("manifest_sha256"), "parts_from": parts_from,
        "state": listing["state"], "waiting": _waiting(listing),
        "source_sha256": (found.get("source") or {}).get("sha256"),
        "derived_from": (found.get("derived_from") or {}).get("asset_id"),
        "pose": (found.get("pose") or {}).get("status"),
        "part_count": (found.get("extraction") or {}).get("part_count"),
        "segmentation": {"status": segmentation.get("status"),
                         "parts": len(segmentation.get("parts") or []),
                         "open_shells": open_shells(listing)} if segmentation else None}
    return reference, listing


def plan_reference(settings: Settings, index: Any, assembly_id: Any,
                   runner: service.Runner = service.run_core
                   ) -> tuple[dict[str, Any], dict[str, Any]]:
    """The reference to an assembly plan as it is now, and Core's listing."""
    folder, listing = _listed(settings, index, assembly_id, "plan", runner)
    found = listing["plan"]
    reference = {
        "kind": PLAN_KIND, "version": pipeline.REFERENCE_VERSION,
        "output_root": int(index), "assembly_id": folder.name,
        "plan_sha256": found.get("sha256"), "status": found.get("status"),
        "state": listing["state"], "waiting": _waiting(listing),
        "validation": (listing.get("validation") or {}).get("result"),
        "assets": list(found.get("assets") or []),
        "exported": bool(found.get("export"))}
    return reference, listing


def current_workspace(settings: Settings, reference: Any,
                      runner: service.Runner = service.run_core
                      ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A workspace reference as the workspace is now, and Core's listing; refused
    as stale when the manifest is no longer the one the reference was made of."""
    reference = pipeline._checked(reference, WORKSPACE_KIND, {
        "output_root": int, "asset_id": str, "manifest_sha256": str, "parts_from": str})
    try:
        current, listing = workspace_reference(settings, reference["output_root"],
                                               reference["asset_id"], reference["parts_from"],
                                               runner)
    except Problem as problem:
        if problem.reason == "not_found":
            raise Problem("stale_reference", f"The workspace {reference['asset_id']} is no "
                          "longer there.", 409) from problem
        raise
    if current["manifest_sha256"] != reference["manifest_sha256"]:
        raise Problem("stale_reference", f"The workspace {reference['asset_id']} is not what "
                      "this reference was made of: it was extracted or segmented again "
                      "since.", 409)
    return current, listing


def current_plan(settings: Settings, reference: Any,
                 runner: service.Runner = service.run_core
                 ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A plan reference as the plan is now, and Core's listing; refused as stale
    when the plan is no longer the file the reference was made of."""
    reference = pipeline._checked(reference, PLAN_KIND, {
        "output_root": int, "assembly_id": str, "plan_sha256": str})
    try:
        current, listing = plan_reference(settings, reference["output_root"],
                                          reference["assembly_id"], runner)
    except Problem as problem:
        if problem.reason == "not_found":
            raise Problem("stale_reference", f"The plan {reference['assembly_id']} is no "
                          "longer there.", 409) from problem
        raise
    if current["plan_sha256"] != reference["plan_sha256"]:
        raise Problem("stale_reference", f"The plan {reference['assembly_id']} is not the "
                      "file this reference was made of: it was planned, assembled, validated "
                      "or exported again since.", 409)
    return current, listing


def current(settings: Settings, reference: Any, runner: service.Runner = service.run_core
            ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A workspace or plan reference as it is now, whichever it is."""
    if isinstance(reference, dict) and reference.get("kind") == PLAN_KIND:
        return current_plan(settings, reference, runner)
    return current_workspace(settings, reference, runner)


def strict(listing: dict[str, Any]) -> bool:
    """Whether a plan was made with a Pose Profile required of every part."""
    policy = (listing.get("plan") or {}).get("policy") or {}
    return policy.get("require_pose_profile") is True and not policy.get("experimental_override")


def passes(listing: dict[str, Any]) -> tuple[bool, str | None]:
    """Whether a workspace or a plan by itself asks nothing more of a person, and
    a word for why not. It does when Core gives it the state `approved` or
    `clear` and every request listed is approved; a plan besides only when the
    gate accepted its parts with a Pose Profile required, and a workspace only
    when no shell of its segmentation is left without a label. Nothing is
    approved here, and nothing else lets one through."""
    if listing.get("state") not in service.STEP_PASSED or any(
            request.get("state") != "approved" for request in listing["requests"]):
        return False, "requests"
    if listing.get("scope") == "plan":
        if not strict(listing):
            return False, "policy"
        if (listing["plan"].get("status")) not in ("planned", "assembled", "validated"):
            return False, "plan_again"
    elif open_shells(listing):
        return False, "shells"
    return True, None


# --- giving Core one step ------------------------------------------------------------------

def _step(settings: Settings, arguments: Sequence[str], host: Host | None, long: Long
          ) -> dict[str, Any]:
    """Give Core one step with `--json`, wait for it, and read what it says. A
    step that did its work comes back, whether or not its result passes
    (`completed`, `stopped`); one that could not is a `Problem` that says why."""
    host = host or Host()
    host.progress(0, 1)
    code, out, err = long(service.core_command(settings, arguments), settings,
                          settings.run_timeout_seconds, host, None)
    result = service.answer_of(code, out, err)
    status, message = result.get("status"), str(result.get("message") or "")
    if "step_version" not in result or status not in ("completed", "stopped", "failed",
                                                      "error"):
        raise Problem("core_outdated", f"ModularCharacter did not say how `{arguments[0]}` "
                      "ended (`--json` of the single steps needs a pipeline that has it).", 502)
    if status == "error":
        if result.get("reason") == "blender_not_found":
            raise Problem("blender_not_found", message, 503)
        raise Problem("step_refused", f"`{arguments[0]}` was not carried out: {message}", 400)
    if status == "failed":
        raise Problem("step_failed", f"`{arguments[0]}` could not do its work "
                      f"({result.get('reason')}): {message[:2000]}", 502)
    host.progress(1, 1)
    return result


def _under(root: Path, said: Any, *between: str) -> str:
    """The ID of the folder Core said it wrote, when that is `<root>/<between>/<ID>`."""
    try:
        found = Path(str(said)).resolve()
    except (OSError, RuntimeError) as error:
        raise Problem("core_unavailable", f"{said} cannot be read: {error}", 502) from error
    if not said or found.parent != root.joinpath(*between):
        raise Problem("core_unavailable", f"ModularCharacter wrote to {said}, which is not "
                      "where a step writes under this output root.", 502)
    return found.name


def _config(settings: Settings, config_file: Any) -> list[str]:
    if isinstance(config_file, str) and config_file.strip():
        _, config = pipeline.input_file(settings, config_file, pipeline.CONFIG_EXTENSIONS,
                                        "configuration file")
        return [f"--config={config}"]
    return []


def extract(settings: Settings, source: Any, output_root: Any, *, mode: Any = None,
            config_file: Any = None, host: Host | None = None, long: Long = run_long,
            runner: service.Runner = service.run_core
            ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Core's `extract` for a source: the workspace reference, what the command
    said and Core's listing of the workspace.

    `extract` classifies the pose, converts a copy where turning the arms is
    enough, and writes the parts. What was extracted before from the same file
    with the same settings and is unchanged is not extracted again. The
    workspace is the one the parts are in: the converted copy's when the pose
    was converted. A pose that needs review is no error: the reference says so,
    and Core's gate rejects those parts until a person approved."""
    file = pipeline.source_file(settings, source)
    root = service.root_of(settings, output_root)
    arguments = ["extract", str(file), "--json", "--keep-unchanged", f"--output-root={root}"]
    if mode not in (None, "", *pipeline.MODES):
        raise Problem("bad_input", f"`mode` must be one of {', '.join(pipeline.MODES)}.", 400)
    if mode:
        arguments.append(f"--mode={mode}")
    arguments += _config(settings, config_file)
    result = _step(settings, arguments, host, long)
    reference, listing = workspace_reference(
        settings, int(output_root), _under(root, result.get("workspace")), "extraction", runner)
    return reference, result, listing


def _label_options(settings: Settings, kind: Any, labels_file: Any
                   ) -> tuple[str, Path, list[str]]:
    if kind not in LABEL_OPTIONS:
        raise Problem("bad_input", "The kind of the label file must be one of "
                      f"{', '.join(LABEL_OPTIONS)}.", 400)
    _, labels = pipeline.input_file(settings, labels_file, pipeline.LABEL_EXTENSIONS,
                                    "label file")
    recorded_as, option, more = LABEL_OPTIONS[kind]
    options = [*option, str(labels), *more]
    if kind == "shell-labels":
        # The file says what a shell is in it; `segment` assumes welded ones.
        try:
            unit = json.loads(labels.read_text(encoding="utf-8")).get("unit")
        except (OSError, ValueError, AttributeError):
            unit = None                  # `segment` will say what is wrong with the file
        if unit in ("raw", "welded"):
            options += ["--shell-unit", unit]
    return recorded_as, labels, options


def segment(settings: Settings, source: Any, workspace: Any, kind: Any, labels_file: Any, *,
            host: Host | None = None, long: Long = run_long,
            runner: service.Runner = service.run_core
            ) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Core's `segment --separate` in the workspace `extract` made for a source:
    the workspace reference with its parts from the segmentation, Core's
    listing, and whether anything was started.

    The file given to `segment` is the one `extract` worked on: the source, or
    the copy a pose conversion made of it under the output root. A segmentation
    of the same file by the same labels whose parts are still the files it
    wrote is not made again. One that needs review is no error. `segment` has
    no `--json`: what it left is read through Core's listing of the workspace."""
    before, listing = current_workspace(settings, workspace, runner)
    file = pipeline.source_file(settings, source)
    sha256 = source["sha256"]
    root = settings.output_roots[before["output_root"]]
    folder = service.locate_item(settings, before["output_root"], before["asset_id"],
                                 "workspace")
    found, more = listing["workspace"], []
    if (found.get("source") or {}).get("sha256") != sha256:
        derived, copy = found.get("derived_from") or {}, found.get("derived_file")
        if derived.get("sha256") != sha256 or not copy:
            raise Problem("bad_input", f"The workspace {before['asset_id']} is not of the "
                          f"file {source.get('file_name')}.", 400)
        try:
            worked = Path(copy).resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise Problem("stale_reference", f"{copy} is no longer there.", 409) from error
        if root not in worked.parents:
            raise Problem("core_unavailable", f"{worked} is not under the output root.", 502)
        more, file = [f"--converted-from={file}"], worked
    recorded_as, labels, options = _label_options(settings, kind, labels_file)
    earlier = found.get("segmentation") or {}
    if earlier.get("stands") and earlier.get("source_sha256") == pipeline.sha256_of(file) \
            and (earlier.get("label_kind"), earlier.get("labels_sha256")) == (
                recorded_as, pipeline.sha256_of(labels)):
        # Segmenting again would write the same parts anew, and end an approval of them.
        reference, listing = workspace_reference(settings, before["output_root"],
                                                 before["asset_id"], "segmentation", runner)
        return reference, listing, False
    host = host or Host()
    host.progress(0, 1)
    command = service.core_command(settings, [
        "segment", str(file), f"--job-workspace={folder}", *options, *more, "--separate"])
    code, out, err = long(command, settings, settings.run_timeout_seconds, host, None)
    last = ((err or out).strip().splitlines()[-1:] or ["no output"])[0][:1000]
    if code == 2:
        raise Problem("step_refused", f"`segment` was not carried out: {last}", 400)
    reference, listing = workspace_reference(settings, before["output_root"],
                                             before["asset_id"], "segmentation", runner)
    made = listing["workspace"].get("segmentation") or {}
    if not made or made.get("report_sha256") == earlier.get("report_sha256"):
        raise Problem("step_failed", f"`segment` left no report (exit code {code}): {last}",
                      502)
    if made.get("status") == "failed" or made.get("separation") != "separated" \
            or not made.get("parts"):
        raise Problem("segment_failed", f"Segmentation {made.get('status')}, separation "
                      f"{made.get('separation')}: "
                      + ", ".join(made.get("review_reasons") or ["no parts were made"]), 422)
    host.progress(1, 1)
    return reference, listing, True


def plan(settings: Settings, workspaces: Sequence[Any], *, anchors_file: Any = None,
         host: Host | None = None, long: Long = run_long,
         runner: service.Runner = service.run_core) -> tuple[dict[str, Any], dict[str, Any]]:
    """Core's `plan` over the parts of one or several workspaces: the plan
    reference and Core's listing of the plan.

    The target skeleton is the first workspace's, as `run` takes it. The gate is
    Core's, with a Pose Profile required of every part whatever a configuration
    says; this command is given no configuration file. A plan the gate rejected
    only for reviews a person can answer is no error: the reference says
    `review_required`, and nothing is assembled from it. A plan that was
    assembled from the same parts with the same decisions is left as it is."""
    if not workspaces:
        raise Problem("bad_input", "No workspace was given to plan.", 400)
    folders, roots = [], set()
    for given in workspaces:
        reference, listing = current_workspace(settings, given, runner)
        roots.add(reference["output_root"])
        folder = service.locate_item(settings, reference["output_root"],
                                     reference["asset_id"], "workspace")
        if reference["parts_from"] == "segmentation":
            if open_shells(listing):
                raise Problem("shells_open", f"{open_shells(listing)} shells of "
                              f"{reference['asset_id']} have no label; parts with a share "
                              "nobody named are not planned.", 409)
            folders.append((folder, folder / SEGMENTATION_DIR))
        else:
            folders.append((folder, folder))
    if len(roots) != 1:
        raise Problem("bad_input", "The workspaces of one plan lie under one output root.",
                      400)
    index = roots.pop()
    root = settings.output_roots[index]
    arguments = ["plan", *(str(parts) for _, parts in folders), f"--target={folders[0][0]}",
                 "--json", "--keep-assembled", "--require-pose-profile",
                 f"--output-root={root}"]
    if isinstance(anchors_file, str) and anchors_file.strip():
        _, anchors = pipeline.input_file(settings, anchors_file, ANCHOR_EXTENSIONS,
                                         "anchor file")
        arguments.append(f"--anchors={anchors}")
    result = _step(settings, arguments, host, long)
    try:
        said = Path(str(result.get("plan"))).resolve().parent
    except (OSError, RuntimeError) as error:
        raise Problem("core_unavailable", f"{result.get('plan')} cannot be read: {error}",
                      502) from error
    reference, listing = plan_reference(
        settings, index, _under(root, said, service.ASSEMBLIES_DIR), runner)
    if not strict(listing):
        raise Problem("policy_relaxed", f"Plan {reference['assembly_id']} was made without "
                      "requiring a Pose Profile; it is not passed on.", 409)
    if listing["state"] == "failed":
        rejected = "; ".join(f"{entry.get('part_id')}: {', '.join(entry.get('reason_codes') or [])}"
                             for entry in listing["plan"].get("rejected") or [])
        refusals = " ".join(str(request.get("refusal")) for request in listing["requests"]
                            if request.get("refusal"))
        raise Problem("plan_rejected", f"Plan {reference['assembly_id']} was rejected for "
                      f"what no review can answer: {rejected} {refusals}".strip()[:2000], 422)
    return reference, listing


def _acted(settings: Settings, reference: Any, statuses: Sequence[str], command: str,
           runner: service.Runner) -> tuple[dict[str, Any], dict[str, Any], Path, Path]:
    """A plan a step is to act on: as it is now, when it is one a node made
    (Pose Profile required) and in a status the step takes."""
    current_reference, listing = current_plan(settings, reference, runner)
    if not strict(listing):
        raise Problem("policy_relaxed", f"Plan {current_reference['assembly_id']} was made "
                      "without requiring a Pose Profile; no node acts on it.", 409)
    if current_reference["status"] not in statuses:
        raise Problem("not_ready", f"Plan {current_reference['assembly_id']} is "
                      f"{current_reference['status']} ({current_reference['state']}); "
                      f"`{command}` takes one that is {' or '.join(statuses)}.", 409)
    root = settings.output_roots[current_reference["output_root"]]
    folder = service.locate_item(settings, current_reference["output_root"],
                                 current_reference["assembly_id"], "plan")
    return current_reference, listing, root, folder / service.PLAN_NAME


def assemble(settings: Settings, reference: Any, *, config_file: Any = None,
             host: Host | None = None, long: Long = run_long,
             runner: service.Runner = service.run_core
             ) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Core's `assemble` for a planned plan: the plan reference, Core's listing,
    and whether it was assembled now. A plan that is assembled and whose file is
    the one it describes is not assembled again: approvals of its validation
    are of that file."""
    current_reference, _, root, plan_path = _acted(
        settings, reference, ("planned", "assembled", "validated"), "assemble", runner)
    result = _step(settings, ["assemble", str(plan_path), "--json", "--keep-assembled",
                              f"--output-root={root}", *_config(settings, config_file)],
                   host, long)
    after, listing = plan_reference(settings, current_reference["output_root"],
                                    current_reference["assembly_id"], runner)
    return after, listing, not result.get("kept")


def validate(settings: Settings, reference: Any, *, config_file: Any = None,
             host: Host | None = None, long: Long = run_long,
             runner: service.Runner = service.run_core
             ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Core's `validate` for an assembled plan: the plan reference, Core's
    listing with the requests of the checks that did not pass, and what the
    command said. Checks that need review are no error: the reference says
    `review_required`, the pictures a person looks at are drawn beside the
    plan, and `export` refuses the plan until every one is approved. A
    validation that failed is a `Problem`: nobody can approve it."""
    current_reference, _, root, plan_path = _acted(
        settings, reference, ("assembled", "validated"), "validate", runner)
    result = _step(settings, ["validate", str(plan_path), "--json", "--review-pictures",
                              f"--output-root={root}", *_config(settings, config_file)],
                   host, long)
    after, listing = plan_reference(settings, current_reference["output_root"],
                                    current_reference["assembly_id"], runner)
    if listing["state"] == "failed":
        failed = "; ".join(
            f"{request.get('check')} {request.get('result')}: "
            + " ".join(request.get("findings") or [str(request.get("refusal") or "")])
            for request in listing["requests"] if request.get("state") == "failed")
        raise Problem("validation_failed", f"Validation of {after['assembly_id']} "
                      f"{after['validation']}: {failed}"[:2000], 422)
    return after, listing, result


def export(settings: Settings, reference: Any, *, name: Any = None, config_file: Any = None,
           host: Host | None = None, long: Long = run_long,
           runner: service.Runner = service.run_core) -> dict[str, Any]:
    """Core's `export` for a plan: what `pipeline.export_summary` says of the
    manifest it wrote, with the plan reference as it is after.

    The gate is Core's own, given with `--require-validated`: a plan that is not
    validated is exported only when a person approved every check its
    validation sent to review, and is refused otherwise, whatever a
    configuration says. That refusal is the `Problem` `export_refused`."""
    current_reference, _, root, plan_path = _acted(
        settings, reference, ("assembled", "validated"), "export", runner)
    arguments = ["export", str(plan_path), "--json", "--require-validated",
                 f"--output-root={root}", *_config(settings, config_file)]
    name = pipeline._name(name)
    if name is not None:
        arguments.append(f"--name={name}")
    try:
        result = _step(settings, arguments, host, long)
    except Problem as problem:
        if problem.reason == "step_refused":
            raise Problem("export_refused", str(problem), 409) from problem
        raise
    after, _ = plan_reference(settings, current_reference["output_root"],
                              current_reference["assembly_id"], runner)
    try:
        folder = Path(str(result.get("export"))).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise Problem("core_unavailable", f"{result.get('export')} cannot be read: {error}",
                      502) from error
    if folder.parent != plan_path.parent:
        raise Problem("core_unavailable", f"{folder} is not the export of this plan.", 502)
    manifest = pipeline.read_json(folder / "export.json")
    summary = pipeline.export_summary(manifest, folder)
    return {"reference": after, "folder": str(folder), "summary": summary,
            "validated": summary["validated"], "manifest": manifest}


# --- the commands that only measure --------------------------------------------------------

def analysis(settings: Settings, which: str, source: Any, output_root: Any, *,
             labels_file: Any = None, host: Host | None = None, long: Long = run_long
             ) -> dict[str, Any]:
    """One of Core's commands that measure an asset and repair nothing
    (`ANALYSES`): what it printed, its status and the report it wrote.

    The report is written under `<output root>/analysis/<asset ID>/`, apart from
    the asset workspaces, and the source file is not changed. A result that
    needs review is no error: it is a suspicion for a person, and nothing in
    the pipeline goes on from it. Nothing is repaired or repainted from here."""
    command, report_name, labelled = ANALYSES[which]
    file = pipeline.source_file(settings, source)
    root = service.root_of(settings, output_root)
    arguments = [*command, str(file), f"--output-root={root / ANALYSIS_DIR}"]
    if labelled:
        _, labels = pipeline.input_file(settings, labels_file, pipeline.LABEL_EXTENSIONS,
                                        "label file")
        arguments.append(f"--labels={labels}")
    host = host or Host()
    host.progress(0, 1)
    code, out, err = long(service.core_command(settings, arguments), settings,
                          ANALYSIS_SECONDS, host, None)
    last = ((err or out).strip().splitlines()[-1:] or ["no output"])[0][:1000]
    if code not in (0, 1):
        # These commands have no `--json`: the sentence is Core's own for a Blender
        # that is not there (`adapters/blender/runner.py`).
        low = last.lower()
        reason = "blender_not_found" if "blender" in low and (
            "not found" in low or "does not point to a file" in low) else "step_refused"
        raise Problem(reason, f"`{' '.join(command)}` was not carried out: {last}",
                      503 if reason == "blender_not_found" else 400)
    folder = root / ANALYSIS_DIR / ("asset-" + source["sha256"][:16])
    path = folder / report_name
    try:
        found = path.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise Problem("step_failed", f"`{' '.join(command)}` left no report (exit code "
                      f"{code}): {last}", 502) from error
    if root not in found.parents:
        raise Problem("core_unavailable", f"{found} is not under the output root.", 502)
    report = pipeline.read_json(found)
    if not isinstance(report, dict) or (report.get("source") or {}).get("sha256") \
            != source["sha256"]:
        raise Problem("step_failed", f"{found} is not a report of this file.", 502)
    told = " ".join(line.strip() for line in out.splitlines() if line.strip())[:2000]
    if report.get("status") == "unavailable":
        raise Problem("model_missing", f"`{' '.join(command)}` has no model to ask: {told}",
                      503)
    if report.get("status") == "failed":
        raise Problem("analysis_failed", f"`{' '.join(command)}` failed: {told}", 422)
    diagnosis = None
    if which == "face" and (found.parent / FACE_DIAGNOSIS).is_file():
        diagnosis = pipeline.read_json(found.parent / FACE_DIAGNOSIS)
    host.progress(1, 1)
    return {"which": which, "status": report.get("status"),
            "review_required": report.get("review_required") is not False,
            "review_reasons": [str(reason) for reason in report.get("review_reasons") or []],
            "said": [line.rstrip() for line in out.splitlines() if line.strip()],
            "report_path": str(found), "report_sha256": pipeline.sha256_of(found),
            "report": report, "diagnosis": diagnosis}
