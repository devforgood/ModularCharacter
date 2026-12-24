"""The ComfyUI nodes that start pipeline work, without ComfyUI and without Blender.

What kind of test each is:

- Most run the extension's real Python and Core's real commands in this process
  (`in_process`), on files built by hand. Where a stage of a run would start
  Blender, the stage is a stand-in that stops the run, and the test says so.
- Some give the adapter a stand-in for the long command (`long=`) to see what
  it would start and how it reads an answer. Those show the adapter, not Core.
- A few go through a real process of `python -m modularcharacter`, on a path
  that ends before any stage could start Blender.
- Stopping a process is tried on a stand-in command that starts a child of its
  own, as Core starts Blender.

Nothing here starts ComfyUI or Blender. That ComfyUI loads these nodes, shows
their texts, and interrupts them is not shown by any of this.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from test_comfyui_review_extension import (
    PACKAGE, by_check, call, in_process, routes_of, settings_of,
)
from test_review_requests import ASSEMBLY, gate_run, validation_run, write

import modularcharacter_review as extension
from modularcharacter import cli, run_cli
from modularcharacter.core import running
from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter_review import nodes, pipeline, service, texts
from modularcharacter_review.settings import Settings, load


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
    return folder


def known(out: Path, inputs: Path, **changes) -> Settings:
    return settings_of(out, input_roots=(inputs,), **changes)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def core_long(seen: list | None = None):
    """Core's command in this process, in place of starting one: what `run_long`
    would have been given, and what Core answers."""
    def long(command, settings, seconds, host, watch):
        assert list(command[:3]) == [settings.python, "-m", "modularcharacter"]
        if seen is not None:
            seen.append(list(command[3:]))
        return in_process(command[3:], settings)
    return long


def never(*_):
    raise AssertionError("nothing was to be started")


def refused(action, reason_text: str) -> str:
    with pytest.raises(nodes.NodeError) as error:
        action()
    assert reason_text in str(error.value), str(error.value)
    return str(error.value)


# --- the package and what it holds together with Core --------------------------------------

def test_the_package_lists_the_nodes_and_none_approves() -> None:
    assert set(extension.NODE_CLASS_MAPPINGS) == {
        "ModularCharacterReviewGate", "ModularCharacterLoadCharacter",
        "ModularCharacterAssetInfo", "ModularCharacterPrepareCharacter",
        "ModularCharacterContinueRun", "ModularCharacterExportInfo"}
    assert set(extension.NODE_DISPLAY_NAME_MAPPINGS) == set(extension.NODE_CLASS_MAPPINGS)
    for name, node in extension.NODE_CLASS_MAPPINGS.items():
        assert node.CATEGORY == "ModularCharacter" and callable(getattr(node, node.FUNCTION))
        assert len(node.RETURN_TYPES) == len(node.RETURN_NAMES), name
        declared = node.INPUT_TYPES()
        assert set(declared) <= {"required", "optional"}, name
        for group in declared.values():
            for field, (kind, options) in group.items():
                if isinstance(kind, list):
                    assert all(isinstance(choice, str) for choice in kind), field
                elif kind in (nodes.SOURCE_TYPE, nodes.RUN_TYPE):
                    assert options == {"forceInput": True}, field    # a link, never a widget
                else:
                    assert kind in ("STRING", "INT") and "default" in options, field
        assert "approv" not in name.lower() and "decide" not in name.lower()
        assert "ModularCharacter" in extension.NODE_DISPLAY_NAME_MAPPINGS[name]
    # Nothing in the nodes or their adapter records a decision, relaxes the export,
    # or passes on text as extra arguments.
    for name in ("nodes.py", "pipeline.py"):
        source = (PACKAGE / name).read_text(encoding="utf-8")
        for word in ('"decide"', "decide(", "ResumeJobs", "allow-unvalidated", '"approve"',
                     "--allow", "shell=True", "shlex"):
            assert word not in source, (name, word)
    # Only the three nodes whose answer lies in files behind a link ask every time.
    always = {name for name, node in extension.NODE_CLASS_MAPPINGS.items()
              if hasattr(node, "IS_CHANGED") and node.IS_CHANGED() != node.IS_CHANGED()}
    assert always == {"ModularCharacterReviewGate", "ModularCharacterContinueRun",
                      "ModularCharacterExportInfo"}


def test_what_the_adapter_names_of_core_is_what_core_has() -> None:
    assert pipeline.ASSET_EXTENSIONS == (*IMPORT_EXTENSIONS, ".blend")
    assert pipeline.STAGES == run_cli.STAGES
    assert set(pipeline.LABEL_KINDS) == set(run_cli.LABEL_OPTIONS)
    assert pipeline.INSPECTION_NAME == cli.INSPECTION_NAME
    assert pipeline.EXPORT_MANIFEST == f"{cli.EXPORT_DIR}/{cli.EXPORT_MANIFEST_NAME}"
    parser = run_cli.build_parser()
    options = {option for action in parser._actions for option in action.option_strings}
    assert {"--name", "--mode", "--config", "--output-root", "--json",
            *(f"--segment-{kind}" for kind in pipeline.LABEL_KINDS)} <= options
    assert tuple(parser._option_string_actions["--mode"].choices) == pipeline.MODES


def test_every_reason_a_node_can_fail_for_has_a_korean_sentence() -> None:
    reasons = set()
    for name in ("pipeline.py", "service.py"):
        reasons |= set(re.findall(r'Problem\(\s*"(\w+)"',
                                  (PACKAGE / name).read_text(encoding="utf-8")))
    reasons |= {"interrupted", "blender_not_found", "unknown"}
    assert len(reasons) > 15
    known_texts = texts.texts()["node_error"]
    assert sorted(reasons - set(known_texts)) == []
    problem = service.Problem("never_heard_of", "English detail.", 400)
    assert "never_heard_of" in nodes.problem_text(problem)
    assert nodes.problem_text(problem).endswith("English detail.")
    assert any("\uac00" <= letter <= "\ud7a3" for letter in nodes.problem_text(problem))


def test_input_roots_and_the_timeout_are_settings_that_open_nothing_by_default(
    tmp_path: Path, inputs: Path,
) -> None:
    path = tmp_path / "settings.json"
    environ = {"MODULARCHARACTER_REVIEW_SETTINGS": str(path)}
    assert load(environ).input_roots == () and load(environ).run_timeout_seconds == 7200
    path.write_text(json.dumps({"input_roots": [str(inputs), "relative", str(inputs)],
                                "run_timeout_seconds": 0}), encoding="utf-8")
    found = load(environ)
    assert found.input_roots == (inputs,) and found.run_timeout_seconds == 7200
    assert len(found.problems) == 2
    other = tmp_path / "other"
    other.mkdir()
    found = load({**environ, "MODULARCHARACTER_REVIEW_INPUT_ROOTS": str(other),
                  "MODULARCHARACTER_REVIEW_RUN_TIMEOUT_SECONDS": "90"})
    assert found.input_roots == (other.resolve(),) and found.run_timeout_seconds == 90
    example = json.loads((PACKAGE / "settings.example.json").read_text(encoding="utf-8"))
    assert isinstance(example["input_roots"], list) and example["run_timeout_seconds"] == 7200


# --- Load Character: the source reference, and which files may be read ---------------------

def test_a_source_reference_names_a_file_under_an_input_root_by_its_hash(
    out: Path, inputs: Path,
) -> None:
    settings = known(out, inputs)
    source = inputs / "hero.fbx"
    before = source.read_bytes()
    reference = nodes.load_character(str(source), settings)
    assert reference == {"kind": "modularcharacter.source", "version": "1.0", "input_root": 0,
                         "path": "hero.fbx", "file_name": "hero.fbx", "sha256": sha(source),
                         "size": len(before)}
    assert json.loads(json.dumps(reference)) == reference      # nothing but JSON
    (inputs / "sets" / "a").mkdir(parents=True)
    (inputs / "sets" / "a" / "Knight.GLB").write_bytes(b"glb")
    assert nodes.load_character("sets/a/Knight.GLB", settings)["path"] == "sets/a/Knight.GLB"
    assert pipeline.source_file(settings, reference) == source
    assert source.read_bytes() == before and list(out.iterdir()) == []     # nothing changed

    # The reference is of that content: a changed or missing file makes it stale.
    source.write_bytes(b"another character")
    with pytest.raises(service.Problem) as stale:
        pipeline.source_file(settings, reference)
    assert stale.value.reason == "stale_reference"
    source.unlink()
    with pytest.raises(service.Problem) as stale:
        pipeline.source_file(settings, reference)
    assert stale.value.reason == "stale_reference"
    for broken in (None, "hero.fbx", {}, {**reference, "kind": "modularcharacter.run"},
                   {**reference, "version": "2.0"}, {**reference, "input_root": 4},
                   {**reference, "input_root": True}, {**reference, "sha256": "abc"},
                   {key: value for key, value in reference.items() if key != "path"}):
        with pytest.raises(service.Problem) as bad:
            pipeline.source_file(settings, broken)
        assert bad.value.reason == "bad_reference", broken


def test_a_file_outside_the_input_roots_is_not_read_however_it_is_named(
    out: Path, inputs: Path, tmp_path: Path,
) -> None:
    settings = known(out, inputs)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "secret.fbx").write_bytes(b"not for a workflow")
    (out / "made.fbx").write_bytes(b"an output")
    said = refused(lambda: nodes.load_character(str(outside / "secret.fbx"), settings),
                   "입력 폴더(input_roots) 아래에 있지 않아")
    assert "secret.fbx" in said
    for given in ("../elsewhere/secret.fbx", str(inputs / ".." / "elsewhere" / "secret.fbx"),
                  str(out / "made.fbx")):
        refused(lambda given=given: nodes.load_character(given, settings),
                "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: nodes.load_character(str(inputs / "none.fbx"), settings), "찾을 수 없습니다")
    refused(lambda: nodes.load_character("", settings), "받아들일 수 없습니다")
    refused(lambda: nodes.load_character("a\x00b", settings), "받아들일 수 없습니다")
    refused(lambda: nodes.load_character(str(inputs), settings),
            "입력 폴더(input_roots) 아래에 있지 않아")       # the root itself is no file in it
    (inputs / "folder.fbx").mkdir()
    refused(lambda: nodes.load_character("folder.fbx", settings), "찾을 수 없습니다")
    (inputs / "notes.txt").write_text("x", encoding="utf-8")
    refused(lambda: nodes.load_character("notes.txt", settings), "지원하지 않는 파일 형식")
    # Without input roots nothing is read at all, wherever it lies.
    refused(lambda: nodes.load_character(str(inputs / "hero.fbx"), settings_of(out)),
            "입력 폴더가 설정되어 있지 않아")

    # A link under an input root that leads elsewhere is followed and then refused.
    link = inputs / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                              capture_output=True, check=False)
        if made.returncode != 0:
            pytest.skip("neither a symbolic link nor a junction can be made here")
    assert (link / "secret.fbx").is_file()
    refused(lambda: nodes.load_character("linked/secret.fbx", settings),
            "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: nodes.load_character(str(link / "secret.fbx"), settings),
            "입력 폴더(input_roots) 아래에 있지 않아")


def test_is_changed_of_a_node_that_names_a_file_is_of_the_file_s_content(
    out: Path, inputs: Path, monkeypatch,
) -> None:
    settings = known(out, inputs)
    monkeypatch.setattr(nodes, "load", lambda: settings)
    node = nodes.ModularCharacterLoadCharacter
    first = node.IS_CHANGED(path="hero.fbx")
    assert first == node.IS_CHANGED(path=str(inputs / "hero.fbx")) and isinstance(first, str)
    (inputs / "hero.fbx").write_bytes(b"edited")
    assert node.IS_CHANGED(path="hero.fbx") != first
    missing = node.IS_CHANGED(path="none.fbx")
    assert missing == node.IS_CHANGED(path="none.fbx") != first          # never NaN
    # The run node answers for its own two files; the source comes over a link,
    # which ComfyUI does not give to IS_CHANGED.
    (inputs / "labels.json").write_text("{}", encoding="utf-8")
    run = nodes.ModularCharacterPrepareCharacter
    plain = run.IS_CHANGED(source=None, output_root=0, segmentation_file="", config_file="")
    labelled = run.IS_CHANGED(source=None, segmentation_file="labels.json", config_file="")
    assert plain == run.IS_CHANGED(source=None) and labelled != plain
    (inputs / "labels.json").write_text('{"a": 1}', encoding="utf-8")
    assert run.IS_CHANGED(source=None, segmentation_file="labels.json") != labelled


# --- Asset Info ----------------------------------------------------------------------------

def test_asset_info_runs_inspect_once_and_reads_the_report_after(
    out: Path, inputs: Path, tmp_path: Path,
) -> None:
    blender = tmp_path / "blender.exe"
    blender.write_bytes(b"")                       # a file to find; never started
    settings = known(out, inputs, blender=str(blender))
    reference = nodes.load_character("hero.fbx", settings)
    workspace = out / ("asset-" + reference["sha256"][:16])
    report = {"schema_version": "1.4", "generated_at": "2026-12-24T00:00:00+00:00",
              "source": {"file_name": "hero.fbx", "path": None, "format": "fbx",
                         "sha256": reference["sha256"]},
              "blender": {"version": "4.5.0"},
              "scene": {"name": "Scene", "unit_system": "METRIC", "scale_length": 1.0,
                        "object_count": 3, "mesh_count": 2, "armature_count": 1,
                        "material_count": 4},
              "objects": [], "images": [{}], "actions": [],
              "warnings": ["Mesh Body has 12 loose vertices."]}
    started = []

    def inspect(command, given, seconds, host, watch):
        """In place of Core's `inspect`, which starts Blender: writes the report
        where Core writes it and prints what Core prints."""
        started.append(list(command))
        write(workspace / "inspection.json", report)
        return 0, f"Asset {workspace.name}: 2 meshes, 1 warnings.\nWorkspace: {workspace}\n", ""

    info = nodes.asset_info(reference, 0, settings, inspect)
    assert started == [[sys.executable, "-m", "modularcharacter", "inspect",
                        str(inputs / "hero.fbx"), f"--output-root={out}"]]
    assert info["inspected"] is True and info["workspace"] == str(workspace)
    assert info["report"] == report and info["report_sha256"] == sha(
        workspace / "inspection.json")
    assert info["summary"]["scene"]["mesh_count"] == 2
    assert info["summary"]["warnings"] == report["warnings"] and info["summary"][
        "blender_version"] == "4.5.0"
    # A second time the report is read: nothing is started, nothing is written.
    again = nodes.asset_info(reference, 0, settings, never)
    assert again["inspected"] is False and again["report"] == report

    # A report of another file in that place is not taken for this one's.
    write(workspace / "inspection.json", {**report, "source": {**report["source"],
                                                               "sha256": "0" * 64}})
    refused(lambda: nodes.asset_info(reference, 0, settings, lambda *_: (0, "", "")),
            "답을 읽지 못했습니다")
    # What `inspect` says when it fails is passed on; a workspace elsewhere is not read.
    refused(lambda: nodes.asset_info(reference, 0, settings, lambda *_: (
        1, "", "error: Blender exited with code 1\n")), "Blender exited with code 1")
    elsewhere = tmp_path / "elsewhere" / workspace.name
    write(elsewhere / "inspection.json", report)
    refused(lambda: nodes.asset_info(reference, 0, settings, lambda *_: (
        0, f"Workspace: {elsewhere}\n", "")), "답을 읽지 못했습니다")
    # Refused before anything is started: no Blender, a stale source, no such root.
    (workspace / "inspection.json").unlink()
    said = refused(lambda: nodes.asset_info(
        reference, 0, known(out, inputs, blender=str(tmp_path / "none.exe")), never),
        "Blender를 찾지 못했습니다")
    assert "BLENDER_BIN" in said
    refused(lambda: nodes.asset_info(reference, 5, settings, never), "찾을 수 없습니다")
    (inputs / "hero.fbx").write_bytes(b"changed")
    refused(lambda: nodes.asset_info(reference, 0, settings, never), "바뀌었거나 없어졌습니다")


# --- Prepare Character (run) ---------------------------------------------------------------

@pytest.fixture()
def stopping(monkeypatch) -> dict:
    """Core's `run` with a stand-in for its first stage, which would start
    Blender: it notes that it was called and stops the run for review."""
    seen: dict = {"calls": 0, "stop": run_cli.Stopped("needs_review", ["Stopped by the test."],
                                                      ["Look at it."])}

    def extract(sources, config, state):
        seen["calls"] += 1
        seen["marker"] = running.look(state["run_dir"])
        raise seen["stop"]

    monkeypatch.setattr(run_cli, "extract_stage", extract)
    return seen


def test_a_run_that_stops_for_review_comes_back_as_a_reference_not_an_error(
    out: Path, inputs: Path, stopping: dict,
) -> None:
    settings = known(out, inputs)
    (inputs / "labels.json").write_text("{}", encoding="utf-8")
    (inputs / "pipeline.yaml").write_text("extraction:\n  mode: materials\n", encoding="utf-8")
    source = nodes.load_character("hero.fbx", settings)
    commands: list = []
    reference = nodes.prepare(source, 0, "My Hero --blender=x", "objects", "shell-labels",
                              "labels.json", str(inputs / "pipeline.yaml"), settings,
                              core_long(commands), in_process)
    # Core was given `run` with its own options and nothing else; the name is one argument.
    assert commands == [["run", str(inputs / "hero.fbx"), "--json", f"--output-root={out}",
                         "--name=My Hero --blender=x", "--mode=objects",
                         f"--segment-shell-labels={inputs / 'labels.json'}",
                         f"--config={inputs / 'pipeline.yaml'}"]]
    assert stopping["calls"] == 1 and stopping["marker"]["alive"] is True
    [report_path] = (out / "runs").glob("*/run-report.json")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert reference == {
        "kind": "modularcharacter.run", "version": "1.0", "output_root": 0,
        "run_id": report["run_id"], "state": "review_required", "run_status": "needs_review",
        "stopped_at": "extract", "report_sha256": sha(report_path), "plan": None,
        "inputs": [{"file_name": "hero.fbx", "sha256": source["sha256"]}], "waiting": 0}
    assert json.loads(json.dumps(reference)) == reference
    assert report["invocation"]["name"] == "My Hero --blender=x"
    assert report["invocation"]["blender"] is None
    assert not (report_path.parent / "running.json").exists()
    assert nodes.run_folder_of(reference, settings) == str(report_path.parent)
    assert "검토" in nodes.run_sentence("run_ui", reference)
    # The gate takes the reference and stops the workflow; nothing was approved.
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_reference(run=reference, settings=settings, runner=in_process)
    assert report["run_id"] in str(closed.value) and "검토 필요" in str(closed.value)
    assert not list(out.rglob("approvals.json")) and not list(
        out.rglob("validation-approvals.json"))
    # Continue Run does not give a run again that is not approved.
    refused(lambda: nodes.go_on(reference, settings, never, in_process),
            "승인된 상태가 아니어서")
    assert stopping["calls"] == 1
    # The same inputs are the same run; with nothing but the source, Core's defaults.
    again = nodes.prepare(source, 0, "My Hero --blender=x", "objects", "shell-labels",
                          "labels.json", "pipeline.yaml", settings, core_long(), in_process)
    assert again["run_id"] == reference["run_id"] and stopping["calls"] == 2
    assert pipeline.changed_since(reference, again)          # the report was written anew
    assert not pipeline.changed_since(again, pipeline.refresh(settings, again, in_process)[0])
    commands.clear()
    plain = nodes.prepare(source, 0, settings=settings, long=core_long(commands),
                          runner=in_process)
    assert commands == [["run", str(inputs / "hero.fbx"), "--json", f"--output-root={out}"]]
    assert plain["run_id"] != reference["run_id"]


def test_a_run_is_given_only_files_under_input_roots_and_options_core_has(
    out: Path, inputs: Path, tmp_path: Path, stopping: dict,
) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "labels.json").write_text("{}", encoding="utf-8")
    (outside / "p.yaml").write_text("{}", encoding="utf-8")
    (inputs / "labels.json").write_text("{}", encoding="utf-8")

    def run(**options):
        return nodes.prepare(source, options.pop("output_root", 0), settings=settings,
                             long=never, runner=in_process, **options)

    refused(lambda: run(segmentation="labels", segmentation_file=str(outside / "labels.json")),
            "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: run(config_file=str(outside / "p.yaml")),
            "입력 폴더(input_roots) 아래에 있지 않아")
    refused(lambda: run(config_file="labels.json"), "지원하지 않는 파일 형식")
    refused(lambda: run(segmentation="labels", segmentation_file="hero.fbx"),
            "지원하지 않는 파일 형식")
    refused(lambda: run(segmentation="labels"), "받아들일 수 없습니다")
    refused(lambda: run(segmentation_file="labels.json"), "받아들일 수 없습니다")
    refused(lambda: run(segmentation="masks", segmentation_file="labels.json"),
            "받아들일 수 없습니다")
    refused(lambda: run(mode="--allow-unvalidated"), "받아들일 수 없습니다")
    refused(lambda: run(name="x" * 65), "받아들일 수 없습니다")
    refused(lambda: run(name="a\nb"), "받아들일 수 없습니다")
    refused(lambda: run(output_root=1), "찾을 수 없습니다")
    refused(lambda: run(output_root="../.."), "받아들일 수 없습니다")
    refused(lambda: nodes.prepare({"kind": "x"}, 0, settings=settings, long=never),
            "참조가 아니거나")
    assert stopping["calls"] == 0 and not (out / "runs").exists()


def test_a_run_that_failed_is_going_or_cannot_be_given_is_an_error_that_says_which(
    out: Path, inputs: Path, stopping: dict,
) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)

    def run(long=None):
        return nodes.prepare(source, 0, settings=settings, long=long or core_long(),
                             runner=in_process)

    first = run()
    run_dir = Path(nodes.run_folder_of(first, settings))
    # The same run is going elsewhere: Core refuses, and the node says so and not "stopped".
    marker = run_dir / "running.json"
    marker.write_text(json.dumps({
        "marker_version": "1.0", "run_id": first["run_id"], "command": "run",
        "pid": os.getpid(), "host": __import__("socket").gethostname(),
        "started_at": "2026-12-24T00:00:00+00:00", "stage": "assemble"}), encoding="utf-8")
    said = refused(run, "이미 진행 중이어서 시작하지 않았습니다")
    assert "This run is going" in said and stopping["calls"] == 1
    marker.unlink()
    # A stage that failed fails the node, with the stage and what it said.
    stopping["stop"] = run_cli.Stopped("failed", ["hero.fbx has no parts to extract."])
    said = refused(run, "실행이 실패했습니다")
    assert "extract" in said and "no parts to extract" in said and first["run_id"] in said
    # An answer that is not Core's `--json` is not guessed at.
    refused(lambda: run(lambda *_: (1, "Run x: needs_review.\n", "")), "답을 읽지 못했습니다")
    refused(lambda: run(lambda *_: (0, '{"status": "approved"}', "")), "답을 읽지 못했습니다")
    refused(lambda: run(lambda *_: (0, json.dumps({"status": "completed",
                                                   "run_id": "../../x"}), "")),
            "받아들일 수 없습니다")
    refused(lambda: run(lambda *_: (2, json.dumps({
        "status": "error", "reason": "bad_input", "message": "Input not found: x"}), "")),
            "Input not found: x")
    refused(lambda: nodes.prepare(source, 0, settings=known(out, inputs, python=None),
                                  long=pipeline.run_long), "Python이 설정되어 있지 않습니다")


def test_run_through_a_real_process_says_that_blender_is_missing(
    out: Path, inputs: Path, tmp_path: Path,
) -> None:
    """`python -m modularcharacter run --json` as a process, started and waited
    for by `run_long`. It ends before any stage: the Blender the settings name
    is not there, which Core finds when the first stage asks for it."""
    settings = known(out, inputs, blender=str(tmp_path / "no-blender.exe"))
    source = nodes.load_character("hero.fbx", settings)
    said = refused(lambda: nodes.prepare(source, 0, settings=settings),
                   "Blender를 찾지 못했습니다")
    assert "BLENDER_BIN does not point to a file" in said
    assert not list(out.rglob("run-report.json")) and not list(out.rglob("running.json"))


# --- Continue Run --------------------------------------------------------------------------

def test_continue_gives_an_approved_run_again_and_passes_a_completed_one(
    out: Path, inputs: Path, stopping: dict,
) -> None:
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    first = nodes.prepare(source, 0, "Hero", settings=settings, long=core_long(),
                          runner=in_process)
    said_approved = {"on": True}

    def reviews(arguments, given):
        """Core's own answer, with the state `approved` in place of the one it
        gives: the stand-in stage left nothing a person could approve."""
        code, printed, err = in_process(arguments, given)
        if said_approved["on"] and arguments[0] == "reviews":
            said_approved["on"] = False
            printed = json.dumps({**json.loads(printed), "state": "approved"})
        return code, printed, err

    commands: list = []
    after, started = nodes.go_on(first, settings, core_long(commands), reviews)
    run_dir = Path(nodes.run_folder_of(first, settings))
    assert commands == [["resume", str(run_dir), "--json"]] and started is True
    assert stopping["calls"] == 2                          # Core's `resume` ran the run again
    assert after["run_id"] == first["run_id"] and after["state"] == "review_required"
    assert pipeline.changed_since(first, after)
    # A report that does not say how the run was given cannot be given again from here.
    old = gate_run(out)
    reference, _ = pipeline.reference_of_folder(settings, str(old), in_process)
    assert reference["state"] == "review_required" and reference["waiting"] == 1
    served = routes_of(out)
    [request] = served.reviews(call({"root": 0, "run": old.name})).body["listing"]["requests"]
    assert served.decision(call(body={
        "root": 0, "run": old.name, "request_id": request["request_id"],
        "decision": "approve", "reviewer": "Kim", "comment": "ok"})).status == 200
    assert pipeline.refresh(settings, reference, in_process)[0]["state"] == "approved"
    refused(lambda: nodes.go_on(reference, settings, never, in_process),
            "여기서 이어서 실행할 수 없습니다")
    # A completed run is passed on and nothing is started; a stale snapshot does not matter.
    second = out.parent / "second"
    second.mkdir()
    done = completed_run(second)
    both = settings_of(out, output_roots=(out, second), input_roots=(inputs,))
    stale = {**pipeline.reference_of_folder(both, str(done), in_process)[0],
             "state": "review_required", "report_sha256": "0" * 64}
    assert stale["output_root"] == 1
    current, started = nodes.go_on(stale, both, never, in_process)
    assert started is False and current["state"] == "completed"
    assert current["report_sha256"] == sha(done / "run-report.json")
    for broken in ("a folder", None, {"kind": "modularcharacter.run", "version": "1.0",
                                      "output_root": 0, "run_id": "../x"}):
        with pytest.raises(nodes.NodeError):
            nodes.go_on(broken, settings, never, in_process)


# --- the gate takes a reference ------------------------------------------------------------

def test_the_gate_takes_a_reference_and_asks_core_again(out: Path, inputs: Path) -> None:
    settings = known(out, inputs)
    run = validation_run(out)
    reference, listing = pipeline.reference_of_folder(settings, str(run), in_process)
    assert reference["state"] == "review_required" and reference["waiting"] == 2
    assert reference["plan"]["path"] == f"assemblies/{ASSEMBLY}/assembly-plan.json"
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_reference(run=reference, settings=settings, runner=in_process)
    assert "승인되지 않은 검토 요청 2개" in str(closed.value)
    served, where = routes_of(out), {"root": 0, "run": run.name}
    for check, request in by_check(listing).items():
        assert served.decision(call(body={
            **where, "request_id": request["request_id"], "decision": "approve",
            "reviewer": "Kim", "comment": "ok",
            "reviewed": ["pose_deformation.png"] if check == "pose_deformation" else []
        })).status == 200
    # The reference still says `review_required`; the gate goes by what Core says now.
    folder, passed = nodes.check_reference(run=reference, settings=settings, runner=in_process)
    assert folder == str(run) and passed["state"] == "approved" and passed["waiting"] == 0
    assert nodes.check_reference(str(run), reference, settings, in_process)[0] == str(run)
    assert nodes.check_reference(str(run), None, settings, in_process)[1] == passed
    # A reference that says `approved` opens nothing by itself.
    other = gate_run(out)
    forged = {**passed, "run_id": other.name}
    with pytest.raises(nodes.ReviewGateClosed):
        nodes.check_reference(run=forged, settings=settings, runner=in_process)
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_reference(str(other), reference, settings, in_process)
    assert "서로 다른 실행" in str(closed.value)
    for broken in ({}, {**reference, "output_root": 3}, {**reference, "run_id": "../.."},
                   {**reference, "kind": "modularcharacter.source"}, "text"):
        with pytest.raises(nodes.ReviewGateClosed) as closed:
            nodes.check_reference(run=broken, settings=settings, runner=in_process)
        assert "확인하지 못했습니다" in str(closed.value)
    node = nodes.ModularCharacterReviewGate
    assert node.RETURN_TYPES == ("STRING", nodes.RUN_TYPE)
    assert set(node.INPUT_TYPES()["optional"]) == {"run_folder", "run"}


# --- Export Info ---------------------------------------------------------------------------

def completed_run(root: Path, **manifest) -> Path:
    """A run that completed, as `run` leaves it: the plan validated, an export
    beside it, and a report whose export stage records what was written."""
    run = validation_run(root, seams="passed", pose_deformation="passed", findings={},
                         review_files=[], result="passed")
    folder = root / "assemblies" / ASSEMBLY
    report = json.loads((run / "run-report.json").read_text(encoding="utf-8"))
    plan = f"assemblies/{ASSEMBLY}/assembly-plan.json"
    export = folder / "export"
    (export / "textures").mkdir(parents=True)
    for name in ("SK_Hero.fbx", "SK_Hero_Body.fbx", "Hero_review.glb", "textures/skin.png"):
        (export / name).write_bytes(name.encode())
    made = write(export / "export.json", {
        "schema_version": "1.7", "assembly_id": ASSEMBLY, "name": "Hero",
        "exported_at": "2026-12-24T03:00:00+00:00", "validated": True,
        "validation_result": "passed", "experimental_override": False, "approvals_used": [],
        "validation_approvals": [], "warnings": ["A texture link was not carried."],
        "combined": {"file": "SK_Hero.fbx", "sha256": "1" * 64},
        "review": {"file": "Hero_review.glb", "sha256": "2" * 64},
        "parts": [{"part_id": "part-1", "category": "body", "mesh_name": "SM_Hero_Body",
                   "file": "SK_Hero_Body.fbx", "sha256": "3" * 64}],
        "textures": [{"file": "textures/skin.png", "sha256": "4" * 64}], **manifest})
    write(run / "run-report.json", {
        **report, "status": "completed", "stopped_at": None, "stages": [
            *report["stages"],
            {"stage": "export", "status": "passed", "outputs": [
                {"path": plan, "sha256": hashlib.sha256(
                    (folder / "assembly-plan.json").read_bytes()).hexdigest()},
                {"path": f"assemblies/{ASSEMBLY}/export/export.json", "sha256": made}]}]})
    return run


def test_export_info_reads_the_manifest_of_a_completed_run_and_exports_nothing(
    out: Path, inputs: Path,
) -> None:
    settings = known(out, inputs)
    run = completed_run(out)
    before = sorted((str(path), path.stat().st_mtime_ns) for path in out.rglob("*"))
    reference, _ = pipeline.reference_of_folder(settings, str(run), in_process)
    assert reference["state"] == "completed"
    info = nodes.export_info(reference, settings, in_process)
    export = out / "assemblies" / ASSEMBLY / "export"
    assert info["folder"] == str(export) and info["validated"] is True
    summary = info["summary"]
    assert summary["name"] == "Hero" and summary["manifest_sha256"] == sha(
        export / "export.json")
    assert summary["warnings"] == ["A texture link was not carried."]
    assert summary["parts"] == [{"file": "SK_Hero_Body.fbx", "category": "body",
                                 "mesh_name": "SM_Hero_Body"}]
    assert summary["texture_count"] == 1 and summary["missing_files"] == []
    assert json.loads(nodes.as_json(summary)) == summary
    assert sorted((str(path), path.stat().st_mtime_ns) for path in out.rglob("*")) == before
    (export / "SK_Hero_Body.fbx").unlink()
    assert nodes.export_info(reference, settings, in_process)["summary"]["missing_files"] == [
        "SK_Hero_Body.fbx"]
    # A manifest that is not the one the report describes is not shown.
    manifest = json.loads((export / "export.json").read_text(encoding="utf-8"))
    write(export / "export.json", {**manifest, "validated": False})
    refused(lambda: nodes.export_info(reference, settings, in_process),
            "기록된 것과 다릅니다")
    (export / "export.json").unlink()
    refused(lambda: nodes.export_info(reference, settings, in_process),
            "기록된 것과 다릅니다")


def test_export_info_says_when_an_export_rests_on_approvals_and_shows_no_other_run(
    out: Path, inputs: Path, tmp_path: Path, monkeypatch,
) -> None:
    settings = known(out, inputs)
    approval = {"approval_id": "approval-1", "check": "seams", "reviewer": "Kim",
                "kind": "human", "accepted": ["part-a has 8 open boundary edges."]}
    run = completed_run(out, validated=False, validation_result="needs_review",
                        validation_approvals=[approval])
    reference, _ = pipeline.reference_of_folder(settings, str(run), in_process)
    info = nodes.export_info(reference, settings, in_process)
    assert info["validated"] is False
    assert info["summary"]["validation_approvals"] == [approval]
    # The node itself, which asks Core through a real process for `reviews`.
    monkeypatch.setattr(nodes, "load", lambda: settings)
    result = nodes.ModularCharacterExportInfo().show(reference)
    folder, summary, validated, passed_on = result["result"]
    assert validated is False and json.loads(summary)["validated"] is False
    assert "validated: false" in result["ui"]["text"][0] and passed_on["state"] == "completed"
    # A run that is not completed has no export to show, whatever its reference says.
    other = tmp_path / "second"
    other.mkdir()
    waiting = validation_run(other.resolve())
    both = settings_of(out, output_roots=(out, other.resolve()), input_roots=(inputs,))
    pretending = {**reference, "output_root": 1, "run_id": waiting.name, "state": "completed"}
    refused(lambda: nodes.export_info(pretending, both, in_process),
            "완료되지 않아 보여 줄 내보내기가 없습니다")
    # Completed in the report, but no export stage that passed.
    report = json.loads((run / "run-report.json").read_text(encoding="utf-8"))
    write(run / "run-report.json", {**report, "stages": report["stages"][:-1]})
    refused(lambda: nodes.export_info(reference, settings, in_process),
            "완료되지 않아 보여 줄 내보내기가 없습니다")


# --- a long process, and stopping it -------------------------------------------------------

CHILD = """
import json, pathlib, subprocess, sys, time
folder = pathlib.Path(sys.argv[1])
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
run = folder / "runs" / "run-00000000000000aa"
run.mkdir(parents=True, exist_ok=True)
import os, socket
(run / "running.json").write_text(json.dumps({
    "marker_version": "1.1", "run_id": run.name, "command": "run", "pid": os.getpid(),
    "parent_pid": os.getppid(), "host": socket.gethostname(), "started_at": "2026-12-24T00:00:00+00:00",
    "stage": "assemble", "updated_at": "2026-12-24T00:00:00+00:00"}), encoding="utf-8")
(folder / "pids.json").write_text(json.dumps([os.getpid(), grandchild.pid]), encoding="utf-8")
print("working", file=sys.stderr, flush=True)
time.sleep(120)
"""


class Stopping(pipeline.Host):
    """A host that asks to stop once the stand-in command has started its child."""

    def __init__(self, folder: Path, raises: BaseException | None = None) -> None:
        self.folder, self.raises, self.steps = folder, raises, []

    def interrupted(self) -> bool:
        return (self.folder / "pids.json").is_file() and bool(self.steps)

    def raise_interrupted(self) -> None:
        if self.raises is not None:
            raise self.raises

    def progress(self, done: int, total: int) -> None:
        self.steps.append((done, total))


def gone(pids: list[int], seconds: float = 20) -> bool:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if not any(running.pid_alive(pid) for pid in pids):
            return True
        time.sleep(0.1)
    return False


def test_a_long_command_is_waited_for_and_its_output_read(out: Path) -> None:
    settings = settings_of(out)
    code, printed, err = pipeline.run_long(
        [sys.executable, "-c", "import sys; print('{\"a\": \"가\"}'); "
         "print('said', file=sys.stderr); sys.exit(3)"], settings, 60, pipeline.Host())
    assert code == 3 and json.loads(printed) == {"a": "가"} and err.strip() == "said"
    with pytest.raises(service.Problem) as missing:
        pipeline.run_long([str(out / "no-python.exe")], settings, 60, pipeline.Host())
    assert missing.value.reason == "core_unavailable"
    # One that does not end in time is ended, and said so.
    began = time.monotonic()
    with pytest.raises(service.Problem) as late:
        pipeline.run_long([sys.executable, "-c", "import time; time.sleep(120)"], settings, 1,
                          pipeline.Host())
    assert late.value.reason == "timeout" and time.monotonic() - began < 60


def test_an_interrupted_execution_ends_the_process_and_what_it_started(
    out: Path, inputs: Path, monkeypatch,
) -> None:
    """A stand-in for Core's `run`: a Python that starts a child of its own (as
    Core starts Blender), writes a marker as Core does, and would go on for two
    minutes. The host asks to stop; both processes must be gone, and what Core
    then says of the marker that was left is `interrupted`."""
    settings = known(out, inputs)
    source = nodes.load_character("hero.fbx", settings)
    host = Stopping(out)
    monkeypatch.setattr(nodes, "HOST", host)
    monkeypatch.setattr(pipeline, "WATCH_SECONDS", 0.2)

    def long(command, given, seconds, host, watch):
        assert command[3] == "run" and "--json" in command
        return pipeline.run_long([sys.executable, "-c", CHILD, str(out)], given, seconds,
                                 host, watch)

    began = time.monotonic()
    with pytest.raises(nodes.NodeError) as stopped:
        nodes.prepare(source, 0, settings=settings, long=long, runner=in_process)
    assert time.monotonic() - began < 60
    said = str(stopped.value)
    assert "중단되어" in said and "run-00000000000000aa" in said
    pids = json.loads((out / "pids.json").read_text(encoding="utf-8"))
    assert gone(pids), pids
    assert host.steps and set(host.steps) == {(4, 7)}       # the marker's stage, `assemble`
    # The stand-in was killed, or interrupted without tidying up: its marker stays, and
    # Core reads it as a run that was interrupted. The next run would replace it.
    run_dir = out / "runs" / "run-00000000000000aa"
    assert "중단됨" in said and (run_dir / "running.json").is_file()
    listing = service.reviews(settings, run_dir, in_process)
    assert listing["state"] == "interrupted" and listing["running"]["alive"] is False

    # ComfyUI's own exception for an interruption, when the host has one, is what is raised.
    class HostStopped(BaseException):
        pass

    (out / "pids.json").unlink()
    monkeypatch.setattr(nodes, "HOST", Stopping(out, HostStopped()))
    with pytest.raises(HostStopped):
        nodes.prepare(source, 0, settings=settings, long=long, runner=in_process)
    assert gone(json.loads((out / "pids.json").read_text(encoding="utf-8")))


def test_with_comfyui_there_the_nodes_use_its_interruption_and_progress() -> None:
    """Stand-ins for `comfy.model_management` and `comfy.utils`, with the names
    read in ComfyUI's source. This shows that the block in `__init__.py` wires
    them; it does not show that a ComfyUI of any version has them."""
    class InterruptProcessingException(BaseException):
        pass

    state = {"interrupted": False, "bars": []}

    def throw() -> None:
        if state["interrupted"]:
            raise InterruptProcessingException()

    class ProgressBar:
        def __init__(self, total: int) -> None:
            self.total = total

        def update_absolute(self, value: int, total: int | None = None) -> None:
            state["bars"].append((value, total, self.total))

    management = types.ModuleType("comfy.model_management")
    management.processing_interrupted = lambda: state["interrupted"]
    management.throw_exception_if_processing_interrupted = throw
    utils = types.ModuleType("comfy.utils")
    utils.ProgressBar = ProgressBar
    comfy = types.ModuleType("comfy")
    comfy.model_management, comfy.utils = management, utils
    fakes = {"comfy": comfy, "comfy.model_management": management, "comfy.utils": utils}
    kept = nodes.HOST
    assert type(kept) is pipeline.Host and not set(fakes) & set(sys.modules)
    sys.modules.update(fakes)
    try:
        importlib.reload(extension)
        host = nodes.HOST
        assert host is not kept and isinstance(host, pipeline.Host)
        assert host.interrupted() is False and host.raise_interrupted() is None
        host.progress(3, 7)
        assert state["bars"] == [(3, 7, 7)]
        state["interrupted"] = True
        assert host.interrupted() is True
        with pytest.raises(InterruptProcessingException):
            host.raise_interrupted()
        assert extension.ROUTES_ADDED == []            # no server here: no route was added
    finally:
        for name in fakes:
            sys.modules.pop(name, None)
        nodes.HOST = kept
        importlib.reload(extension)
    assert nodes.HOST is kept


def test_a_path_outside_the_roots_is_refused_before_the_file_system_is_asked(
    out: Path, inputs: Path, monkeypatch,
) -> None:
    """A workflow somebody else made may name another computer; looking at such
    a path would already send it this user's sign-in. Nothing is looked at."""
    settings = known(out, inputs)
    asked: list[str] = []
    for name in ("resolve", "is_file", "is_dir", "exists", "stat"):
        kept = getattr(Path, name)

        def noting(self, *args, _kept=kept, **options):
            asked.append(str(self))
            return _kept(self, *args, **options)

        monkeypatch.setattr(Path, name, noting)
    elsewhere = ["//fileserver.example/share/hero.fbx", r"\\fileserver.example\share\hero.fbx",
                 str(out.parent / "elsewhere" / "hero.fbx"), "../elsewhere/hero.fbx",
                 str(inputs / ".." / "elsewhere" / "hero.fbx")]
    for given in elsewhere:
        with pytest.raises(service.Problem) as refusal:
            pipeline.input_file(settings, given, pipeline.ASSET_EXTENSIONS, "asset file")
        assert refusal.value.reason == "outside_input_roots", given
        with pytest.raises(service.Problem) as refusal:
            service.locate_folder(settings, given)
        assert refusal.value.reason == "forbidden", given
    with pytest.raises(nodes.ReviewGateClosed):
        nodes.check_reference(elsewhere[0], None, settings, never)
    assert not [path for path in asked if "elsewhere" in path or "fileserver" in path]
    # A path under a root is looked at as before.
    assert pipeline.input_file(settings, "hero.fbx", pipeline.ASSET_EXTENSIONS, "asset file")[
        1] == inputs / "hero.fbx"
    assert asked
