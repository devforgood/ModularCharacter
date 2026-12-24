"""The parts of `modularcharacter run` that need no Blender."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter import __version__, run_cli
from modularcharacter.adapters.blender.runner import BlenderNotFoundError
from modularcharacter.cli import main
from modularcharacter.core import running
from modularcharacter.run_cli import run_id, unchanged
from test_running import gone_pid, left_marker

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def test_the_same_inputs_name_and_mode_are_the_same_run() -> None:
    first = run_id(["a" * 64, "b" * 64], "Hero", None)
    assert first == run_id(["a" * 64, "b" * 64], "Hero", None) and first.startswith("run-")
    assert len({first, run_id(["b" * 64, "a" * 64], "Hero", None),     # the first gives the rig
                run_id(["a" * 64, "b" * 64], "Other", None),
                run_id(["a" * 64, "b" * 64], "Hero", "materials")}) == 4


def test_a_missing_input_is_bad_input_and_leaves_nothing(tmp_path: Path, capsys) -> None:
    assert main(["run", str(tmp_path / "nothing.fbx"), "--output-root", str(tmp_path)]) == 2
    assert "Input not found" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_a_workspace_is_reused_only_as_extraction_left_it(tmp_path: Path) -> None:
    settings = {"extraction": {"mode": "objects"}}
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "part.json").write_text("{}", encoding="utf-8")
    digest = hashlib.sha256(b"{}").hexdigest()

    def manifest(**changes) -> None:
        document = {"source": {"sha256": "1" * 64}, "config": settings,
                    "tool": {"name": "modularcharacter", "version": __version__},
                    "files": {"parts/part.json": digest, "approvals.json": "0" * 64,
                              "segmentation/report.json": "0" * 64}}
        document.update(changes)
        (tmp_path / "manifest.json").write_text(json.dumps(document), encoding="utf-8")

    manifest()
    # What a person or a later command added does not make it another extraction.
    assert unchanged(tmp_path, "1" * 64, settings) is not None
    assert unchanged(tmp_path, "2" * 64, settings) is None                 # another source
    assert unchanged(tmp_path, "1" * 64, {"extraction": {"mode": "materials"}}) is None
    manifest(tool={"name": "modularcharacter", "version": "0.0.0"})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # another tool
    manifest(files={"parts/part.json": "f" * 64})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # a part changed
    manifest(files={"parts/part.json": digest, "parts/gone.blend": digest})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # a part missing
    (tmp_path / "manifest.json").unlink()
    assert unchanged(tmp_path, "1" * 64, settings) is None


# --- the invocation, the marker and `resume`, with stages that are stand-ins ---------------

def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def given(tmp_path: Path, monkeypatch) -> dict:
    """An input, a label file and a configuration, and an `extract` that stops the
    run for review after noting what it was asked and what the marker said."""
    seen: dict = {"calls": []}
    source, labels, config = tmp_path / "hero.fbx", tmp_path / "labels.json", tmp_path / "p.yaml"
    source.write_bytes(b"a character")
    labels.write_text("{}", encoding="utf-8")
    config.write_text("extraction:\n  mode: materials\n", encoding="utf-8")
    root = tmp_path / "out"

    def extract(sources, settings, state):
        marker = running.look(state["run_dir"])
        seen["calls"].append({"sources": sources, "name": state["name"],
                              "labels": state["labels"], "materials": state["materials"],
                              "mode": settings.extraction.mode, "marker": marker})
        raise seen.get("raise") or run_cli.Stopped("needs_review", ["Stopped by the test."])

    monkeypatch.setattr(run_cli, "extract_stage", extract)
    seen.update(source=source, labels=labels, config=config, root=root, command=[
        "run", str(source), "--name", "Hero", "--mode", "objects",
        "--segment-shell-labels", str(labels), "--config", str(config),
        "--output-root", str(root)])
    return seen


def report_of(root: Path) -> tuple[dict, Path]:
    [path] = (root / "runs").glob("*/run-report.json")
    report = read(path)
    schema = read(SCHEMAS / "run-report.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    return report, path


def test_the_report_says_how_the_run_was_given(given: dict, capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    assert report["schema_version"] == "1.5" and report["stopped_at"] == "extract"
    assert report["invocation"] == {
        "inputs": [str(given["source"].resolve())], "name": "Hero", "mode": "objects",
        "segmentation": {"kind": "shell-labels", "path": str(given["labels"].resolve())},
        "refine_material": [],
        "config": {"path": str(given["config"].resolve()), "sha256": sha(given["config"])},
        "output_root": str(given["root"].resolve()), "blender": None}
    # The names and hashes are where they were.
    assert report["inputs"] == [{"file_name": "hero.fbx", "sha256": sha(given["source"])}]
    assert report["segmentation_labels"]["sha256"] == sha(given["labels"])
    assert f'modularcharacter resume "{path.parent}"' in capsys.readouterr().out
    # A run started by a program that did not say how leaves none.
    document = {**report, "invocation": None}
    schema = read(SCHEMAS / "run-report.schema.json")
    assert list(Draft202012Validator(schema).iter_errors(document)) == []
    assert list(Draft202012Validator(schema).iter_errors({**report, "invocation": {}}))


def test_a_marker_says_the_run_is_going_and_is_gone_when_it_ends(given: dict) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    [call] = given["calls"]
    marker = call["marker"]
    assert marker["alive"] is True and marker["pid"] == os.getpid()
    assert marker["stage"] == "extract" and marker["run_id"] == report["run_id"]
    assert marker["marker"] == str(path.parent / "running.json")
    assert sorted(entry.name for entry in path.parent.iterdir()) == [
        "review.html", "run-report.json"]


@pytest.mark.parametrize("error", [KeyboardInterrupt(), RuntimeError("unforeseen"),
                                   BlenderNotFoundError("no Blender")])
def test_the_marker_is_removed_however_the_run_ends(given: dict, error) -> None:
    given["raise"] = error
    if isinstance(error, BlenderNotFoundError):
        assert main(given["command"]) == 2
    else:
        with pytest.raises(type(error)):
            main(given["command"])
    assert given["calls"][0]["marker"]["alive"] is True
    # Nothing was written, so the folder made for the marker went with it.
    assert list((given["root"] / "runs").iterdir()) == []


def test_the_same_run_is_not_started_while_it_is_going(given: dict, capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    before = path.read_bytes()
    marker = left_marker(path.parent, os.getpid(), run_id=report["run_id"])
    capsys.readouterr()
    for command in (given["command"], ["resume", str(path.parent)]):
        assert main(command) == 1
        said = capsys.readouterr()
        assert str(marker) in said.err and "This run is going" in said.err
        assert said.out == ""
    assert len(given["calls"]) == 1 and path.read_bytes() == before
    assert read(marker)["stage"] == "assemble"            # the other run's, untouched
    # Another run, of other inputs, is not held back by it.
    assert main([*given["command"], "--name", "Other"]) == 1
    assert len(list((given["root"] / "runs").glob("*/run-report.json"))) == 2


def test_a_run_that_was_interrupted_is_said_so_and_run_again(given: dict, capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    dead = gone_pid()
    left_marker(path.parent, dead, run_id=report["run_id"])
    capsys.readouterr()
    assert main(given["command"]) == 1
    said = capsys.readouterr().err
    assert f"process {dead}" in said and "without finishing" in said and "assemble" in said
    assert len(given["calls"]) == 2 and given["calls"][1]["marker"]["pid"] == os.getpid()
    assert not (path.parent / "running.json").exists()


def test_resume_gives_the_run_again_as_it_was_given(given: dict, tmp_path: Path, capsys,
                                                    monkeypatch) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    monkeypatch.chdir(tmp_path / "out")                   # from anywhere
    for run in (path.parent, path):
        assert main(["resume", str(run)]) == 1            # the exit code of the run
    first, *others = given["calls"]
    assert len(others) == 2
    for call in others:
        assert {key: call[key] for key in ("sources", "name", "labels", "materials", "mode")} \
            == {key: first[key] for key in ("sources", "name", "labels", "materials", "mode")}
    assert first["mode"] == "objects" and first["labels"][0] == "shell-labels"
    again, same_path = report_of(given["root"])
    assert same_path == path and again["run_id"] == report["run_id"]
    assert again["invocation"] == report["invocation"]
    assert "stopped at extract" in capsys.readouterr().out
    # The function a program calls returns the report.
    resumed, where = run_cli.resume(path)
    assert where == path and resumed["stopped_at"] == "extract"


def test_resume_refuses_what_would_not_be_the_same_run(given: dict, tmp_path: Path,
                                                       capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    original = path.read_bytes()

    def refused(fragment: str) -> str:
        capsys.readouterr()
        assert main(["resume", str(path.parent)]) == 2
        said = capsys.readouterr().err
        assert fragment in said
        assert len(given["calls"]) == 1 and not (path.parent / "running.json").exists()
        return said

    for name, what in (("source", "Input"), ("labels", "Label file"),
                       ("config", "Configuration file")):
        kept = given[name].read_bytes()
        given[name].write_bytes(kept + b" ")
        said = refused(f"{what} {given[name].resolve()} is not the file this run was given")
        assert "it would be another run" in said
        given[name].unlink()
        refused(f"{what} {given[name].resolve()} is no longer there")
        given[name].write_bytes(kept)
    # A report from before 1.5 does not say how the run was given.
    earlier = {key: value for key, value in report.items() if key != "invocation"}
    path.write_text(json.dumps({**earlier, "schema_version": "1.4"}), encoding="utf-8")
    refused("does not say how its run was given")
    path.write_text(json.dumps({**report, "invocation": None}), encoding="utf-8")
    refused("does not say how its run was given")
    # A record that does not fit the report is not followed.
    path.write_text(json.dumps({**report, "invocation": {
        **report["invocation"], "inputs": []}}), encoding="utf-8")
    refused("cannot be used")
    path.write_text(json.dumps({**report, "invocation": {
        **report["invocation"], "segmentation": None}}), encoding="utf-8")
    refused("cannot be used")
    # Nor is one that would come out as another run.
    path.write_text(json.dumps({**report, "invocation": {
        **report["invocation"], "name": "Other"}}), encoding="utf-8")
    refused(f"not {report['run_id']}")
    path.write_bytes(original)
    # A copy of the run folder elsewhere is not the run.
    copy = tmp_path / "elsewhere" / "runs" / report["run_id"]
    copy.mkdir(parents=True)
    (copy / "run-report.json").write_bytes(original)
    capsys.readouterr()
    assert main(["resume", str(copy)]) == 2
    assert "moved or copied" in capsys.readouterr().err
    assert main(["resume", str(tmp_path / "nowhere")]) == 2
    assert len(given["calls"]) == 1
    assert main(["resume", str(path)]) == 1 and len(given["calls"]) == 2


# --- `--json`: how a run ended, for a program ----------------------------------------------

def test_json_says_how_a_run_ended_and_tells_a_stop_from_a_refusal(given: dict, capsys) -> None:
    def extract_and_print(sources, settings, state):
        print("a stage talking")                        # must not end up in the JSON
        raise run_cli.Stopped("needs_review", ["Stopped."], ["Look at it."])

    kept = run_cli.extract_stage
    run_cli.extract_stage = extract_and_print
    try:
        assert main([*given["command"], "--json"]) == 1
    finally:
        run_cli.extract_stage = kept
    said = capsys.readouterr()
    result = json.loads(said.out)
    report, path = report_of(given["root"])
    assert "a stage talking" in said.err
    assert result == {
        "result_version": "1.0", "command": "run", "status": "needs_review", "reason": None,
        "message": None, "run_id": report["run_id"], "report": str(path),
        "stopped_at": "extract", "next_steps": ["Look at it."],
        "resume_command": run_cli.resume_command(path.parent), "running": None}
    assert "json" not in report["invocation"]           # not part of how the run was given
    # The same exit code, another answer: the run is going, and nothing was run.
    marker = left_marker(path.parent, os.getpid(), run_id=report["run_id"])
    for command in ([*given["command"], "--json"], ["resume", str(path.parent), "--json"]):
        assert main(command) == 1
        refused = json.loads(capsys.readouterr().out)
        assert (refused["status"], refused["reason"]) == ("refused", "running")
        assert refused["command"] == command[0] and refused["run_id"] == report["run_id"]
        assert refused["running"]["pid"] == os.getpid() and refused["running"]["alive"] is True
        assert refused["report"] is None and str(marker) in refused["message"]
    marker.unlink()
    assert len(given["calls"]) == 0
    # `resume --json` of the run: the report's status again.
    assert main(["resume", str(path), "--json"]) == 1
    again = json.loads(capsys.readouterr().out)
    assert (again["command"], again["status"], again["stopped_at"]) == (
        "resume", "needs_review", "extract")
    assert len(given["calls"]) == 1


def test_json_says_why_a_run_could_not_be_given(given: dict, tmp_path: Path, capsys) -> None:
    assert main(["resume", str(tmp_path / "nowhere"), "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["reason"]) == ("error", "bad_input")
    assert "No run report" in result["message"] and result["run_id"] is None
    assert main(["run", str(tmp_path / "missing.fbx"), "--output-root", str(given["root"]),
                 "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "bad_input"
    given["raise"] = BlenderNotFoundError("Blender not found.")
    assert main([*given["command"], "--json"]) == 2
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["reason"], result["message"]) == (
        "error", "blender_not_found", "Blender not found.")
    assert not list((given["root"] / "runs").glob("*/run-report.json"))
    # A completed run: exit 0, no command to go on with.
    given["raise"] = None
    completed = {"status": "completed", "run_id": "run-1", "stopped_at": None,
                 "next_steps": [], "invocation": {}}
    assert run_cli.told(lambda: (completed, tmp_path / "runs" / "run-1" / "run-report.json"),
                        as_json=True) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "completed" and result["resume_command"] is None
