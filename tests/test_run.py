"""The parts of `modularcharacter run` that need no Blender."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter import __version__, run_cli
from modularcharacter.adapters.blender.runner import BlenderNotFoundError, BlenderRunError
from modularcharacter.adapters.process_log import write_log
from modularcharacter.cli import UsageError, main
from modularcharacter.config import PipelineConfig
from modularcharacter.core import running
from modularcharacter.run_cli import run_id, unchanged
from test_running import gone_pid, left_marker

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def test_the_same_inputs_name_and_mode_are_the_same_run() -> None:
    first = run_id(["a" * 64, "b" * 64], "Hero", None)
    assert first == run_id(["a" * 64, "b" * 64], "Hero", None) and first.startswith("run-")
    assert len({first, run_id(["b" * 64, "a" * 64], "Hero", None),     # the first gives the rig
                run_id(["a" * 64, "b" * 64], "Other", None),
                run_id(["a" * 64, "b" * 64], "Hero", "materials"),
                run_id(["a" * 64, "b" * 64], "Hero", None, anchors="c" * 64),
                run_id(["a" * 64, "b" * 64], "Hero", None, anchors="d" * 64),
                run_id(["a" * 64, "b" * 64], "Hero", None, parts=["part-1"]),
                run_id(["a" * 64, "b" * 64], "Hero", None, parts=["part-1", "part-2"])}) == 8
    assert run_id(["a" * 64], None, None, parts=["part-1", "part-2"]) == run_id(
        ["a" * 64], None, None, parts=["part-2", "part-1", "part-2"])
    # What was run before there were anchors keeps its ID.
    assert first == "run-" + hashlib.sha256(
        "|".join(["run-v1", "a" * 64, "b" * 64, "Hero", ""]).encode()).hexdigest()[:16]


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
    # The same folder named another way: `run --output-root out`, then `resume`.
    manifest(config={**settings, "output_root": "out"})
    assert unchanged(tmp_path, "1" * 64, {**settings, "output_root": None}) is not None
    manifest()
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
    assert report["schema_version"] == "1.13" and report["stopped_at"] == "extract"
    assert report["stop_request"] is None
    assert report["invocation"] == {
        "inputs": [str(given["source"].resolve())], "name": "Hero", "mode": "objects",
        "segmentation": {"kind": "shell-labels", "path": str(given["labels"].resolve())},
        "refine_material": [], "anchors": None, "parts": [], "convert": [],
        "mappings": [],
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


def test_a_first_run_that_was_killed_is_given_again_from_its_marker(given: dict, capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    held = given["calls"][0]["marker"]
    assert "given" not in held          # the paths are for `resume`, not for who looks
    # As the same run would have left its folder, killed before it wrote its first report.
    kept = {key: report[key] for key in ("inputs", "segmentation_labels", "attachment_anchors",
                                         "chosen_parts", "invocation")}
    path.unlink()
    left_marker(path.parent, os.getpid(), run_id=report["run_id"], given=kept)
    assert main(["resume", str(path.parent)]) == 1 and len(given["calls"]) == 1
    assert "This run is going" in capsys.readouterr().err
    left_marker(path.parent, gone_pid(), run_id=report["run_id"], given=None)
    assert main(["resume", str(path.parent)]) == 2
    assert "does not say how it was given" in capsys.readouterr().err

    left_marker(path.parent, gone_pid(), run_id=report["run_id"], given=kept)
    assert main(["reviews", str(path.parent)]) == 1
    listing = json.loads(capsys.readouterr().out)
    assert listing["state"] == "interrupted"
    assert listing["resume_command"] == run_cli.resume_command(path.parent)
    assert listing["resume_command"] in listing["next_steps"][0]
    changed = given["labels"].read_bytes()
    given["labels"].write_bytes(changed + b" ")
    assert main(["resume", str(path.parent)]) == 2      # held to the same files as a report
    assert "Label file" in capsys.readouterr().err
    given["labels"].write_bytes(changed)
    assert main(["resume", str(path.parent)]) == 1 and len(given["calls"]) == 2
    assert "without finishing" in capsys.readouterr().err
    again, same = report_of(given["root"])
    assert same == path and again["invocation"] == report["invocation"]
    first, second = given["calls"]
    assert all(first[key] == second[key] for key in ("sources", "name", "labels", "mode"))
    assert not (path.parent / "running.json").exists()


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

ANCHORS = {"schema_version": "1.0", "target_skeleton_profile_id": "skeleton-a", "anchors": [
    {"part_id": "part-helmet", "bone": "Head", "space": "bone",
     "transform": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]}]}


def test_an_anchor_file_belongs_to_the_run_and_resume_wants_the_same_one(
    given: dict, tmp_path: Path, capsys
) -> None:
    anchors = tmp_path / "anchors.json"
    anchors.write_text(json.dumps(ANCHORS), encoding="utf-8")
    command = [*given["command"], "--anchors", str(anchors)]
    assert main(command) == 1
    report, path = report_of(given["root"])
    assert report["attachment_anchors"] == {"file_name": "anchors.json", "sha256": sha(anchors)}
    assert report["invocation"]["anchors"] == str(anchors.resolve())
    assert main(["resume", str(path.parent)]) == 1 and len(given["calls"]) == 2
    again, same_path = report_of(given["root"])
    assert same_path == path and again["attachment_anchors"] == report["attachment_anchors"]

    # A record that lost one of the two is not followed: it would run without anchors.
    kept = path.read_bytes()
    path.write_text(json.dumps({**again, "invocation": {**again["invocation"], "anchors": None}}),
                    encoding="utf-8")
    assert main(["resume", str(path.parent)]) == 2
    assert "the anchor file and its path do not match" in capsys.readouterr().err
    path.write_bytes(kept)
    anchors.write_text(json.dumps(ANCHORS) + " ", encoding="utf-8")
    assert main(["resume", str(path.parent)]) == 2
    assert "Anchor file" in capsys.readouterr().err and len(given["calls"]) == 2
    # Given to `run`, the changed file is another run.
    assert main(command) == 1
    assert len(list((given["root"] / "runs").iterdir())) == 2


def test_chosen_parts_belong_to_the_run_and_resume_chooses_them_again(
    given: dict, capsys
) -> None:
    assert main(given["command"]) == 1
    everything, first = report_of(given["root"])
    assert everything["chosen_parts"] is None
    first.unlink()
    assert main([*given["command"], "--part", "part-b", "--part", "part-a"]) == 1
    report, path = report_of(given["root"])
    assert report["run_id"] != everything["run_id"]
    assert report["chosen_parts"] == ["part-a", "part-b"]
    assert report["invocation"]["parts"] == ["part-b", "part-a"]
    assert main(["resume", str(path.parent)]) == 1 and len(given["calls"]) == 3
    again, same_path = report_of(given["root"])
    assert same_path == path and again["chosen_parts"] == report["chosen_parts"]
    # A record that lost the choice is not followed: it would plan every part.
    for lost in ({"chosen_parts": None},
                 {"invocation": {**again["invocation"], "parts": []}}):
        path.write_text(json.dumps({**again, **lost}), encoding="utf-8")
        assert main(["resume", str(path.parent)]) == 2
        assert "the chosen parts do not match" in capsys.readouterr().err
    assert len(given["calls"]) == 3
    # A report from before there was a choice has neither, and is resumed.
    first.parent.mkdir(exist_ok=True)
    older = {key: value for key, value in everything.items() if key != "chosen_parts"}
    older["invocation"] = {key: value for key, value in everything["invocation"].items()
                           if key != "parts"}
    first.write_text(json.dumps({**older, "schema_version": "1.8"}), encoding="utf-8")
    assert main(["resume", str(first.parent)]) == 1 and len(given["calls"]) == 4


def test_conversions_belong_to_the_run_and_resume_gives_them_again(
    given: dict, tmp_path: Path, capsys
) -> None:
    other = tmp_path / "clothes.fbx"
    other.write_bytes(b"clothes")
    command = ["run", str(given["source"]), str(other), "--output-root", str(given["root"])]
    assert main(command) == 1
    without, first = report_of(given["root"])
    assert without["conversions"] is None
    first.unlink()
    assert main([*command, "--convert", "part-g=part-b"]) == 1
    report, path = report_of(given["root"])
    assert report["run_id"] != without["run_id"]
    assert report["conversions"] == [{"garment": "part-g", "body": "part-b"}]
    schema = read(SCHEMAS / "run-report.schema.json")
    assert list(Draft202012Validator(schema).iter_errors(report)) == []
    assert main(["resume", str(path.parent)]) == 1
    again, same_path = report_of(given["root"])
    assert same_path == path and again["conversions"] == report["conversions"]
    path.write_text(json.dumps({**again, "conversions": None}), encoding="utf-8")
    capsys.readouterr()
    assert main(["resume", str(path.parent)]) == 2
    assert "the conversions do not match" in capsys.readouterr().err

    calls = len(given["calls"])
    for more, said in ((["--convert", "part-g"], "takes GARMENT=BODY"),
                       (["--convert", "part-g=part-b", "--convert", "part-g=part-c"],
                        "names two bodies for part-g"),
                       (["--convert", "part-g=part-b", "--part", "part-b"], "leaves it out")):
        assert main([*command, *more]) == 2
        assert said in capsys.readouterr().err
    assert main(["run", str(given["source"]), "--output-root", str(given["root"]),
                 "--convert", "part-g=part-b"]) == 2
    assert "at least two inputs" in capsys.readouterr().err and len(given["calls"]) == calls


def test_mapping_files_belong_to_the_run_and_resume_gives_them_again(
    given: dict, tmp_path: Path, capsys
) -> None:
    other = tmp_path / "clothes.fbx"
    other.write_bytes(b"clothes")

    def mapping(name: str, skeleton: str = "skeleton-g", reviewer: str = "Tester") -> Path:
        file = tmp_path / name
        file.write_text(json.dumps({
            "schema_version": "1.0", "source_skeleton_profile_id": skeleton,
            "target_skeleton_profile_id": "skeleton-t", "reviewed_by": reviewer,
            "bones": [{"source": "A", "target": "B"}]}), encoding="utf-8")
        return file

    command = ["run", str(given["source"]), str(other), "--output-root", str(given["root"]),
               "--convert", "part-g=part-b"]
    assert main(command) == 1
    without, first = report_of(given["root"])
    assert without["bone_mappings"] is None
    first.unlink()
    files = [mapping("one.json"), mapping("another.json", "skeleton-f")]
    ask = [f"--mapping={file}" for file in files]
    assert main([*command, *ask]) == 1
    report, path = report_of(given["root"])
    assert report["run_id"] != without["run_id"]
    assert [(entry["file_name"], entry["source_skeleton_profile_id"])
            for entry in report["bone_mappings"]] == [
        ("one.json", "skeleton-g"), ("another.json", "skeleton-f")]
    assert list(Draft202012Validator(read(SCHEMAS / "run-report.schema.json"))
                .iter_errors(report)) == []
    # In which order they are given makes no other run.
    assert main([*command, *reversed(ask)]) == 1
    assert report_of(given["root"])[0]["run_id"] == report["run_id"]
    assert main(["resume", str(path.parent)]) == 1
    calls = len(given["calls"])

    again = report_of(given["root"])[0]
    path.write_text(json.dumps({**again, "bone_mappings": None}), encoding="utf-8")
    capsys.readouterr()
    assert main(["resume", str(path.parent)]) == 2
    assert "cannot be used" in capsys.readouterr().err
    path.write_text(json.dumps(again), encoding="utf-8")
    mapping("one.json", reviewer="Somebody else")
    assert main(["resume", str(path.parent)]) == 2
    assert "is not the file this run was given" in capsys.readouterr().err

    for more, said in (
            ([f"--mapping={tmp_path / 'none.json'}"], "Mapping file not found"),
            ([f"--mapping={mapping('draft.json', reviewer='')}"], "reviewed_by is empty"),
            ([f"--mapping={mapping('x.json')}", f"--mapping={mapping('y.json')}"],
             "are for one skeleton")):
        assert main([*command, *more]) == 2
        assert said in capsys.readouterr().err
    assert main([*command[:-2], *ask]) == 2
    assert "name them with --convert" in capsys.readouterr().err
    assert len(given["calls"]) == calls


def test_a_garment_that_waits_for_a_review_does_not_fail_the_run_for_its_skeleton(
    tmp_path: Path, monkeypatch
) -> None:
    def rejected(part: str, asset: str, *codes: str) -> dict:
        return {"part_id": part, "source_asset_id": asset, "accepted": False,
                "reason_codes": list(codes)}

    def stopped(entries: list[dict], waiting: set[str]) -> run_cli.Stopped:
        plan = {"assembly_id": "assembly-1", "status": "rejected", "parts": entries,
                "policy": {}, "summary": {"accepted": 0, "part_count": len(entries)}}
        monkeypatch.setattr(run_cli.cli, "plan", lambda *_, **__: (plan, tmp_path / "plan.json"))
        monkeypatch.setattr(run_cli, "review_pictures", lambda *_: [])
        monkeypatch.setattr(run_cli, "files_to_review", lambda *_: [])
        monkeypatch.setattr(run_cli, "difference_text", lambda _: None)
        with pytest.raises(run_cli.Stopped) as caught:
            run_cli.plan_stage(PipelineConfig(), {
                "workspaces": [tmp_path / "asset-b"], "run_dir": tmp_path, "waiting": waiting,
                "parts": ["part-b", "part-g"]})
        return caught.value

    garment = rejected("part-g", "asset-g", "pose_not_validated", "bind_pose_mismatch")
    body = rejected("part-b", "asset-b", "pose_not_validated")
    held = stopped([garment, body], {"part-g"})
    assert held.status == "needs_review"
    assert "Review the pose of asset-b, asset-g" in held.next_steps[0]
    # The body it waits for was not chosen: still a review, and not of nothing.
    held = stopped([rejected("part-g", "asset-g", "bind_pose_mismatch")], {"part-g"})
    assert held.status == "needs_review" and "asset-b" in held.next_steps[0]
    # Without a conversion to come, another skeleton is what it was.
    assert stopped([garment, body], set()).status == "failed"


@pytest.mark.parametrize("text, said", [
    (None, "not found"), ("{", "cannot be used"), ("[]", "not a JSON object"),
    (json.dumps({**ANCHORS, "anchors": []}), "lists no anchors"),
    (json.dumps({key: value for key, value in ANCHORS.items()
                 if key != "target_skeleton_profile_id"}), "it is for skeleton None"),
])
def test_an_anchor_file_that_cannot_be_used_is_bad_input_and_runs_nothing(
    given: dict, tmp_path: Path, capsys, text, said
) -> None:
    anchors = tmp_path / "anchors.json"
    if text is not None:
        anchors.write_text(text, encoding="utf-8")
    assert main([*given["command"], "--anchors", str(anchors)]) == 2
    assert said in capsys.readouterr().err
    assert given["calls"] == [] and not (given["root"] / "runs").exists()


@pytest.mark.parametrize("fails", [False, True])
def test_the_report_names_the_logs_of_a_stage_that_stopped_or_failed(
    given: dict, monkeypatch, fails: bool
) -> None:
    def extract(sources, settings, state):
        folder = given["root"] / "asset-1" / "logs"
        write_log(folder / "extract.log", "blender_extract.py", "exit code 0", "hello", "")
        write_log(folder / "gone.log", "blender_extract.py", "exit code 0", "", "")
        (folder / "gone.log").unlink()
        raise (BlenderRunError("no") if fails else run_cli.Stopped("needs_review", ["Look."]))

    monkeypatch.setattr(run_cli, "extract_stage", extract)
    assert main(given["command"]) == 1
    report, _ = report_of(given["root"])
    assert {stage["stage"]: stage["logs"] for stage in report["stages"]} == {
        **dict.fromkeys(run_cli.STAGES, []), "extract": [{
            "path": "asset-1/logs/extract.log",
            "sha256": sha(given["root"] / "asset-1" / "logs" / "extract.log")}]}


def test_an_anchor_file_changed_while_the_run_goes_is_not_used(tmp_path: Path) -> None:
    anchors = tmp_path / "anchors.json"
    anchors.write_text(json.dumps(ANCHORS), encoding="utf-8")
    state = {"workspaces": [tmp_path], "anchors": (anchors, "0" * 64)}
    with pytest.raises(UsageError, match="changed or removed"):
        run_cli.plan_stage(PipelineConfig(), state)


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
        "result_version": "1.1", "command": "run", "status": "needs_review", "reason": None,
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


# --- stop: a run asked to end before its next stage ----------------------------------------

@pytest.fixture
def stoppable(given: dict, monkeypatch) -> dict:
    """`given`, with an `extract` that passes after doing what the test says a
    person did meanwhile (`given["meanwhile"]`, called with the run's folder),
    and a `segment` that stops the run for review when it is reached."""
    def extract(sources, settings, state):
        given["calls"].append({"stage": "extract", "marker": running.look(state["run_dir"])})
        if given.get("meanwhile"):
            given["meanwhile"](state["run_dir"])
        return {"findings": ["Extracted by the test."], "outputs": []}

    def segment(settings, state):
        given["calls"].append({"stage": "segment", "marker": running.look(state["run_dir"])})
        raise run_cli.Stopped("needs_review", ["Stopped by the test."])

    monkeypatch.setattr(run_cli, "extract_stage", extract)
    monkeypatch.setattr(run_cli, "segment_stage", segment)
    return given


def ask_to_stop(by: str = "Kim", note: str | None = None):
    """What a person does in another terminal while a stage works: the command itself."""
    def meanwhile(run_dir: Path) -> None:
        assert main(["stop", str(run_dir), "--by", by, *(["--note", note] if note else [])]) == 0
    return meanwhile


def test_a_run_asked_to_stop_ends_cancelled_before_its_next_stage(stoppable: dict,
                                                                  capsys) -> None:
    stoppable["meanwhile"] = ask_to_stop(note="the wrong labels")
    assert main(stoppable["command"]) == 1                 # it did not complete
    said = capsys.readouterr()
    report, path = report_of(stoppable["root"])
    asked = json.loads(said.out[:said.out.index("Run run-")])
    # What `stop` printed: one object, and what the marker said at that moment.
    assert asked["status"] == "requested" and asked["run_id"] == report["run_id"]
    assert asked["stop_request"]["requested_by"] == "Kim"
    assert asked["running"]["stage"] == "extract" and asked["running"]["alive"] is True
    assert "finished first" in asked["message"]
    # The stage that was going finished; the next one was not begun.
    assert (report["status"], report["stopped_at"]) == ("cancelled", "segment")
    assert {entry["stage"]: entry["status"] for entry in report["stages"]} == {
        "materials": "skipped", "extract": "passed", **dict.fromkeys(
            ("segment", "plan", "assemble", "validate", "export"), "not_run"),
            "convert": "skipped"}
    assert report["stages"][2]["started_at"] is None and report["stages"][2]["seconds"] is None
    assert [call["stage"] for call in stoppable["calls"]] == ["extract"]
    assert report["stop_request"] == {**asked["stop_request"], "honoured": True,
                                      "note": "the wrong labels"}
    assert "at the request of Kim" in report["next_steps"][0]
    assert run_cli.resume_command(path.parent) in report["next_steps"][0]
    assert f"Run {report['run_id']}: cancelled, stopped at segment." in said.out
    # The request was taken and the marker removed, as when a run ends any other way.
    assert sorted(entry.name for entry in path.parent.iterdir()) == [
        "review.html", "run-report.json"]
    page = (path.parent / "review.html").read_text(encoding="utf-8")
    assert "취소됨" in page and "요청: Kim" in page and "the wrong labels" in page

    # `reviews` calls it cancelled and names the command that gives it again.
    assert main(["reviews", str(path.parent)]) == 1
    listing = json.loads(capsys.readouterr().out)
    assert (listing["state"], listing["run_status"], listing["stopped_at"]) == (
        "cancelled", "cancelled", "segment")
    assert listing["requests"] == [] and listing["running"] is None
    assert listing["stop_request"] == report["stop_request"]
    assert listing["resume_command"] == run_cli.resume_command(path.parent)

    # `resume` is the same run again: nobody asks it to stop now, and it goes on.
    stoppable["meanwhile"] = None
    assert main(["resume", str(path.parent), "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["stopped_at"], result["run_id"]) == (
        "needs_review", "segment", report["run_id"])
    assert [call["stage"] for call in stoppable["calls"]] == ["extract", "extract", "segment"]
    again, _ = report_of(stoppable["root"])
    assert again["status"] == "needs_review" and again["stop_request"] is None


def test_json_says_that_a_run_was_cancelled(stoppable: dict, capsys) -> None:
    def meanwhile(run_dir: Path) -> None:
        running.request_stop(run_dir, "Kim", "2026-12-24T03:01:00+00:00", __version__)

    stoppable["meanwhile"] = meanwhile
    assert main([*stoppable["command"], "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    report, path = report_of(stoppable["root"])
    assert result == {
        "result_version": "1.1", "command": "run", "status": "cancelled", "reason": None,
        "message": None, "run_id": report["run_id"], "report": str(path),
        "stopped_at": "segment", "next_steps": report["next_steps"],
        "resume_command": run_cli.resume_command(path.parent), "running": None}
    # A run started by a program that did not say how is told to give `run` again.
    monkey = run_cli.invocation_of
    run_cli.invocation_of = lambda args, config: None
    try:
        assert main(stoppable["command"]) == 1
    finally:
        run_cli.invocation_of = monkey
    report, _ = report_of(stoppable["root"])
    assert report["status"] == "cancelled"
    assert report["next_steps"][0].endswith("give the same run again with the same inputs.")


def test_a_run_is_asked_once_and_the_marker_says_where_it_stands(stoppable: dict,
                                                                 capsys) -> None:
    seen: dict = {}

    def meanwhile(run_dir: Path) -> None:
        seen["before"] = running.look(run_dir)
        assert main(["stop", str(run_dir / "run-report.json"), "--by", "Kim"]) == 0
        assert main(["stop", str(run_dir), "--by", "Lee"]) == 0
        seen["after"] = running.look(run_dir)

    stoppable["meanwhile"] = meanwhile
    assert main(stoppable["command"]) == 1
    out = capsys.readouterr().out
    first, rest = json.JSONDecoder().raw_decode(out)
    second, _ = json.JSONDecoder().raw_decode(out[rest:].lstrip())
    assert (first["status"], second["status"]) == ("requested", "already_requested")
    assert second["stop_request"]["requested_by"] == "Kim"      # the first one stands
    report, _ = report_of(stoppable["root"])
    assert report["stop_request"]["requested_by"] == "Kim"
    # Marker 1.2: every stage and where it stands, as the stage that is going began.
    assert seen["before"]["stop_request"] is None
    assert seen["after"]["stop_request"]["requested_by"] == "Kim"
    assert seen["before"]["stages"] == [
        {"stage": "materials", "status": "skipped", "seconds": None},
        {"stage": "extract", "status": "running", "seconds": None},
        {"stage": "segment", "status": "pending", "seconds": None},
        {"stage": "convert", "status": "skipped", "seconds": None},
        *({"stage": stage, "status": "pending", "seconds": None}
          for stage in ("plan", "assemble", "validate", "export"))]


def test_a_request_that_comes_during_the_last_stage_stops_nothing(given: dict, capsys) -> None:
    # `given`'s extract ends the run for review by itself; the request comes while it works.
    kept = run_cli.extract_stage

    def extract(sources, settings, state):
        running.request_stop(state["run_dir"], "Kim", "2026-12-24T03:01:00+00:00", __version__)
        return kept(sources, settings, state)

    run_cli.extract_stage = extract
    try:
        assert main(given["command"]) == 1
    finally:
        run_cli.extract_stage = kept
    report, path = report_of(given["root"])
    assert (report["status"], report["stopped_at"]) == ("needs_review", "extract")
    assert report["stop_request"] == {"requested_by": "Kim", "note": None, "honoured": False,
                                      "requested_at": "2026-12-24T03:01:00+00:00"}
    assert "too late" in capsys.readouterr().out
    # It was taken away all the same: it stops no later run.
    assert not (path.parent / "stop-request.json").exists()
    assert main(given["command"]) == 1
    assert report_of(given["root"])[0]["stop_request"] is None


def test_a_stop_request_left_by_a_run_that_was_killed_does_not_cancel_the_next(
    stoppable: dict, capsys
) -> None:
    assert main(stoppable["command"]) == 1                 # a first run, to have the folder
    report, path = report_of(stoppable["root"])
    assert report["status"] == "needs_review"
    # A second run is asked to stop and is killed before it reads the request.
    marker = left_marker(path.parent, os.getpid(), run_id=report["run_id"])
    assert main(["stop", str(path.parent), "--by", "Kim"]) == 0
    left_marker(path.parent, gone_pid(), run_id=report["run_id"])
    assert (path.parent / "stop-request.json").is_file() and marker.is_file()
    capsys.readouterr()
    # Nobody asked the third run to stop: it is not cancelled, and says what it found.
    assert main(stoppable["command"]) == 1
    said = capsys.readouterr().err
    assert "without finishing" in said
    assert "a request to stop an earlier run" in said and "was removed" in said
    again, _ = report_of(stoppable["root"])
    assert again["status"] == "needs_review" and again["stopped_at"] == "segment"
    assert again["stop_request"] is None
    assert sorted(entry.name for entry in path.parent.iterdir()) == [
        "review.html", "run-report.json"]
    # The same with a request whose marker was of this very process at another time.
    left_marker(path.parent, os.getpid(), run_id=report["run_id"])
    assert main(["stop", str(path.parent), "--by", "Kim"]) == 0
    (path.parent / "running.json").unlink()
    assert main(stoppable["command"]) == 1
    assert report_of(stoppable["root"])[0]["status"] == "needs_review"
    assert not (path.parent / "stop-request.json").exists()


def test_stop_is_refused_for_a_run_that_is_not_going(given: dict, tmp_path: Path,
                                                     capsys) -> None:
    assert main(given["command"]) == 1
    report, path = report_of(given["root"])
    before = sorted(entry.name for entry in path.parent.iterdir())

    def refused(code: int, reason: str, *arguments: str) -> dict:
        capsys.readouterr()
        assert main(["stop", *arguments]) == code
        said = capsys.readouterr()
        answer = json.loads(said.out)
        assert answer["reason"] == reason and answer["message"] in said.err
        assert answer["status"] == ("refused" if code == 1 else "error")
        return answer

    # The run ended: there is nothing to stop, and nothing is left to stop a later one.
    assert "No run is going" in refused(1, "not_running", str(path.parent), "--by", "Kim")[
        "message"]
    refused(1, "not_running", str(path), "--by", "Kim")
    left_marker(path.parent, gone_pid(), run_id=report["run_id"])
    refused(1, "interrupted", str(path.parent), "--by", "Kim")
    left_marker(path.parent, os.getpid(), host="another-machine")
    refused(1, "cannot_check", str(path.parent), "--by", "Kim")
    (path.parent / "running.json").unlink()
    assert sorted(entry.name for entry in path.parent.iterdir()) == before
    # Bad input: nobody named, no such folder.
    left_marker(path.parent, os.getpid(), run_id=report["run_id"])
    refused(2, "bad_input", str(path.parent))
    refused(2, "bad_input", str(path.parent), "--by", "  ")
    refused(2, "bad_input", str(tmp_path / "nowhere"), "--by", "Kim")
    assert not (path.parent / "stop-request.json").exists()
    # `run` itself still stops where it stopped: `stop` ran nothing.
    assert len(given["calls"]) == 1
