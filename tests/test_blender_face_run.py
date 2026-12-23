"""`face run` and `face validate`: every step of a face repair in one, with stand-ins for the
landmark model and ComfyUI. What the results come to is tested in test_face_verdict.py."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import pending_registry, run_blender
from fake_comfyui import FakeComfyUI
from jsonschema import Draft202012Validator
from test_blender_face_regions import ROOT, model_files, painter

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = pytest.mark.blender


def run_all(source: Path, tmp_path: Path, blender: str, *extra: str) -> tuple[int, dict, Path]:
    code = main(["face", "run", str(source), "--blender", blender, "--output-root",
                 str(tmp_path / "out"), *model_files(tmp_path), *extra])
    path = next((tmp_path / "out").glob("*/face/face-run.json"))
    return code, run_report(path.parent), path.parent


def run_report(folder: Path) -> dict:
    report = json.loads((folder / "face-run.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "face-run.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(report)
    return report


@pytest.fixture(scope="module")
def smooth(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("smooth") / "character.blend"
    made = run_blender(blender, "--python-exit-code", "1", "--python",
                       str(ROOT / "tests" / "blender" / "make_face_fixture.py"), "--", str(path),
                       "smooth")
    assert path.is_file(), made.stdout + made.stderr
    return path


def approved(tmp_path: Path) -> Path:
    data = json.loads((ROOT / "config" / "comfyui" / "models.json").read_text("utf-8"))
    data["models"][0].update(status="approved", approved_by="test", approved_on="2026-12-23")
    path = tmp_path / "models.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_one_command_repairs_a_face_and_a_person_accepts_it(
        smooth: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    before = sha256_file(smooth)
    with FakeComfyUI(colour=(205, 155, 130), size=(256, 256), grains=(10,)) as fake:
        code, report, folder = run_all(smooth, tmp_path, blender, "--comfyui-url", fake.url,
                                       "--registry", str(approved(tmp_path)))
    assert code == 1 and report["status"] == "review_required", report
    assert report["hard_fails"] == [] and report["blocked_by"] == []
    assert "painted_by_an_image_model" in report["review_reasons"]
    assert [one["command"] for one in report["steps"]] == [
        "diagnose", "repair", "apply", "diagnose"]
    assert {view["view"]: view["moved"] for view in report["views"]} == {
        "front": 0.0, "front_left": 0.0, "front_right": 0.0}
    assert (folder / "review.png").is_file() and report["result"] == "applied/repaired.blend"
    assert not (folder / ".recheck").exists() and sha256_file(smooth) == before

    assert main(["face", "validate", str(folder)]) == 1          # nobody has looked yet
    assert run_report(folder)["status"] == "review_required"
    assert main(["face", "validate", str(folder), "--reviewer", "Kim", "--note", "good"]) == 0
    accepted = run_report(folder)
    assert accepted["status"] in ("succeeded", "partially_succeeded")
    assert accepted["approval"]["reviewer"] == "Kim"
    assert accepted["approval"]["result_sha256"] == sha256_file(folder / accepted["result"])
    # Accepted is what was looked at: anything changed since is not.
    (folder / "review.png").write_bytes(b"another picture")
    capsys.readouterr()
    assert main(["face", "validate", str(folder), "--reviewer", "Kim"]) == 2
    assert "review.png" in capsys.readouterr().err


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
        smooth: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    code, report, folder = run_all(smooth, tmp_path, blender, "--ai-mode", "optional",
                                   "--comfyui-url", "http://127.0.0.1:9")
    assert code == 1 and report["status"] == "skipped" and report["result"] is None
    assert main(["face", "validate", str(folder), "--reviewer", "Kim"]) == 1
