"""`face run` when a repair is tried again, and when there is no ComfyUI.

Kept apart from test_blender_face_run.py so that the two long runs are on different workers."""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import pending_registry
from fake_comfyui import FakeComfyUI
from test_blender_face_regions import painter
import test_blender_face_run as face_run

from modularcharacter.cli import main

pytestmark = [pytest.mark.blender, pytest.mark.usefixtures("quick_pictures")]
run_all, run_report = face_run.run_all, face_run.run_report
smooth = face_run.smooth      # the fixture of that file, made once here too


def test_irises_of_another_colour_are_painted_again_less_freely_and_not_forever(
        smooth: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    with FakeComfyUI(colour=(60, 160, 90), size=(256, 256), grains=(10,)) as fake:
        code, report, folder = run_all(
            smooth, tmp_path, blender, "--comfyui-url", fake.url, "--allow-unapproved-model",
            "--registry", str(pending_registry(tmp_path)), "--max-retries", "1", "--attempts", "1", "--texture-scale", "1")
        seeds = [(sent["prompt"]["8"]["inputs"]["seed"], sent["prompt"]["8"]["inputs"]["denoise"])
                 for sent in fake.prompts]
    assert [one["command"] for one in report["steps"]].count("repair") == 2
    assert (0, 0.65) in seeds and (1, 0.52) in seeds
    assert "iris_colour_changed" in report["review_reasons"]
    assert report["blocked_by"] == ["model_not_approved"]
    assert main(["face", "validate", str(folder), "--reviewer", "Kim"]) == 1
    assert run_report(folder)["status"] == "review_required"
    assert not (folder / "repair_before").exists() and (folder / "repair").is_dir()


def test_a_run_without_comfyui_never_succeeds(
        shipped_pictures: None, smooth: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    code, report, folder = run_all(smooth, tmp_path, blender, "--ai-mode", "optional",
                                   "--comfyui-url", "http://127.0.0.1:9")
    assert code == 1 and report["status"] == "skipped" and report["result"] is None
    assert main(["face", "validate", str(folder), "--reviewer", "Kim"]) == 1
