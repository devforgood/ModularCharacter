"""The nodes that give the pipeline's single steps. Each is a thin layer over
the adapter (`steps.py`) and holds no rule of its own.

- Extract Parts gives Core's `extract` for a source: a workspace reference.
- Segment gives `segment --separate` in that workspace with a label file.
- Plan gives `plan` over one or several workspaces: a plan reference.
- Assemble, Validate and Export give `assemble`, `validate` and `export` for a
  plan.
- Detect Contamination and Face Diagnosis give two commands that measure an
  asset and write a report. They repair nothing.

- Step Review Gate passes a workspace or a plan on only when Core lists nothing
  in it that waits for a person. The gate of `nodes.py` is for runs and is as
  it was.

A result that needs a person's review is not an error: the reference says so,
the Step Review Gate stops the workflow there, and the review panel lists it
under the steps of its output root. Without the gate nothing gets further
either: Core's own commands refuse what was not approved. Whether anything is accepted,
assembled or exported is Core's to say; a node only passes the answer on. No
node approves anything, and none has an input that relaxes a rule: there is
none for a plan without Pose Profiles and none for an export that is not
validated.

Each of these nodes asks Core every time it is queued (`IS_CHANGED` never
answers from ComfyUI's cache): what it would say lies in files that change
while its inputs stay the same, an approval among them. Core does not do again
what still stands.
"""
from __future__ import annotations

from typing import Any

from . import nodes, pipeline, service, steps
from .nodes import (
    CATEGORY, PLAN_TYPE, SOURCE_TYPE, WORKSPACE_TYPE, NodeError, ReviewGateClosed, as_json,
    problem_text, shown,
)
from .settings import Settings, load
from .texts import text

NO_MODE = nodes.NO_MODE
LINE = {"default": "", "multiline": False}
ROOT = ("INT", {"default": 0, "min": 0, "max": 63})


def _carried(action: Any) -> Any:
    """What an adapter function gives, with its problems as node errors."""
    try:
        return action()
    except pipeline.Interrupted as stop:
        raise nodes._stopped(stop) from stop
    except service.Problem as problem:
        raise NodeError(problem_text(problem)) from problem


def _review(reference: dict[str, Any]) -> list[str]:
    """The sentence that says a person is needed, when one is."""
    if reference["state"] in service.STEP_PASSED:
        return []
    return [text("node", "step_review", state=nodes._state(reference["state"]),
                 waiting=reference["waiting"])]


class _Step:
    """What the step nodes share: the category, and that they are always asked."""

    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        return float("NaN")          # links in, files that change


# --- the gate of the steps -----------------------------------------------------------------

def check_step(reference: Any, settings: Settings | None = None,
               runner: service.Runner = service.run_core, kind: str | None = None
               ) -> dict[str, Any]:
    """A workspace or plan reference as it is now, when what it names may be
    passed on: Core lists nothing in it that waits for a person or that nobody
    can approve (`steps.passes`). `ReviewGateClosed` when not, when the
    reference is stale or is not of the `kind` asked for, or when that cannot
    be found out. Not finding out never passes."""
    settings = load() if settings is None else settings
    try:
        if kind == "workspace":
            current, listing = steps.current_workspace(settings, reference, runner)
        elif kind == "plan":
            current, listing = steps.current_plan(settings, reference, runner)
        else:
            current, listing = steps.current(settings, reference, runner)
    except service.Problem as problem:
        raise ReviewGateClosed(text("node", "problem_step", reason=problem.reason,
                                    message=str(problem))) from problem
    passed, why = steps.passes(listing)
    if passed:
        return current
    plan = listing.get("scope") == "plan"
    lines = [text("node", "closed_plan" if plan else "closed_workspace",
                  id=listing.get("scope_id"), state=nodes._state(listing.get("state")))]
    open_requests = [request for request in listing["requests"]
                     if request.get("state") != "approved"]
    if open_requests:
        lines.append(text("node", "open_requests", count=len(open_requests),
                          requests=nodes._named(open_requests)))
    if why != "requests":
        lines.append(text("node", f"closed_{why}", count=steps.open_shells(listing)))
    lines.append(text("node", "how_step"))
    raise ReviewGateClosed("\n".join(lines))


class ModularCharacterStepGate(_Step):
    """ComfyUI node: a workspace, a plan or both in; the same out as they are
    now, or an error. Every one that is given has to pass, and one has to be
    given. It approves nothing."""

    DESCRIPTION = text("node", "describe_step_gate")
    FUNCTION = "check"
    RETURN_TYPES = (WORKSPACE_TYPE, PLAN_TYPE)
    RETURN_NAMES = ("workspace", "plan")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {},
                "optional": {"workspace": (WORKSPACE_TYPE, {"forceInput": True}),
                             "plan": (PLAN_TYPE, {"forceInput": True})}}

    def check(self, workspace: Any = None, plan: Any = None) -> tuple[Any, Any]:
        """Each output is what came in at the input of the same name, as it is
        now; an output whose input was not given is None, and a node that is
        given None refuses it."""
        if workspace is None and plan is None:
            raise ReviewGateClosed(text("node", "step_gate_nothing"))
        return (None if workspace is None else check_step(workspace, kind="workspace"),
                None if plan is None else check_step(plan, kind="plan"))


# --- extract -------------------------------------------------------------------------------

def extract_parts(source: Any, output_root: Any = 0, mode: Any = NO_MODE, config_file: Any = "",
                  settings: Settings | None = None, long: pipeline.Long = pipeline.run_long,
                  runner: service.Runner = service.run_core
                  ) -> tuple[dict[str, Any], str]:
    """Core's `extract` for a source: the workspace reference and a summary."""
    reference, result, listing = _carried(lambda: steps.extract(
        load() if settings is None else settings, source, output_root,
        mode=None if mode == NO_MODE else mode, config_file=config_file, host=nodes.HOST,
        long=long, runner=runner))
    found = listing["workspace"]
    pose = found.get("pose") or {}
    lines = [text("node", "extract_ui", asset_id=reference["asset_id"],
                  parts=reference["part_count"], pose=pose.get("result_pose"),
                  status=nodes._status(pose.get("status")))]
    if result.get("converted_from"):
        lines.append(text("node", "extract_converted"))
    if result.get("kept"):
        lines.append(text("node", "extract_kept"))
    lines += [f"    {warning}" for warning in pose.get("warnings") or []]
    return reference, "\n".join([*lines, *_review(reference)])


class ModularCharacterExtractParts(_Step):
    """ComfyUI node: a source in, the workspace its parts were extracted into out."""

    DESCRIPTION = text("node", "describe_extract")
    FUNCTION = "extract"
    RETURN_TYPES = (WORKSPACE_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("workspace", "state", "summary")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"source": (SOURCE_TYPE, {"forceInput": True}),
                             "output_root": (ROOT[0], dict(ROOT[1])),
                             "mode": ([NO_MODE, *pipeline.MODES], {}),
                             "config_file": ("STRING", dict(LINE))}}

    def extract(self, source: Any, output_root: int = 0, mode: str = NO_MODE,
                config_file: str = "") -> dict[str, Any]:
        reference, said = extract_parts(source, output_root, mode, config_file)
        return shown(said, reference, reference["state"], said)


# --- segment -------------------------------------------------------------------------------

def segment(source: Any, workspace: Any, segmentation: Any = "labels",
            segmentation_file: Any = "", settings: Settings | None = None,
            long: pipeline.Long = pipeline.run_long,
            runner: service.Runner = service.run_core) -> tuple[dict[str, Any], str]:
    """Core's `segment --separate` in a workspace: the reference with its parts
    from the segmentation, and a summary."""
    reference, listing, started = _carried(lambda: steps.segment(
        load() if settings is None else settings, source, workspace, segmentation,
        segmentation_file, host=nodes.HOST, long=long, runner=runner))
    made = listing["workspace"]["segmentation"]
    lines = [text("node", "segment_ui", asset_id=reference["asset_id"],
                  status=nodes._status(made.get("status")),
                  parts=", ".join(f"{part.get('label')} {part.get('polygon_count')}"
                                  for part in made.get("parts") or []))]
    if not started:
        lines.append(text("node", "segment_kept"))
    if made.get("review_reasons"):
        lines.append(text("node", "segment_reasons", reasons=", ".join(made["review_reasons"])))
    shells = made.get("shells") or {}
    if reference["segmentation"]["open_shells"]:
        lines.append(text("node", "segment_shells", count=reference["segmentation"]["open_shells"],
                          of=shells.get("count"), file=shells.get("voted_labels")))
    return reference, "\n".join([*lines, *_review(reference)])


class ModularCharacterSegment(_Step):
    """ComfyUI node: a source, its workspace and a label file in; the workspace
    with a part per label out."""

    DESCRIPTION = text("node", "describe_segment")
    FUNCTION = "segment"
    RETURN_TYPES = (WORKSPACE_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("workspace", "state", "summary")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"source": (SOURCE_TYPE, {"forceInput": True}),
                             "workspace": (WORKSPACE_TYPE, {"forceInput": True}),
                             "segmentation": (list(steps.LABEL_OPTIONS), {}),
                             "segmentation_file": ("STRING", dict(LINE))}}

    def segment(self, source: Any, workspace: Any, segmentation: str = "labels",
                segmentation_file: str = "") -> dict[str, Any]:
        reference, said = segment(source, workspace, segmentation, segmentation_file)
        return shown(said, reference, reference["state"], said)


# --- plan ----------------------------------------------------------------------------------

def _plan_lines(key: str, reference: dict[str, Any], listing: dict[str, Any]) -> list[str]:
    found = listing["plan"]
    lines = [text("node", key, assembly_id=reference["assembly_id"],
                  status=text("plan_status", str(reference["status"])),
                  accepted=found.get("accepted"), count=found.get("part_count"))]
    lines += [f"    {entry.get('part_id')}: {', '.join(entry.get('reason_codes') or [])}"
              for entry in found.get("rejected") or []]
    return lines


def make_plan(workspaces: Any, anchors_file: Any = "", settings: Settings | None = None,
              long: pipeline.Long = pipeline.run_long,
              runner: service.Runner = service.run_core) -> tuple[dict[str, Any], str]:
    """Core's `plan` over the parts of the workspaces given: the plan reference
    and a summary. The first workspace gives the skeleton."""
    given = [workspace for workspace in workspaces if workspace is not None]
    reference, listing = _carried(lambda: steps.plan(
        load() if settings is None else settings, given, anchors_file=anchors_file,
        host=nodes.HOST, long=long, runner=runner))
    lines = _plan_lines("plan_ui", reference, listing)
    if reference["status"] in ("assembled", "validated"):
        lines.append(text("node", "plan_kept"))
    return reference, "\n".join([*lines, *_review(reference)])


class ModularCharacterPlan(_Step):
    """ComfyUI node: one to four workspaces in, the plan Core's gate made of
    their parts out."""

    DESCRIPTION = text("node", "describe_plan")
    FUNCTION = "plan"
    RETURN_TYPES = (PLAN_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("plan", "state", "summary")
    MORE = ("workspace_2", "workspace_3", "workspace_4")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"workspace": (WORKSPACE_TYPE, {"forceInput": True}),
                             "anchors_file": ("STRING", dict(LINE))},
                "optional": {name: (WORKSPACE_TYPE, {"forceInput": True})
                             for name in cls.MORE}}

    def plan(self, workspace: Any, anchors_file: str = "", workspace_2: Any = None,
             workspace_3: Any = None, workspace_4: Any = None) -> dict[str, Any]:
        reference, said = make_plan([workspace, workspace_2, workspace_3, workspace_4],
                                    anchors_file)
        return shown(said, reference, reference["state"], said)


# --- assemble, validate, export ------------------------------------------------------------

def assemble(plan: Any, config_file: Any = "", settings: Settings | None = None,
             long: pipeline.Long = pipeline.run_long,
             runner: service.Runner = service.run_core) -> tuple[dict[str, Any], str]:
    """Core's `assemble` for a planned plan: the plan reference and a summary."""
    reference, listing, assembled = _carried(lambda: steps.assemble(
        load() if settings is None else settings, plan, config_file=config_file,
        host=nodes.HOST, long=long, runner=runner))
    lines = _plan_lines("assemble_ui", reference, listing)
    if not assembled:
        lines.append(text("node", "assemble_kept"))
    return reference, "\n".join([*lines, *_review(reference)])


class ModularCharacterAssemble(_Step):
    """ComfyUI node: a planned plan in, the same plan assembled out."""

    DESCRIPTION = text("node", "describe_assemble")
    FUNCTION = "assemble"
    RETURN_TYPES = (PLAN_TYPE, "STRING", "STRING")
    RETURN_NAMES = ("plan", "state", "summary")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"plan": (PLAN_TYPE, {"forceInput": True}),
                             "config_file": ("STRING", dict(LINE))}}

    def assemble(self, plan: Any, config_file: str = "") -> dict[str, Any]:
        reference, said = assemble(plan, config_file)
        return shown(said, reference, reference["state"], said)


def validate(plan: Any, config_file: Any = "", settings: Settings | None = None,
             long: pipeline.Long = pipeline.run_long,
             runner: service.Runner = service.run_core
             ) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Core's `validate` for an assembled plan: the plan reference, the text of
    what it said check by check, and that as data."""
    reference, listing, result = _carried(lambda: steps.validate(
        load() if settings is None else settings, plan, config_file=config_file,
        host=nodes.HOST, long=long, runner=runner))
    view = {"assembly_id": reference["assembly_id"], "state": reference["state"],
            "status": reference["status"], "result": reference["validation"],
            "checks": pipeline.checks_of(listing), "pictures": list(result.get("pictures") or [])}
    lines = [text("node", "validate_ui", assembly_id=reference["assembly_id"],
                  result=nodes._status(reference["validation"])),
             *nodes.check_lines(view["checks"]), *_review(reference)]
    return reference, "\n".join(lines), view


class ModularCharacterValidate(_Step):
    """ComfyUI node: an assembled plan in; the plan with what validation said of
    it out. Checks that need review are no error."""

    DESCRIPTION = text("node", "describe_validate")
    FUNCTION = "validate"
    RETURN_TYPES = (PLAN_TYPE, "STRING", "STRING", "STRING")
    RETURN_NAMES = ("plan", "state", "text", "validation_json")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"plan": (PLAN_TYPE, {"forceInput": True}),
                             "config_file": ("STRING", dict(LINE))}}

    def validate(self, plan: Any, config_file: str = "") -> dict[str, Any]:
        reference, said, view = validate(plan, config_file)
        return shown(said, reference, reference["state"], said, as_json(view))


def export(plan: Any, name: Any = "", config_file: Any = "", settings: Settings | None = None,
           long: pipeline.Long = pipeline.run_long,
           runner: service.Runner = service.run_core) -> dict[str, Any]:
    """Core's `export` for a plan, which Core refuses unless the plan is
    validated or a person approved every check that needs review."""
    return _carried(lambda: steps.export(
        load() if settings is None else settings, plan, name=name, config_file=config_file,
        host=nodes.HOST, long=long, runner=runner))


class ModularCharacterExport(_Step):
    """ComfyUI node: a plan in, its export out; or the error Core's gate gives."""

    DESCRIPTION = text("node", "describe_export")
    FUNCTION = "export"
    RETURN_TYPES = ("STRING", "STRING", "BOOLEAN", PLAN_TYPE)
    RETURN_NAMES = ("export_folder", "summary", "validated", "plan")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"plan": (PLAN_TYPE, {"forceInput": True}),
                             "name": ("STRING", dict(LINE)),
                             "config_file": ("STRING", dict(LINE))}}

    def export(self, plan: Any, name: str = "", config_file: str = "") -> dict[str, Any]:
        info = export(plan, name, config_file)
        return shown("\n".join(nodes.export_lines(info)), info["folder"],
                     as_json(info["summary"]), info["validated"], info["reference"])


# --- the nodes that only measure -----------------------------------------------------------

def analyse(which: str, source: Any, output_root: Any = 0, labels_file: Any = "",
            settings: Settings | None = None, long: pipeline.Long = pipeline.run_long
            ) -> tuple[str, dict[str, Any]]:
    """One of Core's measuring commands for a source: a text and what it found."""
    found = _carried(lambda: steps.analysis(
        load() if settings is None else settings, which, source, output_root,
        labels_file=labels_file, host=nodes.HOST, long=long))
    lines = [text("node", f"analysis_{which}", status=nodes._status(found["status"])),
             *(f"    {line.strip()}" for line in found["said"][1:]
               if not line.startswith("Report:"))]
    if found["review_reasons"]:
        lines.append(text("node", "analysis_reasons", reasons=", ".join(found["review_reasons"])))
    lines += [text("node", "analysis_report", path=found["report_path"]),
              text("node", "analysis_nothing_changed")]
    return "\n".join(lines), found


class _Analysis(_Step):
    RETURN_TYPES = ("STRING", "STRING", "STRING", SOURCE_TYPE)
    RETURN_NAMES = ("text", "report_json", "report_path", "source")
    FUNCTION = "measure"
    WHICH = ""

    def _measured(self, source: Any, output_root: int, labels_file: str = "") -> dict[str, Any]:
        said, found = analyse(self.WHICH, source, output_root, labels_file)
        report = {"report": found["report"], "diagnosis": found["diagnosis"]} \
            if found["diagnosis"] is not None else found["report"]
        return shown(said, said, as_json(report), found["report_path"], source)


class ModularCharacterDetectContamination(_Analysis):
    """ComfyUI node: a source and face labels in; where skin colour is painted on
    clothes and cloth colour on skin out, as suspicions for a person."""

    DESCRIPTION = text("node", "describe_contamination")
    WHICH = "contamination"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"source": (SOURCE_TYPE, {"forceInput": True}),
                             "labels_file": ("STRING", dict(LINE)),
                             "output_root": (ROOT[0], dict(ROOT[1]))}}

    def measure(self, source: Any, labels_file: str = "", output_root: int = 0
                ) -> dict[str, Any]:
        return self._measured(source, output_root, labels_file)


class ModularCharacterFaceDiagnosis(_Analysis):
    """ComfyUI node: a source in; where the parts of its face lie and what is
    wrong with their textures out. Needs a local MediaPipe Face Landmarker."""

    DESCRIPTION = text("node", "describe_face")
    WHICH = "face"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"source": (SOURCE_TYPE, {"forceInput": True}),
                             "output_root": (ROOT[0], dict(ROOT[1]))}}

    def measure(self, source: Any, output_root: int = 0) -> dict[str, Any]:
        return self._measured(source, output_root)


NODE_CLASS_MAPPINGS = {
    "ModularCharacterStepGate": ModularCharacterStepGate,
    "ModularCharacterExtractParts": ModularCharacterExtractParts,
    "ModularCharacterSegment": ModularCharacterSegment,
    "ModularCharacterPlan": ModularCharacterPlan,
    "ModularCharacterAssemble": ModularCharacterAssemble,
    "ModularCharacterValidate": ModularCharacterValidate,
    "ModularCharacterExport": ModularCharacterExport,
    "ModularCharacterDetectContamination": ModularCharacterDetectContamination,
    "ModularCharacterFaceDiagnosis": ModularCharacterFaceDiagnosis,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "ModularCharacterStepGate": text("node", "display_step_gate"),
    "ModularCharacterExtractParts": text("node", "display_extract"),
    "ModularCharacterSegment": text("node", "display_segment"),
    "ModularCharacterPlan": text("node", "display_plan"),
    "ModularCharacterAssemble": text("node", "display_assemble"),
    "ModularCharacterValidate": text("node", "display_validate"),
    "ModularCharacterExport": text("node", "display_export_step"),
    "ModularCharacterDetectContamination": text("node", "display_contamination"),
    "ModularCharacterFaceDiagnosis": text("node", "display_face"),
}
