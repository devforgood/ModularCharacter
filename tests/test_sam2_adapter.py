"""Tests for what goes into and comes out of the SAM 2 adapter. No model runs:
the script that would run it is replaced by small scripts run with this Python."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from modularcharacter.adapters.vision import sam2
from modularcharacter.adapters.vision.sam2 import Sam2Error
from modularcharacter.segment_cli import main

VIEWS = ["front", "back", "front_left"]
SIZE = 256


def prompts(**changes) -> dict:
    prompt = {"label": "clothing", "points": [[10, 20, 1], [30, 40, 0]], "box": None}
    prompt.update(changes)
    return {"front": [prompt]}


def test_prompts_are_taken_as_given() -> None:
    found = sam2.parse_prompts({"front": [{"label": "clothing", "points": [[10, 20, 1]]}],
                                "front_left": [{"label": "accessory", "box": [0, 0, 50, 60]}],
                                "back": []}, VIEWS, SIZE)
    assert found == {
        "front": [{"label": "clothing", "points": [[10, 20, 1]], "box": None}],
        "front_left": [{"label": "accessory", "points": [], "box": [0, 0, 50, 60]}],
        "back": []}


@pytest.mark.parametrize("wrong", [
    [], {}, {"top": []}, {"front": {}}, {"front": []},
    prompts(label="unknown"), prompts(label="trousers"),
    prompts(points=[[10, 20]]), prompts(points=[[10, 20, 2]]), prompts(points=[[10, 20, True]]),
    prompts(points=[[256, 20, 1]]), prompts(points=[[-1, 20, 1]]), prompts(points=[["a", 1, 1]]),
    prompts(points=[[30, 40, 0]]),                       # nothing says where the thing is
    prompts(box=[0, 0, 300, 10]), prompts(box=[50, 0, 10, 10]), prompts(box=[0, 0, 10]),
])
def test_prompts_that_cannot_be_used_are_refused(wrong: object) -> None:
    with pytest.raises(Sam2Error):
        sam2.parse_prompts(wrong, VIEWS, SIZE)


def test_seeds_are_the_labelled_faces() -> None:
    labels = ["unknown", "clothing", "body", "unknown", "clothing", "accessory"]
    assert sam2.seeds_from_labels(labels) == {"body": [2], "clothing": [1, 4], "accessory": [5]}
    with pytest.raises(Sam2Error):
        sam2.seeds_from_labels(["unknown"] * 4)


def test_the_configuration_follows_the_checkpoint_name() -> None:
    assert sam2.config_for(Path("sam2.1_hiera_small.pt"), None).endswith("sam2.1_hiera_s.yaml")
    assert sam2.config_for(Path("mine.pt"), "configs/mine.yaml") == "configs/mine.yaml"
    with pytest.raises(Sam2Error):
        sam2.config_for(Path("mine.pt"), None)


def test_files_come_from_the_option_or_the_environment(tmp_path: Path, monkeypatch) -> None:
    there = tmp_path / "model.pt"
    there.write_bytes(b"x")
    monkeypatch.delenv("SAM2_CHECKPOINT", raising=False)
    with pytest.raises(Sam2Error, match="--sam2-checkpoint"):
        sam2.find_file(None, "SAM2_CHECKPOINT", "a checkpoint", "--sam2-checkpoint")
    assert sam2.find_file(there, "SAM2_CHECKPOINT", "a checkpoint", "--x") == there.resolve()
    monkeypatch.setenv("SAM2_CHECKPOINT", str(there))
    assert sam2.find_file(None, "SAM2_CHECKPOINT", "a checkpoint", "--x") == there.resolve()
    with pytest.raises(Sam2Error, match="not found"):
        sam2.find_file(tmp_path / "gone.pt", "SAM2_CHECKPOINT", "a checkpoint", "--x")


RESULT = {"adapter": "sam2", "config": "c.yaml", "device": "cpu", "device_name": None,
          "checkpoint": {"file_name": "m.pt", "sha256": "0" * 64, "size_bytes": 1},
          "versions": {"torch": "0"}, "seconds": 0.1, "views_without_prompts": [], "masks": []}


def stand_in(tmp_path: Path, body: str) -> Path:
    script = tmp_path / "stand_in.py"
    script.write_text("import json, sys\njob, result = sys.argv[2], sys.argv[4]\n" + body,
                      encoding="utf-8")
    return script


def run(tmp_path: Path, body: str) -> dict:
    return sam2.run_sam2(Path(sys.executable), stand_in(tmp_path, body), {"size": 64},
                         tmp_path / "job.json", tmp_path / "result.json", timeout_seconds=60)


def test_the_model_is_given_the_job_and_its_report_is_returned(tmp_path: Path) -> None:
    found = run(tmp_path, f"given = json.load(open(job))\nassert given == {{'size': 64}}\n"
                          f"json.dump({RESULT!r}, open(result, 'w'))\n".replace("None", "None"))
    assert found["device"] == "cpu" and found["checkpoint"]["file_name"] == "m.pt"
    assert not (tmp_path / "job.json").exists() and not (tmp_path / "result.json").exists()


@pytest.mark.parametrize(("body", "message"), [
    ("sys.exit('no CUDA here')\n", "no CUDA here"),
    ("pass\n", "no readable result"),
    ("open(result, 'w').write('{')\n", "no readable result"),
    ("json.dump({'masks': []}, open(result, 'w'))\n", "reported no"),
])
def test_a_model_that_fails_or_says_nothing_is_an_error(
        tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(Sam2Error, match=message):
        run(tmp_path, body)
    assert not (tmp_path / "job.json").exists()


def test_a_python_that_is_not_there_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(Sam2Error, match="could not be run"):
        sam2.run_sam2(tmp_path / "nowhere" / "python", tmp_path / "s.py", {},
                      tmp_path / "job.json", tmp_path / "result.json")


def test_asking_for_sam2_without_saying_where_it_is_is_bad_input(
        tmp_path: Path, monkeypatch, capsys) -> None:
    for name in ("SAM2_PYTHON", "SAM2_CHECKPOINT"):
        monkeypatch.delenv(name, raising=False)
    asset, seeds = tmp_path / "a.blend", tmp_path / "seeds.json"
    asset.write_bytes(b"")
    seeds.write_text(json.dumps({"labels": ["clothing"]}), encoding="utf-8")
    assert main([str(asset), "--sam2-seeds", str(seeds)]) == 2
    assert "--sam2-checkpoint" in capsys.readouterr().err
    checkpoint = tmp_path / "sam2.1_hiera_tiny.pt"
    checkpoint.write_bytes(b"x")
    assert main([str(asset), "--sam2-seeds", str(seeds),
                 "--sam2-checkpoint", str(checkpoint)]) == 2
    assert "--sam2-python" in capsys.readouterr().err
    assert main([str(asset), "--sam2-seeds", str(seeds), "--labels", str(seeds)]) == 2
