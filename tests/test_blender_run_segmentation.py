"""`modularcharacter run` on a mesh of body and clothing: the stage that divides it.

Kept apart from test_blender_run.py so that the two files run on different workers; the name puts
this one in the segmentation group of CI (tests/conftest.py)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import test_blender_segmentation as segmentation
from test_blender_run import pictures_for_review, read, run, statuses

from modularcharacter.cli import main

pytestmark = [segmentation.pytestmark, pytest.mark.usefixtures("quick_pictures")]
# The one-mesh character of the segmentation tests, and their stand-in for the model.
character = segmentation.character
sam2_stand_in = segmentation.sam2_stand_in


def test_a_mesh_of_body_and_clothing_is_divided_and_stops_for_its_review(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_a.fbx"
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"schema_version": "1.0", "object": "Body", "face_count": 6,
                                  "labels": ["clothing"] * 3 + ["body"] * 3}), encoding="utf-8")
    blend = "extraction:\n  export_format: blend\n"
    more = ("--segment-labels", str(labels))
    code, report = run(tmp_path, blender, source, config=blend, more=more)
    # A box cut along its edges: the segmentation needs review, and the gate holds it.
    assert code == 1 and report["status"] == "needs_review" and report["stopped_at"] == "plan"
    assert statuses(report) == {"materials": "skipped", "extract": "passed",
                                "segment": "needs_review", "convert": "skipped",
                                "plan": "needs_review", "assemble": "not_run",
                                "validate": "not_run", "export": "not_run"}
    assert report["segmentation_labels"]["kind"] == "labels"
    assert report["segmentation_labels"]["sha256"] == hashlib.sha256(
        labels.read_bytes()).hexdigest()
    segmented = report["stages"][2]
    assert len(segmented["outputs"]) == 5 and "low_confidence" in segmented["findings"][-1]
    assert "--subject segmentation" in report["next_steps"][0]
    pictures_for_review(tmp_path, report, {"segmentation_body", "segmentation_clothing"})

    [workspace] = report["workspaces"]
    # The pictures the run drew are named as what was looked at, where it could draw them.
    review = tmp_path / "runs" / report["run_id"] / "review"
    pictures = sorted(review.glob("segmentation_body.png")) + sorted(
        review.glob("segmentation_clothing.png"))
    assert main(["approve", str(tmp_path / workspace), "--subject", "segmentation",
                 "--reviewer", "Kim", *(["--reviewed", *map(str, pictures)] if pictures else [])
                 ]) == 0
    [approval] = json.loads((tmp_path / workspace / "approvals.json").read_text(
        encoding="utf-8"))["approvals"]
    assert approval["kind"] == "human"
    assert [picture["name"] for picture in approval["reviewed"]] == [p.name for p in pictures]
    for picture, path in zip(approval["reviewed"], pictures, strict=True):
        assert picture["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert picture["of"] in approval["files"].values()    # drawn of an approved part file
    code, again = run(tmp_path, blender, source, config=blend, more=more)
    assert again["run_id"] == report["run_id"]
    # Neither extracted nor segmented again, so the approval is of the files that are there.
    assert "not extracted again" in again["stages"][1]["findings"][0]
    assert "not segmented again" in again["stages"][2]["findings"][0]
    assert again["stages"][2]["outputs"] == segmented["outputs"]
    assert statuses(again)["plan"] == "passed" and statuses(again)["assemble"] == "passed"
    assert len(again["policy"]["approvals_used"]) == 1
    # The halves of the box are open where they were cut: validation asks a person.
    assert again["stopped_at"] == "validate" and statuses(again)["export"] == "not_run"

    # Other labels are another run and another segmentation; the approval does not carry over.
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"schema_version": "1.0", "object": "Body", "face_count": 6,
                                 "labels": ["clothing"] * 2 + ["body"] * 4}), encoding="utf-8")
    settings = tmp_path / "pipeline.yaml"
    assert main(["run", str(source), "--output-root", str(tmp_path), "--blender", blender,
                 "--config", str(settings), "--segment-labels", str(other)]) == 1
    reports = [read(path) for path in (tmp_path / "runs").glob("*/run-report.json")]
    assert len(reports) == 2
    [changed] = [found for found in reports if found["run_id"] != report["run_id"]]
    assert changed["stopped_at"] == "plan" and changed["policy"]["approvals_used"] == []
    assert "not segmented again" not in changed["stages"][2]["findings"][0]


def test_segmentation_in_a_run_takes_one_input_and_an_existing_label_file(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    labels = tmp_path / "labels.json"
    labels.write_text("{}", encoding="utf-8")
    common = ["--output-root", str(tmp_path / "out"), "--blender", blender]
    assert main(["run", str(assets / "humanoid_a.fbx"), str(assets / "humanoid_a_shifted.fbx"),
                 "--segment-labels", str(labels), *common]) == 2
    assert "one input" in capsys.readouterr().err
    assert main(["run", str(assets / "humanoid_a.fbx"),
                 "--segment-shell-labels", str(tmp_path / "none.json"), *common]) == 2
    assert not (tmp_path / "out").exists()
    # A label file `segment` cannot use fails the stage, and the report says why.
    assert main(["run", str(assets / "humanoid_a.fbx"), "--segment-labels", str(labels),
                 *common]) == 1
    [path] = (tmp_path / "out" / "runs").glob("*/run-report.json")
    report = read(path)
    assert report["status"] == "failed" and report["stopped_at"] == "segment"
    assert report["stages"][2]["findings"]


def test_words_for_local_models_label_shells_and_leave_the_rest_to_a_person(
    blender: str, character: Path, tmp_path: Path, monkeypatch
) -> None:
    """The model is a stand-in that paints from the true labels; see test_sam2_local.py."""
    from modularcharacter import segment_cli
    painted = sam2_stand_in(blender, character)
    hidden: list[str] = []

    def run_sam2(python, script, job, *rest, **more):
        found = painted(python, script, job, *rest, **more)
        for label in hidden:          # as if the model had found nothing of that kind
            for mask in Path(job["output_dir"]).glob(f"*_{label}.png"):
                mask.unlink()
            found["masks"] = [mask for mask in found["masks"]
                              if not mask["file"].endswith(f"_{label}.png")]
        return found

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    checkpoint, python = tmp_path / "sam2.1_hiera_tiny.pt", tmp_path / "python"
    checkpoint.write_bytes(b"not")
    python.write_bytes(b"")
    detector = tmp_path / "detector"
    detector.mkdir()
    (detector / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("SAM2_PYTHON", str(python))
    monkeypatch.setenv("SAM2_CHECKPOINT", str(checkpoint))
    monkeypatch.setenv("GROUNDING_DINO_MODEL", str(detector))
    blend = "extraction:\n  export_format: blend\n"

    def words(name: str, other: str) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps({"clothing": ["sleeve", other], "body": ["skin"]}),
                        encoding="utf-8")
        return path

    # Every shell found: the parts go on to the gate like any others.
    root = tmp_path / "all"
    root.mkdir()
    given = words("all.json", "glove")
    code, report = run(root, blender, character, config=blend,
                       more=("--segment-words", str(given)))
    assert report["segmentation_labels"] == {
        "kind": "words", "file_name": "all.json",
        "sha256": hashlib.sha256(given.read_bytes()).hexdigest()}
    assert statuses(report)["segment"] == "passed" and report["stopped_at"] == "plan"
    assert "The masks decided 2 of 2 shells" in report["stages"][2]["findings"][-1]
    code, again = run(root, blender, character, config=blend,
                      more=("--segment-words", str(given)))
    assert "not segmented again" in again["stages"][2]["findings"][0]

    # A shell the model found nothing on has no label, and nobody plans a part of unknown.
    hidden.append("accessory")
    root = tmp_path / "some"
    root.mkdir()
    code, report = run(root, blender, character, config=blend,
                       more=("--segment-words", str(words("some.json", "boot"))))
    assert code == 1 and report["status"] == "needs_review"
    assert report["stopped_at"] == "segment" and statuses(report)["plan"] == "not_run"
    assert "The masks decided 1 of 2 shells" in report["stages"][2]["findings"][-1]
    voted = root / report["workspaces"][0] / "segmentation" / "shell-labels-voted.json"
    # The run leaves what a person needs to name the rest: the labels so far, to fill
    # in, outside the workspace, and a picture of every shell.
    run_dir = root / "runs" / report["run_id"]
    todo = run_dir / "shell-labels-to-complete.json"
    assert read(todo) == read(voted)
    assert report["stages"][2]["outputs"][-1]["path"].endswith("shell-labels-to-complete.json")
    [open_shell] = [number for number, label in read(todo)["shells"].items()
                    if label == "unknown"]
    hint = report["next_steps"][0]
    assert f"1 shells have no label: {open_shell}." in hint
    assert f"--segment-shell-labels {todo}" in hint
    [pictures] = run_dir.glob("shells/*/segmentation/shells")
    assert str(pictures) in hint and (pictures / f"shell_{int(open_shell):03d}.png").is_file()
    # The listing did not touch the segmentation in the workspace.
    assert voted.is_file() and (voted.parent / "segmentation-report.json").is_file()

    # A person fills it in. Stopping again at the same place keeps what they wrote.
    todo.write_text(json.dumps(read(todo)).replace('"unknown"', '"accessory"'),
                    encoding="utf-8")
    code, again = run(root, blender, character, config=blend,
                      more=("--segment-words", str(tmp_path / "some.json")))
    assert again["stopped_at"] == "segment" and "unknown" not in todo.read_text("utf-8")
    code, done = run(root, blender, character, config=blend,
                     more=("--segment-shell-labels", str(todo)))
    assert statuses(done)["segment"] in ("passed", "needs_review")
    assert done["stopped_at"] == "plan"


def test_words_without_a_model_fail_the_stage_and_say_what_is_missing(
    blender: str, assets: Path, tmp_path: Path, monkeypatch
) -> None:
    for variable in ("SAM2_PYTHON", "SAM2_CHECKPOINT", "GROUNDING_DINO_MODEL"):
        monkeypatch.delenv(variable, raising=False)
    words = tmp_path / "words.json"
    words.write_text(json.dumps({"clothing": ["sleeve"], "body": ["skin"]}), encoding="utf-8")
    code, report = run(tmp_path, blender, assets / "humanoid_a.fbx",
                       more=("--segment-words", str(words)))
    assert code == 1 and report["status"] == "failed" and report["stopped_at"] == "segment"
    assert "SAM 2 needs" in report["stages"][2]["findings"][0]
