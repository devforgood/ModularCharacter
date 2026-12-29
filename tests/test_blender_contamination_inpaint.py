"""`texture-contamination inpaint` with a stand-in for ComfyUI, in a real Blender. What an
image model really paints is not tested here."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from conftest import REPO_ROOT
from fake_comfyui import FakeComfyUI
from jsonschema import Draft202012Validator
from test_blender_contamination_repair import repair, textures
from test_blender_texture_contamination import figure, inspect

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = [pytest.mark.blender, pytest.mark.usefixtures("quick_pictures")]
SIZE = (768, 768)
CLOTH, SKIN = (31, 51, 115), (204, 148, 120)


@pytest.fixture(scope="module")
def stained(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A figure with a stain on its cloth, inspected; region 0 is the stain."""
    folder = tmp_path_factory.mktemp("stained")
    source = figure(blender, folder, "stain", "rough")
    assert len(inspect(source, blender)[1]["regions"]) == 1
    return folder


@pytest.fixture
def asset(stained: Path, tmp_path: Path) -> tuple[Path, Path]:
    shutil.copytree(stained, tmp_path / "asset")
    folder, = (tmp_path / "asset" / "out").glob("asset-*/texture-contamination")
    return tmp_path / "asset" / "figure.blend", folder


def inpaint(asset: tuple[Path, Path], blender: str, *options: str) -> tuple[int, dict]:
    source, folder = asset
    code = main(["texture-contamination", "inpaint", str(folder), "--source", str(source),
                 "--labels", str(source.with_name("labels.json")), "--blender", blender,
                 *options])
    if code == 2:
        return code, {}
    report = json.loads((folder / "inpaint" / "texture-inpaint.json").read_text(encoding="utf-8"))
    schema = json.loads((REPO_ROOT / "schemas" / "texture-contamination-inpaint.schema.json")
                        .read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(report)
    assert not list((folder / "inpaint").glob(".*"))
    return code, report


def test_a_painting_that_fits_is_laid_on_the_stain_alone(
        blender: str, asset: tuple[Path, Path], capsys: pytest.CaptureFixture) -> None:
    numpy = pytest.importorskip("numpy")
    source, folder = asset
    before = sha256_file(source)
    with FakeComfyUI(colour=CLOTH, size=SIZE, grains=(6,)) as server:
        code, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0",
                               "--describe", "blue wool", "--seed", "5", "--attempts", "3")
    region, = report["regions"]
    assert code == 0 and report["status"] == "painted" and report["ai_stage"] == "completed"
    assert region["accepted"] == 5 and len(region["attempts"]) == 1 and len(server.prompts) == 1
    asked = server.prompts[0]["prompt"]
    assert asked["4"]["inputs"]["text"].startswith("blue wool, ")
    assert asked["8"]["inputs"]["seed"] == 5 and asked["8"]["inputs"]["denoise"] == 0.7
    assert region["closeup"]["direction"][0] == pytest.approx(1.0, abs=0.02)
    assert report["models"][0]["status"] == "approved" and not report["models"][0]["file_verified"]
    # The model never sees the stain: the picture it gets holds the cloth's colour there.
    sent = {name.rsplit("_", 1)[1]: data for name, data in server.uploads.items()}
    assert set(sent) == {"input.png", "mask.png"}

    code, repaired = repair(folder, source, blender, "--inpainted", "--reviewer", "somebody")
    entry, = repaired["regions"]
    assert entry["method"] == "inpainting" and entry["donor"] is None
    assert entry["painting"]["seed"] == 5 and not entry["quality"]["still_found"]
    # The model's file could not be hashed here, so nobody can accept what it made.
    assert code == 1 and "model_not_approved" in repaired["review_reasons"]
    assert sha256_file(source) == before
    colour, rough = entry["maps"]
    assert colour["without_detail"] < 0.05
    assert rough["repaired"] and rough["without_detail"] == 1.0     # not from the painting
    old = textures(blender, source.parent, source)
    new = textures(blender, source.parent, folder / "repair" / "repaired.blend")
    height, across = numpy.meshgrid((numpy.arange(512) + 0.5) / 512 * 1.8,
                                    (numpy.arange(512) + 0.5) / 512 * 0.4 * numpy.pi,
                                    indexing="ij")
    away = numpy.hypot(numpy.minimum(across, 0.4 * numpy.pi - across), height - 1.4)
    for name, wanted in (("Base", (0.12, 0.20, 0.45)), ("Roughness", (0.8,) * 3)):
        changed = (old[name] != new[name]).any(axis=2)
        assert changed[away < 0.05].all() and not changed[away > 0.08].any()
        assert numpy.allclose(new[name][away < 0.05][:, :3], wanted, atol=0.05)

    # What is accepted is what was looked at: a painting that changed is refused.
    painted = folder / "inpaint" / region["file"]
    painted.write_bytes(painted.read_bytes() + b"0")
    assert repair(folder, source, blender, "--inpainted")[0] == 2
    assert region["file"] in capsys.readouterr().err
    inspect(source, blender)
    assert not (folder / "inpaint").exists()


def test_a_painting_that_does_not_fit_is_never_used(
        blender: str, asset: tuple[Path, Path], capsys: pytest.CaptureFixture) -> None:
    source, folder = asset
    with FakeComfyUI(colour=(0, 255, 0), size=SIZE) as server:
        code, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0")
    region, = report["regions"]
    assert code == 1 and report["status"] == "failed" and region["accepted"] is None
    assert [one["seed"] for one in region["attempts"]] == [0, 1]
    assert all("another_shade" in one["rejected"] for one in region["attempts"])
    assert repair(folder, source, blender, "--inpainted")[0] == 2
    assert "No painting fitted" in capsys.readouterr().err
    with FakeComfyUI(colour=CLOTH) as server:      # 8 x 8 pixels
        _, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0",
                            "--attempts", "1")
    assert report["regions"][0]["attempts"][0]["rejected"] == [
        "unusable: It is 8 x 8 pixels, not 768 x 768."]


def test_without_a_server_or_an_approved_model_nothing_is_painted(
        blender: str, asset: tuple[Path, Path], tmp_path: Path,
        capsys: pytest.CaptureFixture) -> None:
    source, folder = asset
    code, report = inpaint(asset, blender, "--comfyui-url", "http://127.0.0.1:9",
                           "--regions", "0")
    assert code == 1 and report["status"] == report["ai_stage"] == "unavailable"
    registry = json.loads((REPO_ROOT / "config" / "comfyui" / "models.json")
                          .read_text(encoding="utf-8"))
    registry["models"][0]["status"] = "pending"
    path = tmp_path / "models.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    with FakeComfyUI() as server:
        code, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0",
                               "--registry", str(path))
        assert code == 1 and report["ai_stage"] == "blocked"
        assert not server.uploads and not server.prompts
    with FakeComfyUI(fail_jobs=True) as server:
        code, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0")
    assert code == 1 and report["ai_stage"] == "failed" and "boom" in report["messages"][0]
    with FakeComfyUI(stall=True) as server:
        code, report = inpaint(asset, blender, "--comfyui-url", server.url, "--regions", "0",
                               "--timeout", "0.1")
    assert code == 1 and "did not finish" in report["messages"][0]
    assert ("/queue", {"delete": ["job1"]}) in server.posts
    # Which regions need it is for `repair` to say, and here it needs none.
    capsys.readouterr()
    assert inpaint(asset, blender)[0] == 2 and "Run `repair` first" in capsys.readouterr().err
    repair(folder, source, blender)
    code, report = inpaint(asset, blender, "--comfyui-url", "http://127.0.0.1:9")
    assert code == 0 and report["status"] == "nothing_to_paint" and report["ai_stage"] == "not_run"
    for options in (("--comfyui-url", "http://example.com"), ("--denoise", "2"),
                    ("--attempts", "0"), ("--regions", "9")):
        assert inpaint(asset, blender, *options)[0] == 2
