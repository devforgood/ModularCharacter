"""The ComfyUI nodes that give the pipeline's single steps, without ComfyUI and
without Blender.

What kind of test each is:

- The commands that would start Blender (`extract`, `segment`, `plan`,
  `assemble`, `validate`, and `export` once its gate let it through) are a
  STAND-IN here (`FakeCore`): it writes by hand the files those commands leave
  and answers as their `--json` does. These tests show the adapter and the
  nodes: what they start, what they refuse to start, and how they read an
  answer. They do not show that Core's steps work.
- What Core says of those files is REAL: `reviews --workspace`, `reviews
  --plan`, `reviews --steps` and `decide` are Core's own commands in this
  process (`in_process`), and so are the refusals of `export --require-validated`
  and of a step that cannot be carried out, and `face diagnose` saying that its
  model is missing.
- The same chain with Core's real steps and a real Blender is in
  `test_blender_comfyui_nodes.py`.

Nothing here starts ComfyUI. That ComfyUI loads these nodes, draws their inputs
and passes their references along a link is not shown by any of this.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from test_comfyui_character_nodes import core_long, known, never, refused
from test_comfyui_review_extension import PACKAGE, call, in_process, routes_of
from test_review_requests import ASSEMBLY, SEAMS
from test_step_reviews import workspace as write_workspace

import modularcharacter_review as extension
from modularcharacter import __version__, cli, run_cli
from modularcharacter.adapters.vision import face_landmarks
from modularcharacter_review import nodes, pipeline, service, step_nodes, steps, texts

FORBIDDEN = ("--allow-unknown-pose", "--allow-unvalidated", "approve", "decide", "--kind",
             "--reviewer")


@pytest.fixture()
def out(tmp_path: Path) -> Path:
    folder = (tmp_path / "out").resolve()
    folder.mkdir()
    return folder


@pytest.fixture()
def inputs(tmp_path: Path) -> Path:
    folder = (tmp_path / "characters").resolve()
    folder.mkdir()
    (folder / "hero.fbx").write_bytes(b"a character")
    (folder / "labels.json").write_text(json.dumps({"labels": []}), encoding="utf-8")
    (folder / "shells.json").write_text(json.dumps({"unit": "raw", "shells": []}),
                                        encoding="utf-8")
    (folder / "words.json").write_text(json.dumps({"body": "skin"}), encoding="utf-8")
    (folder / "strict.yaml").write_text("validation: {}\n", encoding="utf-8")
    return folder


@pytest.fixture()
def no_blender(tmp_path: Path, monkeypatch) -> Path:
    """Core is told of a Blender that is not there: a real step ends where it
    would start one, and says so."""
    nowhere = tmp_path / "no-blender.exe"
    monkeypatch.setenv("BLENDER_BIN", str(nowhere))
    return nowhere


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def option(arguments: list[str], name: str) -> str | None:
    return next((argument.split("=", 1)[1] for argument in arguments
                 if argument.startswith(name + "=")), None)


class FakeCore:
    """A STAND-IN for the steps of Core that start Blender. It writes the files
    those steps leave, as far as `reviews` reads them, and prints what their
    `--json` prints. `export` is Core's own gate first (the real command, with
    a Blender that is not there): only when that gate lets the plan through does
    the stand-in write an export."""

    def __init__(self, *, pose: str = "passed", validation: dict | None = None,
                 vote: tuple[int, int] | None = None) -> None:
        self.seen: list[list[str]] = []
        self.pose, self.vote = pose, vote
        self.validation = validation or {"structure": "passed", "seams": "passed",
                                         "result": "passed"}

    def long(self, command, settings, seconds, host, watch):
        assert list(command[:3]) == [settings.python, "-m", "modularcharacter"]
        arguments = list(command[3:])
        self.seen.append(arguments)
        return getattr(self, "_" + arguments[0])(arguments, settings)

    @staticmethod
    def _said(command: str, code: int, **facts) -> tuple[int, str, str]:
        return code, json.dumps(cli.step_result(command, code, facts)), "sentences\n"

    def _extract(self, arguments, settings):
        file, root = Path(arguments[1]), Path(option(arguments, "--output-root"))
        asset = "asset-" + sha(file)[:16]
        folder, kept = root / asset, False
        if (folder / "manifest.json").is_file() and "--keep-unchanged" in arguments:
            kept = True
        else:
            write_workspace(root, asset, pose=self.pose, source=sha(file))
        return self._said("extract", 0, workspace=str(folder), asset_id=asset, kept=kept,
                          result=self.pose, part_count=2, source_file=str(file))

    def _segment(self, arguments, settings):
        file, folder = Path(arguments[1]), Path(option(arguments, "--job-workspace"))
        kind = next(name for name in ("--labels", "--shell-labels", "--sam2-text")
                    if name in arguments)
        labels = Path(arguments[arguments.index(kind) + 1])
        directory = folder / "segmentation"
        directory.mkdir(exist_ok=True)
        (directory / "body.blend").write_bytes(b"body " + labels.read_bytes())
        (directory / "body.json").write_text(json.dumps(
            {"file": {"sha256": sha(directory / "body.blend")}}), encoding="utf-8")
        report = {
            "status": "completed", "tool": {"version": __version__},
            "created_at": len(self.seen),          # as Core's: no two reports are alike
            "source": {"sha256": sha(file)}, "review_reasons": [],
            "label_source": {"kind": "shells" if kind == "--shell-labels" else "file",
                             "sha256": sha(labels)},
            "separation": {"status": "separated", "parts": [
                {"part_id": "part-body", "label": "body", "polygon_count": 120,
                 "file": "body.blend", "record": "body.json",
                 "checks": {"polygons": {"result": "passed"}}}]}}
        if kind == "--sam2-text":
            count, decided = self.vote or (5, 5)
            report["label_source"] = None
            report["vision"] = {"model": {"prompt_source": {"kind": "text",
                                                            "sha256": sha(labels)}}}
            report["evidence"] = {"shell_vote": {"shell_count": count,
                                                 "shells_by_outcome": {"decided": decided}}}
        (directory / "segmentation-report.json").write_text(json.dumps(report),
                                                            encoding="utf-8")
        return 0, "Segmentation: completed\n", ""

    def _plan(self, arguments, settings):
        folders = [Path(argument) for argument in arguments[1:]
                   if not argument.startswith("--")]
        root = Path(option(arguments, "--output-root"))
        path = root / "assemblies" / ASSEMBLY / "assembly-plan.json"
        if path.is_file() and "--keep-assembled" in arguments:
            earlier = json.loads(path.read_text(encoding="utf-8"))
            if earlier["status"] in ("assembled", "validated"):
                return self._said("plan", 0, plan=str(path), assembly_id=ASSEMBLY, kept=True,
                                  result=earlier["status"])
        parts = []
        for given in folders:
            folder = given if (given / "manifest.json").is_file() else given.parent
            profile = json.loads((folder / "pose-profile.json").read_text(encoding="utf-8"))
            approvals = (json.loads((folder / "approvals.json").read_text(encoding="utf-8"))
                         ["approvals"] if (folder / "approvals.json").is_file() else [])
            accepted = profile["status"] == "passed" or bool(approvals)
            parts.append({"part_id": f"part-{folder.name[-4:]}-{given.name[:3]}",
                          "source_asset_id": folder.name, "accepted": accepted,
                          "reason_codes": [] if accepted else ["pose_not_validated"],
                          # As Core's gate: a part accepted on an approval names it.
                          "approvals": [{"subject": approval["subject"],
                                         "approval_id": approval["approval_id"]}
                                        for approval in approvals]})
        status = "planned" if all(part["accepted"] for part in parts) else "rejected"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "assembly_id": ASSEMBLY, "status": status, "validation": {}, "parts": parts,
            "policy": {"require_pose_profile": "--require-pose-profile" in arguments,
                       "experimental_override": False}}), encoding="utf-8")
        return self._said("plan", 0 if status == "planned" else 1, plan=str(path),
                          assembly_id=ASSEMBLY, result=status, kept=False)

    def _assemble(self, arguments, settings):
        path = Path(arguments[1])
        plan = json.loads(path.read_text(encoding="utf-8"))
        kept = plan["status"] in ("assembled", "validated") and "--keep-assembled" in arguments
        if not kept:
            (path.parent / "assembly.blend").write_bytes(b"assembled")
            plan.update(status="assembled", validation={}, output={
                "path": "assembly.blend", "sha256": hashlib.sha256(b"assembled").hexdigest(),
                "format": "blend"})
            path.write_text(json.dumps(plan), encoding="utf-8")
        return self._said("assemble", 0, plan=str(path), assembly_id=ASSEMBLY, kept=kept,
                          result=plan["status"], output=str(path.parent / "assembly.blend"))

    def _validate(self, arguments, settings):
        path = Path(arguments[1])
        plan = json.loads(path.read_text(encoding="utf-8"))
        result = self.validation["result"]
        # What `export` judges again by its own setting: one root bone, nothing mirrored.
        measured = {"meshes": [], "skeleton": {"root_bones": ["root"],
                                               "deform_root_bones": ["root"]}}
        plan.update(validation={**self.validation, "measurements": measured},
                    status="validated" if result == "passed" else "assembled")
        path.write_text(json.dumps(plan), encoding="utf-8")
        pictures = []
        if result == "needs_review" and "--review-pictures" in arguments:
            folder = path.parent / "review" / "validation"
            folder.mkdir(parents=True, exist_ok=True)
            names = ("assembled", "seams", "pose_deformation")
            for name in names:
                (folder / f"{name}.png").write_bytes(name.encode())
                pictures.append(str(folder / f"{name}.png"))
            (folder / "pictures.json").write_text(json.dumps(
                {name: plan["output"]["sha256"] for name in names}), encoding="utf-8")
        return self._said("validate", 0 if result == "passed" else 1, plan=str(path),
                          assembly_id=ASSEMBLY, result=result, pictures=pictures)

    def _export(self, arguments, settings):
        code, out, err = in_process(arguments, settings)          # Core's own gate
        said = json.loads(out)
        if said["reason"] != "blender_not_found":
            return code, out, err
        path = Path(arguments[1])
        folder = path.parent / "export"
        folder.mkdir()
        plan = json.loads(path.read_text(encoding="utf-8"))
        validated = plan["status"] == "validated"
        for name in ("SK_Hero.fbx", "Hero_review.glb"):
            (folder / name).write_bytes(name.encode())
        (folder / "export.json").write_text(json.dumps({
            "assembly_id": ASSEMBLY, "name": option(arguments, "--name") or "Hero",
            "validated": validated, "validation_result": plan["validation"]["result"],
            "approvals_used": [], "validation_approvals": [] if validated else ["seams"],
            "warnings": [], "combined": {"file": "SK_Hero.fbx"},
            "review": {"file": "Hero_review.glb"}, "parts": [], "textures": []}),
            encoding="utf-8")
        return self._said("export", 0, plan=str(path), export=str(folder),
                          assembly_id=ASSEMBLY, result="exported", validated=validated)


NEEDS_REVIEW = {"structure": "passed", "seams": "needs_review", "findings": {"seams": SEAMS},
                "review_files": [], "result": "needs_review"}


def started(core: FakeCore) -> list[str]:
    return [arguments[0] for arguments in core.seen]


def approve_all(out: Path, kind: str, identity: str, reviewed: tuple[str, ...] = ()) -> None:
    """A person's approvals, through the route the panel uses."""
    served = routes_of(out)
    where = {"root": 0, "run": identity, "scope": kind}
    listing = served.reviews(call(where)).body["listing"]
    for request in listing["requests"]:
        reply = served.decision(call(body={
            **where, "request_id": request["request_id"], "decision": "approve",
            "reviewer": "Kim", "comment": "looked", "reviewed": list(reviewed)}))
        assert reply.status == 200, reply.body


# --- what the nodes are --------------------------------------------------------------------

def test_the_step_nodes_are_nodes_and_none_has_an_input_that_relaxes_a_rule() -> None:
    assert set(step_nodes.NODE_CLASS_MAPPINGS) == {
        "ModularCharacterStepGate", "ModularCharacterExtractParts", "ModularCharacterSegment", "ModularCharacterPlan",
        "ModularCharacterAssemble", "ModularCharacterValidate", "ModularCharacterExport",
        "ModularCharacterDetectContamination", "ModularCharacterFaceDiagnosis"}
    assert set(step_nodes.NODE_CLASS_MAPPINGS) <= set(extension.NODE_CLASS_MAPPINGS)
    names = set()
    for name, node in step_nodes.NODE_CLASS_MAPPINGS.items():
        assert node.OUTPUT_NODE is True and node.IS_CHANGED() != node.IS_CHANGED(), name
        display = extension.NODE_DISPLAY_NAME_MAPPINGS[name]
        assert display.startswith("ModularCharacter ") and re.search(r"\([A-Z][A-Za-z ]+, [a-z -]+\)$",
                                                                     display), display
        assert any("가" <= letter <= "힣" for letter in display), display
        assert any("가" <= letter <= "힣" for letter in node.DESCRIPTION), name
        assert not node.DESCRIPTION.startswith("node."), name
        declared = node.INPUT_TYPES()
        for group in declared.values():
            names |= set(group)
        # What a function takes is what the node declares, by name.
        function = getattr(node, node.FUNCTION)
        taken = set(function.__code__.co_varnames[1:function.__code__.co_argcount])
        assert taken == {field for group in declared.values() for field in group}, name
    assert names == {"source", "workspace", "workspace_2", "workspace_3", "workspace_4", "plan",
                     "output_root", "mode", "config_file", "segmentation", "segmentation_file",
                     "anchors_file", "name", "labels_file"}
    # No threshold, no reviewer, no address of a server, and nothing to relax a gate.
    for word in ("allow", "unknown", "unvalidated", "approv", "review", "kind", "threshold",
                 "url", "host", "force", "skip"):
        assert not [name for name in names if word in name], word
    # The docs call none of these commands experimental; what they do say, that the
    # numbers are not calibrated, the descriptions say too, and what each needs.
    for node in (step_nodes.ModularCharacterDetectContamination,
                 step_nodes.ModularCharacterFaceDiagnosis, step_nodes.ModularCharacterSegment,
                 step_nodes.ModularCharacterValidate):
        assert "보정되지 않" in node.DESCRIPTION, node.__name__
    assert "MediaPipe" in step_nodes.ModularCharacterFaceDiagnosis.DESCRIPTION
    assert "words" in step_nodes.ModularCharacterSegment.DESCRIPTION
    assert "SAM 2" in step_nodes.ModularCharacterSegment.DESCRIPTION


def test_the_label_options_are_those_run_gives_segment() -> None:
    assert set(steps.LABEL_OPTIONS) == set(run_cli.SEGMENT_OPTIONS)
    for kind, (recorded_as, option_names, more) in steps.LABEL_OPTIONS.items():
        of_run, build = run_cli.SEGMENT_OPTIONS[kind]
        assert recorded_as == of_run
        assert [*option_names, "FILE", *more] == build("FILE")[:len(option_names) + 1 + len(more)]
    assert steps.SEGMENTATION_DIR == run_cli.SEGMENTATION_DIR
    assert (service.ASSEMBLIES_DIR, service.PLAN_NAME, service.MANIFEST_NAME) == (
        cli.ASSEMBLIES_DIR, cli.PLAN_NAME, cli.MANIFEST_NAME)
    assert extension.version.NEEDS["step_version"] == cli.STEP_VERSION


def test_every_sentence_and_every_reason_of_the_steps_is_in_korean() -> None:
    found = texts.texts()
    reasons = set(re.findall(r'Problem\(\s*"(\w+)"',
                             (PACKAGE / "steps.py").read_text(encoding="utf-8")))
    assert {"stale_reference", "policy_relaxed", "export_refused", "model_missing",
            "shells_open", "not_ready", "validation_failed", "plan_rejected", "step_refused",
            "step_failed", "segment_failed", "analysis_failed"} <= reasons
    assert sorted(reasons - set(found["node_error"])) == []
    for reason in reasons:
        assert any("가" <= letter <= "힣" for letter in found["node_error"][reason]), reason
    source = (PACKAGE / "step_nodes.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'text\("node", "(\w+)"', source))
    keys |= {f"analysis_{which}" for which in steps.ANALYSES}
    keys |= {"closed_plan", "closed_workspace", "how_step", "problem_step", "step_gate_nothing",
             *(f"closed_{why}" for why in ("policy", "plan_again", "shells"))}
    assert len(keys) > 30 and sorted(keys - set(found["node"])) == []
    for status in ("planned", "rejected", "assembled", "validated", "failed"):
        assert status in found["plan_status"]
    assert "clear" in found["state"] and len(found["state_help"]["clear"]) > 20
    for key in ("steps", "steps_hint", "no_steps", "kind_plan", "kind_workspace",
                "step_no_resume"):
        assert key in found["panel"], key


# --- no command line that relaxes or decides -----------------------------------------------

def test_no_command_line_of_any_step_relaxes_a_rule_or_decides(out: Path, inputs: Path,
                                                               no_blender: Path) -> None:
    """Every step node is carried out, with every input given every value it can
    take, against the stand-in; then every command line that was started is
    read. None names an option that relaxes a gate or a command that decides;
    `plan` always requires Pose Profiles and `export` a validated plan."""
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(validation=NEEDS_REVIEW)
    told: list[list[str]] = []

    def runner(arguments, given):
        told.append(list(arguments))
        return in_process(arguments, given)

    for mode in (step_nodes.NO_MODE, *pipeline.MODES):
        workspace, _ = step_nodes.extract_parts(source, 0, mode, "strict.yaml", settings,
                                                core.long, runner)
    for kind, file in (("labels", "labels.json"), ("shell-labels", "shells.json"),
                       ("words", "words.json")):
        segmented, _ = step_nodes.segment(source, workspace, kind, file, settings, core.long,
                                          runner)
        workspace = steps.workspace_reference(settings, 0, workspace["asset_id"],
                                              runner=runner)[0]
    anchors = inputs / "anchors.json"
    anchors.write_text("{}", encoding="utf-8")
    plan, _ = step_nodes.make_plan([workspace, segmented, None], "anchors.json", settings,
                                   core.long, runner)
    plan, _ = step_nodes.assemble(plan, "strict.yaml", settings, core.long, runner)
    plan, _, _ = step_nodes.validate(plan, "strict.yaml", settings, core.long, runner)
    refused(lambda: step_nodes.export(plan, "Hero", "strict.yaml", settings, core.long, runner),
            "파이프라인이 내보내기를 거부했습니다")
    approve_all(out, "plan", ASSEMBLY)
    plan = step_nodes.check_step(plan, settings, runner)
    step_nodes.export(plan, "Hero", "strict.yaml", settings, core.long, runner)
    for which in steps.ANALYSES:
        refused(lambda which=which: step_nodes.analyse(
            which, source, 0, "labels.json", settings, core_long(core.seen)), "Blender")

    assert {arguments[0] for arguments in core.seen} == {
        "extract", "segment", "plan", "assemble", "validate", "export",
        "texture-contamination", "face"}
    assert {arguments[0] for arguments in told} == {"reviews"}     # the nodes only ask
    for arguments in (*core.seen, *told):
        for word in FORBIDDEN:
            assert not [argument for argument in arguments
                        if argument == word or argument.startswith(word + "=")], arguments
        assert not [argument for argument in arguments if argument.startswith("--allow")]
        if arguments[0] == "plan":
            assert "--require-pose-profile" in arguments and "--keep-assembled" in arguments
            assert not option(arguments, "--config")          # no file can relax the gate
        if arguments[0] == "export":
            assert "--require-validated" in arguments
        if arguments[0] == "extract":
            assert "--keep-unchanged" in arguments
        if arguments[0] == "assemble":
            assert "--keep-assembled" in arguments
        if arguments[0] in ("texture-contamination", "face"):
            assert arguments[1] in ("inspect", "diagnose")    # nothing that repairs
            assert Path(option(arguments, "--output-root")) == out / "analysis"
        # Every path a command is given lies under an input root or an output root.
        for argument in arguments[1:]:
            value = argument.split("=", 1)[-1]
            if Path(value).is_absolute():
                assert inputs in Path(value).parents or out in (Path(value), *Path(value).parents)
    # And the source file is what it was.
    assert (inputs / "hero.fbx").read_bytes() == b"a character"


# --- extract -------------------------------------------------------------------------------

def test_extract_gives_a_workspace_reference_and_a_pose_to_review_is_no_error(
        out: Path, inputs: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(pose="needs_review")
    reference, said = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                               runner=in_process)
    asset = "asset-" + source["sha256"][:16]
    assert reference == {
        "kind": "modularcharacter.workspace", "version": "1.0", "output_root": 0,
        "asset_id": asset, "manifest_sha256": sha(out / asset / "manifest.json"),
        "parts_from": "extraction", "state": "review_required", "waiting": 1,
        "source_sha256": source["sha256"], "derived_from": None, "pose": "needs_review",
        "part_count": 2, "segmentation": None}
    assert json.loads(json.dumps(reference)) == reference          # nothing but JSON
    assert core.seen == [["extract", str(inputs / "hero.fbx"), "--json", "--keep-unchanged",
                          f"--output-root={out}"]]
    assert f"작업 폴더 {asset}: 파트 2개" in said and "사람의 검토가 필요합니다" in said
    assert "아무것도 승인하지 않으며" in said
    # The gate stops there, and says where the request is decided.
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        step_nodes.check_step(reference, settings, in_process)
    assert "이 작업 폴더는 넘길 수 없습니다" in str(closed.value)
    assert "단계별 작업" in str(closed.value) and "review-" in str(closed.value)
    # A person approves in the panel; the gate then passes the workspace as it is now.
    approve_all(out, "workspace", asset)
    passed = step_nodes.check_step(reference, settings, in_process)
    assert passed["state"] == "approved" and passed["waiting"] == 0
    # Queued again, nothing is extracted anew: that would end the approval.
    again, said = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                           runner=in_process)
    assert again == passed and "다시 추출하지 않았습니다" in said
    assert (out / asset / "approvals.json").is_file()

    node = step_nodes.ModularCharacterExtractParts
    assert node.RETURN_TYPES == (nodes.WORKSPACE_TYPE, "STRING", "STRING")
    assert node.INPUT_TYPES()["required"]["mode"][0] == [step_nodes.NO_MODE, *pipeline.MODES]


def test_extract_is_given_only_what_lies_under_the_roots(out: Path, inputs: Path,
                                                         tmp_path: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    outside = tmp_path / "elsewhere.yaml"
    outside.write_text("export:\n  require_validated: false\n", encoding="utf-8")

    def extract(**changes):
        given = {"source": source, "output_root": 0, "mode": step_nodes.NO_MODE,
                 "config_file": "", **changes}
        return step_nodes.extract_parts(given["source"], given["output_root"], given["mode"],
                                        given["config_file"], settings, never, never)

    refused(lambda: extract(config_file=str(outside)), "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: extract(config_file="../elsewhere.yaml"), "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: extract(config_file="labels.json"), "labels.json")     # not a config
    refused(lambda: extract(output_root=3), "")
    refused(lambda: extract(output_root=str(out)), "")       # a number, never a path
    refused(lambda: extract(mode="--allow-unknown-pose"), "mode")
    refused(lambda: extract(source={**source, "path": "../elsewhere.fbx"}), "")
    refused(lambda: extract(source=None), "")
    (inputs / "hero.fbx").write_bytes(b"another character")
    refused(lambda: extract(), "참조가 가리키던 파일이 바뀌었거나 없어졌습니다")
    assert list(out.iterdir()) == []


def test_what_core_answers_to_a_step_is_read_and_not_guessed(out: Path, inputs: Path,
                                                             no_blender: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)

    def answering(code: int, out_text: str, err: str = ""):
        return lambda *_: (code, out_text, err)

    def extract(long):
        return step_nodes.extract_parts(source, 0, settings=settings, long=long, runner=never)

    # Core's real `extract`, in this process: the Blender it is told of is not there.
    said = refused(lambda: extract(core_long()), "Blender를 찾지 못했습니다")
    assert "BLENDER_BIN does not point to a file" in said
    # A pipeline from before `--json` of the steps, and one that printed no JSON.
    refused(lambda: extract(answering(0, json.dumps({"status": "completed"}))),
            "파이프라인을 새 버전으로")
    refused(lambda: extract(answering(0, "Workspace: somewhere")), "")
    failed = cli.step_result("extract", 1, {"failure": ("blender_failed", "It crashed.")})
    assert "It crashed." in refused(lambda: extract(answering(1, json.dumps(failed))),
                                    "일을 마치지 못했습니다")
    # A workspace Core says it wrote somewhere else is not taken.
    elsewhere = cli.step_result("extract", 0, {"workspace": str(inputs), "result": "passed"})
    refused(lambda: extract(answering(0, json.dumps(elsewhere))), "")
    assert list(out.iterdir()) == []


# --- segment -------------------------------------------------------------------------------

def test_segment_cuts_the_parts_in_the_workspace_and_does_not_cut_them_again(
        out: Path, inputs: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore()
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    reference, said = step_nodes.segment(source, workspace, "labels", "labels.json", settings,
                                         core.long, in_process)
    folder = out / workspace["asset_id"]
    assert core.seen[-1] == ["segment", str(inputs / "hero.fbx"), f"--job-workspace={folder}",
                             "--labels", str(inputs / "labels.json"), "--separate"]
    assert reference["parts_from"] == "segmentation" and reference["state"] == "clear"
    assert reference["segmentation"] == {"status": "completed", "parts": 1, "open_shells": 0}
    assert "body 120" in said and "사람의 검토가 필요합니다" not in said
    # The same file and labels, the parts unchanged: nothing is started.
    again, said = step_nodes.segment(source, reference, "labels", "labels.json", settings,
                                     never, in_process)
    assert again == reference and "다시 분할하지 않았습니다" in said
    # Other labels are another segmentation; the unit of a shell file is the file's own.
    shells, _ = step_nodes.segment(source, reference, "shell-labels", "shells.json", settings,
                                   core.long, in_process)
    assert core.seen[-1][3:] == ["--shell-labels", str(inputs / "shells.json"),
                                 "--shell-unit", "raw", "--separate"]
    assert shells["segmentation"]["parts"] == 1
    # A part that is no longer the file the segmentation wrote: it is cut again.
    (folder / "segmentation" / "body.blend").write_bytes(b"edited")
    step_nodes.segment(source, shells, "shell-labels", "shells.json", settings, core.long,
                       in_process)
    assert started(core).count("segment") == 3

    refused(lambda: step_nodes.segment(source, shells, "labels", "../labels.json", settings,
                                       never, in_process), "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: step_nodes.segment(source, shells, "everything", "labels.json", settings,
                                       never, in_process), "labels, shell-labels, words")
    other = inputs / "other.fbx"
    other.write_bytes(b"another character")
    refused(lambda: step_nodes.segment(nodes.load_character("other.fbx", settings), shells,
                                       "labels", "labels.json", settings, never, in_process),
            "other.fbx")
    refused(lambda: step_nodes.segment(source, None, "labels", "labels.json", settings, never,
                                       in_process), "")


def test_words_leave_shells_for_a_person_and_such_a_workspace_is_not_planned(
        out: Path, inputs: Path) -> None:
    """The vote of local models is a STAND-IN here: no model is asked. What is
    shown is that a workspace whose vote left shells open goes no further."""
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(vote=(7, 4))
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    reference, said = step_nodes.segment(source, workspace, "words", "words.json", settings,
                                         core.long, in_process)
    assert core.seen[-1][3:] == ["--sam2-text", str(inputs / "words.json"), "--unmasked-label",
                                 "unknown", "--shell-vote", "--shell-unit", "raw", "--separate"]
    assert reference["segmentation"]["open_shells"] == 3
    assert "7개 가운데 3개" in said and "shell-labels-voted.json" in said
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        step_nodes.check_step(reference, settings, in_process)
    assert "라벨이 정해지지 않은 조각(shell)이 3개" in str(closed.value)
    refused(lambda: step_nodes.make_plan([reference], "", settings, never, in_process),
            "라벨이 정해지지 않은")
    assert "plan" not in started(core)
    # A segmentation that made no parts is an error nobody can approve.
    report = out / workspace["asset_id"] / "segmentation" / "segmentation-report.json"

    def failing(command, given, seconds, host, watch):
        written = json.loads(report.read_text(encoding="utf-8"))
        written.update(status="failed", review_reasons=["source_changed"])
        written["separation"] = {"status": "not_run", "parts": []}
        report.write_text(json.dumps(written), encoding="utf-8")
        return 1, "Segmentation: failed\n", ""

    refused(lambda: step_nodes.segment(source, reference, "labels", "labels.json", settings,
                                       failing, in_process), "source_changed")
    refused(lambda: step_nodes.segment(
        source, steps.workspace_reference(settings, 0, workspace["asset_id"],
                                          runner=in_process)[0],
        "shell-labels", "shells.json", settings,
        lambda *_: (2, "", "error: --shell-labels: not a label file\n"), in_process),
        "not a label file")


# --- plan, assemble, validate, export ------------------------------------------------------

def test_a_plan_whose_parts_wait_for_review_is_passed_on_and_nothing_is_assembled_from_it(
        out: Path, inputs: Path, no_blender: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(pose="needs_review")
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    # Planned before anybody approved: Core's gate rejects the parts. No error.
    plan, said = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    folder = out / "assemblies" / ASSEMBLY
    assert plan == {
        "kind": "modularcharacter.plan", "version": "1.0", "output_root": 0,
        "assembly_id": ASSEMBLY, "plan_sha256": sha(folder / "assembly-plan.json"),
        "status": "rejected", "state": "review_required", "waiting": 1, "validation": None,
        "assets": [workspace["asset_id"]], "exported": False}
    assert core.seen[-1] == ["plan", str(out / workspace["asset_id"]),
                             f"--target={out / workspace['asset_id']}", "--json",
                             "--keep-assembled", "--require-pose-profile",
                             f"--output-root={out}"]
    assert texts.text("plan_status", "rejected") in said
    assert "pose_not_validated" in said and "사람의 검토가 필요합니다" in said
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(plan, settings, in_process)
    for step in (step_nodes.assemble, step_nodes.validate, step_nodes.export):
        refused(lambda step=step: step(plan, settings=settings, long=never, runner=in_process),
                "아직 이 단계에 올 상태가 아닙니다")
    # Approved in the panel, as a request of the plan.
    approve_all(out, "plan", ASSEMBLY)
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        step_nodes.check_step(plan, settings, in_process)       # approved, and still rejected
    assert "다시 만들어지지 않았습니다" in str(closed.value)
    # The workspace changed nothing, so its reference still holds; planned again, the
    # parts are accepted on the approval, and the old plan reference is stale.
    again, said = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    assert again["status"] == "planned" and again["state"] == "approved"
    assert step_nodes.check_step(again, settings, in_process) == again
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        step_nodes.check_step(plan, settings, in_process)
    assert "stale_reference" in str(closed.value)
    refused(lambda: step_nodes.assemble(plan, settings=settings, long=never,
                                        runner=in_process), "참조가 가리키던 파일이 바뀌었거나 없어졌습니다")


def test_the_chain_from_a_plan_to_an_export_that_waits_for_a_person(
        out: Path, inputs: Path, no_blender: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(validation=NEEDS_REVIEW)
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    plan, _ = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    assert plan["status"] == "planned" and plan["state"] == "clear"
    # A step is given the plan as it is now, and only one in a status it takes.
    refused(lambda: step_nodes.validate(plan, settings=settings, long=never,
                                        runner=in_process), "아직 이 단계에 올 상태가 아닙니다")
    refused(lambda: step_nodes.export(plan, settings=settings, long=never, runner=in_process),
            "아직 이 단계에 올 상태가 아닙니다")
    assembled, said = step_nodes.assemble(plan, "", settings, core.long, in_process)
    folder = out / "assemblies" / ASSEMBLY
    assert core.seen[-1] == ["assemble", str(folder / "assembly-plan.json"), "--json",
                             "--keep-assembled", f"--output-root={out}"]
    assert assembled["status"] == "assembled" and "다시 조립하지 않았습니다" not in said
    refused(lambda: step_nodes.validate(plan, settings=settings, long=never,
                                        runner=in_process), "참조가 가리키던 파일이 바뀌었거나 없어졌습니다")   # stale

    validated, said, view = step_nodes.validate(assembled, "", settings, core.long, in_process)
    assert core.seen[-1] == ["validate", str(folder / "assembly-plan.json"), "--json",
                             "--review-pictures", f"--output-root={out}"]
    assert validated["state"] == "review_required" and validated["validation"] == "needs_review"
    assert validated["status"] == "assembled" and validated["waiting"] == 1
    assert "seams" in said and SEAMS[0] in said and "사람의 검토가 필요합니다" in said
    assert view["result"] == "needs_review" and len(view["pictures"]) == 3
    assert {check["check"]: check["result"] for check in view["checks"]} == {
        "structure": "passed", "seams": "needs_review"}
    seams = next(check for check in view["checks"] if check["check"] == "seams")
    assert seams["approvable"] and "seams.png" in seams["pictures"]

    # Core's own gate refuses the export, whatever the configuration says.
    relaxed = inputs / "relaxed.yaml"
    relaxed.write_text("export:\n  require_validated: false\n", encoding="utf-8")
    said = refused(lambda: step_nodes.export(validated, "Hero", "relaxed.yaml", settings,
                                             core.long, in_process), "파이프라인이 내보내기를 거부했습니다")
    assert "is not validated" in said and not (folder / "export").exists()
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(validated, settings, in_process)

    # The panel shows the plan under the steps of its root, with the pictures beside it.
    served = routes_of(out)
    [listed] = [root for root in served.runs(call()).body["roots"]]
    items = {item["id"]: item for item in listed["steps"]["items"]}
    assert items[ASSEMBLY]["kind"] == "plan" and items[ASSEMBLY]["waiting"] == 1
    assert items[workspace["asset_id"]]["state"] == "clear"
    where = {"root": 0, "run": ASSEMBLY, "scope": "plan"}
    reply = served.reviews(call(where))
    assert reply.status == 200 and reply.body["scope"] == "plan"
    [request] = reply.body["listing"]["requests"]
    picture = served.picture(call({**where, "request": request["request_id"],
                                   "name": "seams.png"}))
    assert picture.status == 200 and picture.file == folder / "review" / "validation" / "seams.png"
    # The same ID asked for as a run or as a workspace is not found.
    assert served.reviews(call({"root": 0, "run": ASSEMBLY})).status == 404
    assert served.reviews(call({**where, "scope": "workspace"})).status == 404
    assert served.reviews(call({**where, "scope": "everything"})).status == 400
    reply = served.decision(call(body={**where, "request_id": request["request_id"],
                                       "decision": "approve", "reviewer": "Kim",
                                       "comment": "the seam is fine", "kind": "development"}))
    assert reply.status == 200 and reply.body["record"]["kind"] == "human"
    assert reply.body["run_state"] == "approved"

    passed = step_nodes.check_step(validated, settings, in_process)
    assert passed["state"] == "approved" and passed["status"] == "assembled"
    # Queued again from the top: nothing is planned, assembled or cut anew.
    before = len(core.seen)
    again, said = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    assert again == passed and "그대로 두었습니다" in said
    again, said = step_nodes.assemble(again, "", settings, core.long, in_process)
    assert again == passed and "다시 조립하지 않았습니다" in said
    assert started(core)[before:] == ["plan", "assemble"]
    info = step_nodes.export(passed, "Hero", "", settings, core.long, in_process)
    assert core.seen[-1] == ["export", str(folder / "assembly-plan.json"), "--json",
                             "--require-validated", f"--output-root={out}", "--name=Hero"]
    assert info["folder"] == str(folder / "export") and info["validated"] is False
    assert info["summary"]["validation_approvals"] == ["seams"]
    assert "validated: false" in "\n".join(nodes.export_lines(info))
    # A name is one argument of its own (`--name=...`), and text without control marks.
    refused(lambda: step_nodes.export(passed, "He\nro", "", settings, never, in_process),
            "name")
    refused(lambda: step_nodes.export(passed, "H" * 500, "", settings, never, in_process),
            "name")


def test_what_nobody_can_approve_is_an_error_and_never_a_reference(
        out: Path, inputs: Path) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(validation={"structure": "failed", "findings": {"structure": ["None."]},
                                "result": "failed"})
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    plan, _ = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    plan, _ = step_nodes.assemble(plan, "", settings, core.long, in_process)
    said = refused(lambda: step_nodes.validate(plan, "", settings, core.long, in_process),
                   "검증이 실패했습니다")
    assert "structure" in said
    current = steps.plan_reference(settings, 0, ASSEMBLY, in_process)[0]
    assert current["state"] == "failed"
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(current, settings, in_process)

    # A plan the gate rejected for what is no review.
    path = out / "assemblies" / ASSEMBLY / "assembly-plan.json"

    def rejecting(command, given, seconds, host, watch):
        written = json.loads(path.read_text(encoding="utf-8"))
        written.update(status="rejected", validation={})
        written["parts"][0].update(accepted=False, reason_codes=["category_unknown"])
        path.write_text(json.dumps(written), encoding="utf-8")
        return FakeCore._said("plan", 1, plan=str(path), assembly_id=ASSEMBLY,
                              result="rejected")

    said = refused(lambda: step_nodes.make_plan([workspace], "", settings, rejecting,
                                                in_process), "호환성 관문이 파트를 거부했고")
    assert "category_unknown" in said


def test_a_plan_made_without_requiring_pose_profiles_is_not_acted_on(
        out: Path, inputs: Path) -> None:
    """Such a plan is one a person made in a terminal with `--allow-unknown-pose`
    or a configuration; the nodes never make one. Here the stand-in writes it."""
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore()
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    plan, _ = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    path = out / "assemblies" / ASSEMBLY / "assembly-plan.json"
    for policy in ({"require_pose_profile": False, "experimental_override": True},
                   {"require_pose_profile": True, "experimental_override": True}, None):
        written = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**written, "policy": policy}), encoding="utf-8")
        relaxed = steps.plan_reference(settings, 0, ASSEMBLY, in_process)[0]
        for step in (step_nodes.assemble, step_nodes.validate, step_nodes.export):
            refused(lambda step=step, relaxed=relaxed: step(relaxed, settings=settings,
                                                            long=never, runner=in_process),
                    "자세 프로필")
        with pytest.raises(nodes.ReviewGateClosed) as closed:
            step_nodes.check_step(relaxed, settings, in_process)
        assert "자세 프로필" in str(closed.value)

    def relaxing(command, given, seconds, host, watch):
        return core.long([argument for argument in command
                          if argument != "--require-pose-profile"], given, seconds, host, watch)

    path.unlink()
    refused(lambda: step_nodes.make_plan([workspace], "", settings, relaxing, in_process),
            "자세 프로필")


def test_plan_takes_workspaces_of_one_root_and_references_that_still_hold(
        out: Path, inputs: Path, tmp_path: Path) -> None:
    second = (tmp_path / "second").resolve()
    second.mkdir()
    settings = known(out, inputs, output_roots=(out, second))
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore()
    first, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                        runner=in_process)
    other, _ = step_nodes.extract_parts(source, 1, settings=settings, long=core.long,
                                        runner=in_process)
    refused(lambda: step_nodes.make_plan([first, other], "", settings, never, in_process),
            "one output root")
    refused(lambda: step_nodes.make_plan([None, None], "", settings, never, in_process), "")
    refused(lambda: step_nodes.make_plan([first], "../anchors.json", settings, never,
                                         in_process), "입력 폴더(input_roots) 아래에 있지 않아")
    for broken in ({}, "text", {**first, "kind": "modularcharacter.plan"},
                   {**first, "asset_id": "../.."}, {**first, "asset_id": "runs"},
                   {**first, "output_root": 7}, {**first, "output_root": "0"},
                   {**first, "parts_from": "anything"}, {**first, "version": "2.0"}):
        refused(lambda broken=broken: step_nodes.make_plan([broken], "", settings, never,
                                                           in_process), "")
    # The manifest changed since: what the reference said may no longer be so.
    manifest = out / first["asset_id"] / "manifest.json"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    refused(lambda: step_nodes.make_plan([first], "", settings, never, in_process),
            "참조가 가리키던 파일이 바뀌었거나 없어졌습니다")
    # A reference that says `clear` opens nothing by itself, and a forged one neither.
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step(first, settings, in_process)
    with pytest.raises(nodes.ReviewGateClosed):
        step_nodes.check_step({**other, "output_root": 0, "state": "approved"}, settings, in_process)
    assert "plan" not in started(core)


# --- the gate ------------------------------------------------------------------------------

def test_the_gate_takes_a_workspace_and_a_plan_and_every_one_given_has_to_pass(
        out: Path, inputs: Path, monkeypatch) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    core = FakeCore(validation=NEEDS_REVIEW)
    workspace, _ = step_nodes.extract_parts(source, 0, settings=settings, long=core.long,
                                            runner=in_process)
    plan, _ = step_nodes.make_plan([workspace], "", settings, core.long, in_process)
    monkeypatch.setattr(step_nodes, "load", lambda: settings)
    monkeypatch.setattr(step_nodes.check_step, "__defaults__", (None, in_process, None))
    gate = step_nodes.ModularCharacterStepGate()
    assert gate.RETURN_TYPES == (nodes.WORKSPACE_TYPE, nodes.PLAN_TYPE)
    assert gate.INPUT_TYPES() == {"required": {}, "optional": {
        "workspace": (nodes.WORKSPACE_TYPE, {"forceInput": True}),
        "plan": (nodes.PLAN_TYPE, {"forceInput": True})}}
    # An output whose input was not given is empty: no reference.
    assert gate.check(workspace=workspace) == (workspace, None)
    assert gate.check(workspace=workspace, plan=plan) == (workspace, plan)
    assembled, _ = step_nodes.assemble(plan, "", settings, core.long, in_process)
    waiting, _, _ = step_nodes.validate(assembled, "", settings, core.long, in_process)
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        gate.check(workspace=workspace, plan=waiting)
    assert "이 계획은 넘길 수 없습니다" in str(closed.value)
    with pytest.raises(nodes.ReviewGateClosed):
        gate.check(plan=plan)                                  # stale
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        gate.check()                                           # nothing given: closed
    assert "확인할 것이 없습니다" in str(closed.value)
    with pytest.raises(nodes.ReviewGateClosed):
        gate.check(workspace=waiting)                          # a plan is not a workspace
    with pytest.raises(nodes.ReviewGateClosed):
        gate.check(plan=workspace)                             # nor a workspace a plan
    # The gate of the runs is what it was: it takes no workspace and no plan.
    assert set(nodes.ModularCharacterReviewGate.INPUT_TYPES()["optional"]) == {"run_folder",
                                                                               "run"}
    assert nodes.ModularCharacterReviewGate.RETURN_TYPES == ("STRING", nodes.RUN_TYPE)


# --- the nodes that only measure -----------------------------------------------------------

def test_face_diagnosis_says_that_its_model_is_missing_as_core_says_it(
        out: Path, inputs: Path, tmp_path: Path, monkeypatch) -> None:
    """Core's real `face diagnose` in this process. It looks for its model before
    it starts Blender, so a file that only stands where a Blender would be is
    enough to hear its answer. No model is installed here and none is asked."""
    stand_in = tmp_path / "blender-stand-in"
    stand_in.write_bytes(b"not a program")
    monkeypatch.setenv("BLENDER_BIN", str(stand_in))
    monkeypatch.delenv(face_landmarks.PYTHON_VARIABLE, raising=False)
    monkeypatch.delenv(face_landmarks.MODEL_VARIABLE, raising=False)
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    seen: list = []
    said = refused(lambda: step_nodes.analyse("face", source, 0, settings=settings,
                                              long=core_long(seen)), "모델")
    assert face_landmarks.PYTHON_VARIABLE in said or face_landmarks.MODEL_VARIABLE in said
    assert seen == [["face", "diagnose", str(inputs / "hero.fbx"),
                     f"--output-root={out / 'analysis'}"]]
    # What it wrote is apart from the asset workspaces, and the source is what it was.
    assert [path.name for path in out.iterdir()] == ["analysis"]
    assert (inputs / "hero.fbx").read_bytes() == b"a character"
    assert routes_of(out).runs(call()).body["roots"][0]["steps"]["items"] == []


def test_a_measurement_is_a_text_and_a_report_and_starts_nothing_else(
        out: Path, inputs: Path) -> None:
    """The report is a STAND-IN: `texture-contamination inspect` needs Blender."""
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    asset = "asset-" + source["sha256"][:16]
    seen: list = []

    def measuring(status: str, sha256: str = source["sha256"]):
        def long(command, given, seconds, host, watch):
            seen.append(list(command[3:]))
            folder = out / "analysis" / asset / "texture-contamination"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "texture-contamination.json").write_text(json.dumps({
                "source": {"sha256": sha256}, "status": status,
                "review_required": status != "completed",
                "review_reasons": ["skin_on_cloth"] if status == "needs_review" else []}),
                encoding="utf-8")
            return (0 if status == "completed" else 1,
                    f"Texture contamination: {status}\n  2 regions look painted over.\n"
                    f"Report: {folder / 'texture-contamination.json'}\n", "")
        return long

    said, found = step_nodes.analyse("contamination", source, 0, "labels.json", settings,
                                     measuring("needs_review"))
    assert seen == [["texture-contamination", "inspect", str(inputs / "hero.fbx"),
                     f"--output-root={out / 'analysis'}",
                     f"--labels={inputs / 'labels.json'}"]]
    assert found["status"] == "needs_review" and found["review_required"] is True
    assert found["report_path"] == str(
        out / "analysis" / asset / "texture-contamination" / "texture-contamination.json")
    assert "텍스처 오염 검사" in said and "2 regions look painted over." in said
    assert "skin_on_cloth" in said and "아무것도 고치거나 다시 칠하지 않았고" in said
    refused(lambda: step_nodes.analyse("contamination", source, 0, "labels.json", settings,
                                       measuring("failed")), "검사가 실패했습니다")
    refused(lambda: step_nodes.analyse("contamination", source, 0, "labels.json", settings,
                                       measuring("completed", "0" * 64)), "")
    refused(lambda: step_nodes.analyse("contamination", source, 0, "", settings, never), "")
    refused(lambda: step_nodes.analyse("contamination", source, 0, "../labels.json", settings,
                                       never), "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: step_nodes.analyse("contamination", source, 5, "labels.json", settings,
                                       never), "")
    node = step_nodes.ModularCharacterDetectContamination
    assert node.RETURN_TYPES == ("STRING", "STRING", "STRING", nodes.SOURCE_TYPE)
    assert set(node.INPUT_TYPES()["required"]) == {"source", "labels_file", "output_root"}
    assert set(step_nodes.ModularCharacterFaceDiagnosis.INPUT_TYPES()["required"]) == {
        "source", "output_root"}


# --- the routes and the list ---------------------------------------------------------------

def test_a_step_is_named_by_root_scope_and_id_and_nothing_else_is_reached(
        out: Path, inputs: Path, tmp_path: Path) -> None:
    settings = known(out, inputs)
    write_workspace(out)
    outside = (tmp_path / "outside").resolve()
    write_workspace(outside)
    for identity in ("..", "../outside", "runs", "assemblies", "", "a/b", "a\\b",
                     str(outside / ("asset-" + "a" * 16)), None, 3):
        for kind in ("workspace", "plan"):
            with pytest.raises(service.Problem) as problem:
                service.locate_item(settings, 0, identity, kind)
            assert problem.value.reason in ("bad_input", "not_found"), (identity, kind)
    with pytest.raises(service.Problem) as problem:
        service.locate_item(settings, 0, "asset-" + "a" * 16, "anything")
    assert problem.value.reason == "bad_input"
    assert service.kind_of(None) == service.kind_of("") == "run"
    found = service.locate_item(settings, 0, "asset-" + "a" * 16, "workspace")
    assert found == out / ("asset-" + "a" * 16)
    assert service.target_of("workspace", found) == ["--workspace", str(found)]
    assert service.target_of("plan", found) == ["--plan", str(found / "assembly-plan.json")]
    assert service.target_of("run", found) == [str(found)]
    # A pipeline that does not list steps gives none, and why; the runs are still listed.
    older = service.list_steps(settings, out, lambda *_: (2, json.dumps(
        {"status": "error", "reason": "bad_input", "message": "unrecognized arguments"}), ""))
    assert older["items"] == [] and older["problem"]
    listed = service.list_steps(settings, out, in_process, limit=0)
    assert listed["items"] == [] and listed["more"] == 1
