"""The nodes of this package. Each is a thin layer over the adapter
(`service.py`, `pipeline.py`) and holds no rule of its own.

- Review Gate passes a run on only when every review request of it is approved.
- Load Character makes a reference to an asset file under an input root.
- Asset Info shows what Core's `inspect` says of it.
- Prepare Character (run) gives Core's `run` and waits for it. A run that stops
  for review is not an error: the reference says so, and the gate stops the
  workflow.
- Continue Run gives an approved run again (`resume`) and waits for it.
- Export Info shows what a completed run exported. It exports nothing.
- View Report shows a run's stages, findings and next steps, and Validation
  Result what validation said check by check. Both only read, through Core.

The nodes that give the pipeline's single steps are in `step_nodes.py`, with a
gate of their own for what they pass on (a workspace or a plan reference).

No node approves anything, and there is none that could. Between nodes go
references (`pipeline.py`), never meshes. A file is read only under an input
root of the settings and written only under an output root; a node passes no
text of its own to Core as arguments.
"""
from __future__ import annotations

import hashlib
import json
import logging
from typing import Any

from . import pipeline, service
from .settings import Settings, load
from .texts import text

# The custom ComfyUI types of the two references. Any Python object may travel
# under a custom type name; these are plain dicts (docs/COMFYUI_EXTENSION.md).
SOURCE_TYPE, RUN_TYPE = "MODULARCHARACTER_SOURCE", "MODULARCHARACTER_RUN"
WORKSPACE_TYPE, PLAN_TYPE = "MODULARCHARACTER_WORKSPACE", "MODULARCHARACTER_PLAN"
CATEGORY = "ModularCharacter"
# What ComfyUI offers a long call (interruption, progress); `__init__.py` puts
# ComfyUI's in place of this stand-in when ComfyUI is there.
HOST: pipeline.Host = pipeline.Host()
NO_MODE, NO_LABELS = "config", "none"
LOG = logging.getLogger(__name__)


class ReviewGateClosed(Exception):
    """The run may not be passed on."""


class NodeError(Exception):
    """A node could not do what it was asked; the message is for the person."""


def problem_text(problem: service.Problem) -> str:
    known = text("node_error", problem.reason)
    if known == f"node_error.{problem.reason}":
        known = text("node_error", "unknown", reason=problem.reason)
    return f"{known}\n{problem}"


def as_json(value: Any) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


def shown(sentence: str, *result: Any) -> dict[str, Any]:
    """What a node function returns: its outputs, and a sentence for the page."""
    return {"ui": {"text": [sentence]}, "result": result}


# --- the gate ------------------------------------------------------------------------------

def check_reference(run_folder: Any = None, run: Any = None, settings: Settings | None = None,
                    runner: service.Runner = service.run_core) -> tuple[str, dict[str, Any]]:
    """The folder of the run and a reference to it as it is now, when it may be
    passed on; `ReviewGateClosed` when not, or when that cannot be found out.
    Not finding out never passes. The run is named by a reference, by its
    folder, or by both when they are the same run."""
    settings = load() if settings is None else settings
    try:
        if run is not None:
            reference, listing = pipeline.refresh(settings, run, runner)
        else:
            reference, listing = pipeline.reference_of_folder(settings, run_folder, runner)
        run_dir = service.locate(settings, reference["output_root"], reference["run_id"])
        if run is not None and isinstance(run_folder, str) and run_folder.strip() \
                and service.locate_folder(settings, run_folder) != run_dir:
            raise service.Problem("bad_input", text("node", "gate_two_runs"), 400)
    except service.Problem as problem:
        raise ReviewGateClosed(text("node", "problem", reason=problem.reason,
                                    message=str(problem))) from problem
    open_requests = [request for request in listing["requests"]
                     if request.get("state") != "approved"]
    if service.gate_passes(listing, open_requests):
        return str(run_dir), reference
    lines = [text("node", "closed", run_id=listing.get("run_id"),
                  state=text("state", str(listing.get("state"))))]
    if open_requests:
        lines.append(text("node", "open_requests", count=len(open_requests),
                          requests=_named(open_requests)))
    lines.append(text("node", "how"))
    raise ReviewGateClosed("\n".join(lines))


def check_run(run_folder: Any, settings: Settings | None = None,
              runner: service.Runner = service.run_core) -> str:
    """The folder of a run given by its folder, when it may be passed on."""
    return check_reference(run_folder, None, settings, runner)[0]


def _named(requests: list[dict[str, Any]]) -> str:
    return ", ".join(
        f"{request.get('check') or request.get('subject')} "
        f"[{text('state', str(request.get('state')))}] {request.get('request_id')}"
        for request in requests)


class ModularCharacterReviewGate:
    """ComfyUI node: a run in (its folder as text, or a run reference), the same
    run out, or an error."""

    CATEGORY = CATEGORY
    FUNCTION = "check"
    RETURN_TYPES = ("STRING", RUN_TYPE)
    RETURN_NAMES = ("run_folder", "run")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {},
                "optional": {"run_folder": ("STRING", {"default": "", "multiline": False}),
                             "run": (RUN_TYPE, {"forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        # The answer is in files that change without the input changing, so the
        # node is asked every time and never answered from ComfyUI's cache.
        return float("NaN")

    def check(self, run_folder: str = "", run: Any = None) -> tuple[str, dict[str, Any]]:
        return check_reference(run_folder, run)


# --- the nodes that start pipeline work ----------------------------------------------------

def _stopped(stop: pipeline.Interrupted) -> NodeError:
    """An interrupted execution: say what was left, then let ComfyUI's own
    interruption be raised if there is one."""
    lines = [text("node_error", "interrupted")]
    if stop.run_dir is not None:
        left = (stop.run_dir / service.MARKER_NAME).is_file()
        lines.append(text("node", "interrupted_left" if left else "interrupted_clean",
                          run_id=stop.run_dir.name))
    LOG.warning("ModularCharacter: %s", " ".join(lines))
    HOST.raise_interrupted()
    return NodeError("\n".join(lines))


def load_character(path: Any, settings: Settings | None = None) -> dict[str, Any]:
    try:
        return pipeline.source_reference(load() if settings is None else settings, path)
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem


def fingerprint(settings: Settings, *files: tuple[Any, tuple[str, ...], str]) -> str:
    """One value for `IS_CHANGED` from the content of the files a node's own
    fields name: their hashes, or why one cannot be read. Never NaN: the same
    files give the same value, a changed file another."""
    parts = []
    for given, extensions, what in files:
        if not isinstance(given, str) or not given.strip():
            parts.append("-")
            continue
        try:
            index, path = pipeline.input_file(settings, given, extensions, what)
            parts.append(f"{index}:{pipeline.sha256_of(path)}")
        except (service.Problem, OSError) as problem:
            parts.append(f"unreadable:{getattr(problem, 'reason', 'os')}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


class ModularCharacterLoadCharacter:
    """ComfyUI node: the path of an asset file in, a source reference out.
    Reads the file to hash it and changes nothing."""

    CATEGORY = CATEGORY
    FUNCTION = "load"
    RETURN_TYPES = (SOURCE_TYPE, "STRING")
    RETURN_NAMES = ("source", "sha256")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"path": ("STRING", {"default": "", "multiline": False})}}

    @classmethod
    def IS_CHANGED(cls, path: Any = "", **_: Any) -> str:
        return fingerprint(load(), (path, pipeline.ASSET_EXTENSIONS, "asset file"))

    def load(self, path: str) -> dict[str, Any]:
        reference = load_character(path)
        return shown(text("node", "load_ui", **reference), reference, reference["sha256"])


def asset_info(source: Any, output_root: Any = 0, settings: Settings | None = None,
               long: pipeline.Long = pipeline.run_long) -> dict[str, Any]:
    try:
        return pipeline.asset_info(load() if settings is None else settings, source,
                                   output_root, HOST, long)
    except pipeline.Interrupted as stop:
        raise _stopped(stop) from stop
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem


class ModularCharacterAssetInfo:
    """ComfyUI node: what Core's `inspect` says of a source."""

    CATEGORY = CATEGORY
    FUNCTION = "inspect"
    RETURN_TYPES = ("STRING", "STRING", "STRING", SOURCE_TYPE)
    RETURN_NAMES = ("summary", "report_json", "workspace", "source")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"source": (SOURCE_TYPE, {"forceInput": True}),
                             "output_root": ("INT", {"default": 0, "min": 0, "max": 63})}}

    def inspect(self, source: Any, output_root: int = 0) -> dict[str, Any]:
        info = asset_info(source, output_root)
        summary = info["summary"]
        sentence = text("node", "info_ui", asset_id=info["asset_id"],
                        warnings=len(summary["warnings"]), **summary["scene"],
                        how=text("node", "info_inspected" if info["inspected"]
                                 else "info_read"))
        return shown("\n".join([sentence, *summary["warnings"]]),
                     as_json({**summary, "report": info["report_path"],
                              "report_sha256": info["report_sha256"],
                              "inspected_now": info["inspected"]}),
                     as_json(info["report"]), info["workspace"], source)


def prepare(source: Any, output_root: Any = 0, name: Any = "", mode: Any = NO_MODE,
            segmentation: Any = NO_LABELS, segmentation_file: Any = "", config_file: Any = "",
            settings: Settings | None = None, long: pipeline.Long = pipeline.run_long,
            runner: service.Runner = service.run_core) -> dict[str, Any]:
    """Core's `run` for a source, waited for: the run reference."""
    try:
        reference, _ = pipeline.start_run(
            load() if settings is None else settings, source, output_root, name=name,
            mode=None if mode == NO_MODE else mode,
            labels_kind=None if segmentation == NO_LABELS else segmentation,
            labels_file=segmentation_file, config_file=config_file, host=HOST, long=long,
            runner=runner)
    except pipeline.Interrupted as stop:
        raise _stopped(stop) from stop
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem
    return reference


def run_sentence(key: str, reference: dict[str, Any]) -> str:
    lines = [text("node", key, run_id=reference["run_id"],
                  state=text("state", str(reference["state"])))]
    if reference["state"] != "completed":
        lines.append(text("node", "run_review"))
    return "\n".join(lines)


def run_folder_of(reference: dict[str, Any], settings: Settings | None = None) -> str:
    settings = load() if settings is None else settings
    return str(service.locate(settings, reference["output_root"], reference["run_id"]))


class ModularCharacterPrepareCharacter:
    """ComfyUI node: gives Core's `run` for a source and waits. Stops where `run`
    stops; approves nothing; exports only what `run` exports."""

    CATEGORY = CATEGORY
    FUNCTION = "run"
    RETURN_TYPES = (RUN_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("run", "state", "run_folder")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        line = {"default": "", "multiline": False}
        return {"required": {
            "source": (SOURCE_TYPE, {"forceInput": True}),
            "output_root": ("INT", {"default": 0, "min": 0, "max": 63}),
            "name": ("STRING", dict(line)),
            "mode": ([NO_MODE, *pipeline.MODES], {}),
            "segmentation": ([NO_LABELS, *pipeline.LABEL_KINDS], {}),
            "segmentation_file": ("STRING", dict(line)),
            "config_file": ("STRING", dict(line))}}

    @classmethod
    def IS_CHANGED(cls, segmentation_file: Any = "", config_file: Any = "", **_: Any) -> str:
        # The source comes over a link and is not given here; its own node answers
        # for it. This answers for the two files this node names itself.
        return fingerprint(load(), (segmentation_file, pipeline.LABEL_EXTENSIONS, "label file"),
                           (config_file, pipeline.CONFIG_EXTENSIONS, "configuration file"))

    def run(self, source: Any, output_root: int = 0, name: str = "", mode: str = NO_MODE,
            segmentation: str = NO_LABELS, segmentation_file: str = "",
            config_file: str = "") -> dict[str, Any]:
        reference = prepare(source, output_root, name, mode, segmentation, segmentation_file,
                            config_file)
        return shown(run_sentence("run_ui", reference), reference, reference["state"],
                     run_folder_of(reference))


def go_on(run: Any, settings: Settings | None = None, long: pipeline.Long = pipeline.run_long,
          runner: service.Runner = service.run_core) -> tuple[dict[str, Any], bool]:
    """Core's `resume` for an approved run, waited for: the new reference, and
    whether anything was started."""
    try:
        reference, _, started = pipeline.continue_run(
            load() if settings is None else settings, run, HOST, long, runner)
    except pipeline.Interrupted as stop:
        raise _stopped(stop) from stop
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem
    return reference, started


class ModularCharacterContinueRun:
    """ComfyUI node: gives an approved run again (`resume`) and waits. A completed
    run is passed on; any other state is an error. Approves nothing."""

    CATEGORY = CATEGORY
    FUNCTION = "go_on"
    RETURN_TYPES = (RUN_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("run", "state", "run_folder")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"run": (RUN_TYPE, {"forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        # The run comes over a link, which is not given here, and its state is in
        # files that change while the link stays the same: asked every time.
        return float("NaN")

    def go_on(self, run: Any) -> dict[str, Any]:
        reference, started = go_on(run)
        return shown(run_sentence("continue_started" if started else "continue_nothing",
                                  reference),
                     reference, reference["state"], run_folder_of(reference))


def export_info(run: Any, settings: Settings | None = None,
                runner: service.Runner = service.run_core) -> dict[str, Any]:
    try:
        return pipeline.export_info(load() if settings is None else settings, run, runner)
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem


class ModularCharacterExportInfo:
    """ComfyUI node: where a completed run's export is and what its manifest
    says. Reads; exports nothing."""

    CATEGORY = CATEGORY
    FUNCTION = "show"
    RETURN_TYPES = ("STRING", "STRING", "BOOLEAN", RUN_TYPE)
    RETURN_NAMES = ("export_folder", "summary", "validated", "run")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"run": (RUN_TYPE, {"forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        return float("NaN")          # as Continue Run: a link in, files that change

    def show(self, run: Any) -> dict[str, Any]:
        info = export_info(run)
        return shown("\n".join(export_lines(info)), info["folder"],
                     as_json(info["summary"]), info["validated"], info["reference"])


def export_lines(info: dict[str, Any]) -> list[str]:
    """The sentences for an export: what its manifest says, and Core's warnings."""
    summary = info["summary"]
    lines = [text("node", "export_ui", name=summary["name"], parts=len(summary["parts"]),
                  validated=text("node", "yes" if info["validated"] else "no"),
                  warnings=len(summary["warnings"]), folder=info["folder"])]
    if not info["validated"]:
        lines.append(text("node", "export_not_validated"))
    if summary["missing_files"]:
        lines.append(text("node", "export_missing", files=", ".join(summary["missing_files"])))
    return [*lines, *summary["warnings"]]


# --- the nodes that only show ---------------------------------------------------------------

def _state(state: Any) -> str:
    known = text("state", str(state))
    return known if known != f"state.{state}" else text("state", "unknown") + f" ({state})"


def _status(status: Any) -> str:
    known = text("stage_status", str(status))
    return known if known != f"stage_status.{status}" else str(status)


def _stage_lines(stages: Any) -> list[str]:
    lines = []
    for stage in stages or []:
        seconds = stage.get("seconds")
        lines.append(text("node", "report_stage", stage=stage.get("stage"),
                          status=_status(stage.get("status")))
                     + (" " + text("node", "report_seconds", seconds=seconds)
                        if isinstance(seconds, (int, float)) else ""))
        lines += [f"    {finding}" for finding in stage.get("findings") or []]
    return lines


def view_report(run: Any, settings: Settings | None = None,
                runner: service.Runner = service.run_core) -> tuple[str, dict[str, Any]]:
    """The text of a run's report and what it was made of. The sentences of the
    stages and the next steps are Core's own; the words around them are Korean."""
    try:
        found = pipeline.report_view(load() if settings is None else settings, run, runner)
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem
    view = found["view"]
    lines = [text("node", "report_head", run_id=view["run_id"], state=_state(view["state"]))]
    help_text = text("state_help", str(view["state"]))
    if help_text != f"state_help.{view['state']}":
        lines.append(help_text)
    going = view["running"]
    if going:
        lines.append(text("node", "report_running", pid=going.get("pid"),
                          stage=going.get("stage") or "–", since=going.get("updated_at")))
        asked = going.get("stop_request")
        if asked:
            lines.append(text("node", "report_stop_asked", who=asked.get("requested_by"),
                              at=asked.get("requested_at")))
        if going.get("stages") and view["state"] == "running":
            lines += [text("node", "report_now"), *_stage_lines(going["stages"])]
    if view["stages"] is None:
        lines.append(text("node", "report_none"))
    else:
        lines.append(text("node", "report_of_before" if view["state"] == "running"
                          else "report_stages", finished_at=view["finished_at"] or "–"))
        if view["stopped_at"]:
            lines.append(text("node", "report_stopped", stage=view["stopped_at"],
                              status=_status(view["run_status"])))
        lines += _stage_lines(view["stages"])
    asked = view["stop_request"]
    if asked:
        lines.append(text("node", "report_stop_honoured" if asked.get("honoured")
                          else "report_stop_late", who=asked.get("requested_by"),
                          at=asked.get("requested_at")))
    if view["stale"]:
        lines += [text("node", "report_stale"), f"    {view['stale']}"]
    if view["next_steps"]:
        lines += [text("node", "report_next"), *(f"- {step}" for step in view["next_steps"])]
    if view["report"]:
        lines.append(text("node", "report_file", path=view["report"]))
    return "\n".join(lines), found


class ModularCharacterViewReport:
    """ComfyUI node: a run in; its stages, findings and next steps out as text.
    Reads through Core; starts nothing, writes nothing, approves nothing."""

    CATEGORY = CATEGORY
    FUNCTION = "show"
    RETURN_TYPES = ("STRING", "STRING", RUN_TYPE)
    RETURN_NAMES = ("text", "report_json", "run")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"run": (RUN_TYPE, {"forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        return float("NaN")          # a link in, files that change

    def show(self, run: Any) -> dict[str, Any]:
        said, found = view_report(run)
        return shown(said, said, as_json(found["view"]), found["reference"])


def validation_result(run: Any, settings: Settings | None = None,
                      runner: service.Runner = service.run_core
                      ) -> tuple[str, dict[str, Any]]:
    """The text of what validation said of a run, check by check."""
    try:
        found = pipeline.validation_view(load() if settings is None else settings, run, runner)
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem
    view = found["view"]
    lines = [text("node", "validation_head", run_id=view["run_id"],
                  state=_state(view["state"]))]
    if view["result"] is None:
        lines.append(text("node", "validation_stale" if view["stale"] else
                          "validation_running" if view["state"] == "running" else
                          "validation_none"))
        return "\n".join(lines), found
    lines.append(text("node", "validation_result", result=_status(view["result"])))
    lines += check_lines(view["checks"])
    lines.append(text("node", "validation_how"))
    return "\n".join(lines), found


def check_lines(checks: list[dict[str, Any]]) -> list[str]:
    """The sentences for the checks of a validation, as `pipeline.checks_of`
    gives them: each with its findings and the approval that covers it."""
    lines: list[str] = []
    for check in checks:
        lines.append(text("node", "validation_check", check=check["check"],
                          result=_status(check["result"])))
        lines += [f"    {finding}" for finding in check["findings"]]
        if check["result"] == "passed":
            continue
        approval, held = check["approval"], check["held_back"]
        if approval:
            lines.append("    " + text("node", "validation_approved", who=approval["reviewer"],
                                       at=approval["approved_at"], kind=approval["kind"]))
        elif check["approvable"] is False:
            lines.append("    " + text("node", "validation_not_approvable")
                         + (f" {check['refusal']}" if check["refusal"] else ""))
        elif held:
            lines.append("    " + text("node", "validation_held", who=held.get("reviewer"),
                                       at=held.get("at"), comment=held.get("comment"),
                                       decision=text("decision", str(held.get("decision")))))
        else:
            lines.append("    " + text("node", "validation_waiting"))
        if check["pictures"]:
            lines.append("    " + text("node", "validation_pictures",
                                       names=", ".join(check["pictures"])))
        elif check["approvable"]:
            lines.append("    " + text("node", "validation_no_pictures"))
    return lines


class ModularCharacterValidationResult:
    """ComfyUI node: a run in; what validation said of its assembly out, check by
    check, with the approval that covers each. Reads through Core; validates
    nothing and approves nothing."""

    CATEGORY = CATEGORY
    FUNCTION = "show"
    RETURN_TYPES = ("STRING", "STRING", RUN_TYPE)
    RETURN_NAMES = ("text", "validation_json", "run")
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"run": (RUN_TYPE, {"forceInput": True})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        return float("NaN")          # a link in, files that change

    def show(self, run: Any) -> dict[str, Any]:
        said, found = validation_result(run)
        return shown(said, said, as_json(found["view"]), found["reference"])


NODE_CLASS_MAPPINGS = {
    "ModularCharacterReviewGate": ModularCharacterReviewGate,
    "ModularCharacterLoadCharacter": ModularCharacterLoadCharacter,
    "ModularCharacterAssetInfo": ModularCharacterAssetInfo,
    "ModularCharacterPrepareCharacter": ModularCharacterPrepareCharacter,
    "ModularCharacterContinueRun": ModularCharacterContinueRun,
    "ModularCharacterExportInfo": ModularCharacterExportInfo,
    "ModularCharacterViewReport": ModularCharacterViewReport,
    "ModularCharacterValidationResult": ModularCharacterValidationResult,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "ModularCharacterReviewGate": text("node", "display_name"),
    "ModularCharacterLoadCharacter": text("node", "display_load"),
    "ModularCharacterAssetInfo": text("node", "display_info"),
    "ModularCharacterPrepareCharacter": text("node", "display_run"),
    "ModularCharacterContinueRun": text("node", "display_continue"),
    "ModularCharacterExportInfo": text("node", "display_export"),
    "ModularCharacterViewReport": text("node", "display_report"),
    "ModularCharacterValidationResult": text("node", "display_validation"),
}
