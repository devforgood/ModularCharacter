"""`texture-contamination inspect` on a generated figure, in a real Blender."""
from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = [pytest.mark.blender, pytest.mark.usefixtures("quick_pictures")]


def figure(blender: str, folder: Path, *kinds: str) -> Path:
    path = folder / "figure.blend"
    made = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                       str(REPO_ROOT / "tests" / "blender" / "make_contamination_fixture.py"),
                       "--", str(path), *kinds)
    assert path.is_file(), made.stdout + made.stderr
    return path


def inspect(source: Path, blender: str, labels: Path | None = None) -> tuple[int, dict, Path]:
    code = main(["texture-contamination", "inspect", str(source), "--labels",
                 str(labels or source.with_name("labels.json")),
                 "--output-root", str(source.parent / "out"), "--blender", blender])
    folder, = (source.parent / "out").glob("asset-*/texture-contamination")
    report = json.loads((folder / "texture-contamination.json").read_text(encoding="utf-8"))
    schema = json.loads((REPO_ROOT / "schemas" / "texture-contamination-report.schema.json")
                        .read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(report)
    assert not list(folder.glob(".*"))
    return code, report, folder


def test_a_clean_figure_passes(
        shipped_pictures: None, blender: str, tmp_path: Path) -> None:
    code, report, folder = inspect(figure(blender, tmp_path), blender)
    assert code == 0 and report["status"] == "completed" and report["regions"] == []
    assert report["surface"]["measured"] == 1.0
    # What was seen of it is on record for a clean one too; an edge at a slant may be missed.
    assert len(report["views"]["views"]) == 10 and report["surface"]["seen"] > 0.99
    assert report["textures"] == []
    assert [name for name in report["files"] if not name.startswith("views/")] == [
        "logs/search.log"]
    assert report["surface"]["area_by_label"]["body"] == pytest.approx(0.5, abs=1e-6)


def test_stains_are_found_across_the_seam_and_masked_in_the_texture(
        blender: str, tmp_path: Path) -> None:
    numpy = pytest.importorskip("numpy")
    source = figure(blender, tmp_path, "stain", "sleeve")
    before = sha256_file(source)
    code, report, folder = inspect(source, blender)
    assert code == 1 and report["status"] == "needs_review" and sha256_file(source) == before
    assert report["review_reasons"] == ["contamination_suspected"]
    assert {one["type"]: one["lies_on"] for one in report["regions"]} == {
        "skin_on_clothing": "clothing", "clothing_on_skin": "body"}
    # One region each, though the seam cuts the texture there.
    assert len(report["regions"]) == 2
    whole = 2 * math.pi * 0.2 * 1.8
    for region in report["regions"]:
        assert region["area_ratio"] == pytest.approx(math.pi * 0.05 ** 2 / whole, rel=0.2)
        assert region["center"][0] == pytest.approx(0.2, abs=0.01)
        assert region["center"][2] == pytest.approx(
            1.4 if region["lies_on"] == "clothing" else 0.4, abs=0.01)
        assert region["unsafe_to_repair"] == []
        texels = region["textures"][0]["texels"]
        assert texels == pytest.approx(region["area_ratio"] * 512 * 512, rel=0.05)
        # The faces it names are those that lie there: rows of 48, 0.03 high.
        rows = {face // 48 for face in region["faces"]}
        assert all(abs((row + 0.5) * 0.03 - region["center"][2]) < 0.08 for row in rows)
        # The views from the other side do not show it; from the front and the back its
        # edge is seen at a slant, in a few pixels.
        views = region["views"]
        verdicts = {entry["view"]: entry["verdict"] for entry in views["by_view"]}
        assert not verdicts.keys() & {"right", "front_right", "back_right", "top", "bottom"}
        assert {verdicts[name] for name in ("left", "front_left", "back_left")} == {"agrees"}
        assert views["agree"] == 1.0 and views["seen"] > 0.9
        pixel = report["views"]["ortho_scale"] / report["views"]["size"]
        straight, = (entry for entry in views["by_view"] if entry["view"] == "left")
        assert straight["pixels"] * pixel ** 2 == pytest.approx(
            region["area_ratio"] * whole, rel=0.05)
        assert region["picture"]["view"] == "left"
        assert region["textures"][0]["uv_islands"] == 1
    assert {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file()
            } == {*report["files"], "texture-contamination.json"}
    script = tmp_path / "read.py"
    script.write_text(
        "import bpy, numpy, sys\nimage = bpy.data.images.load(sys.argv[-2])\n"
        "flat = numpy.empty(len(image.pixels), dtype=numpy.float32)\n"
        "image.pixels.foreach_get(flat)\n"
        "numpy.save(sys.argv[-1], flat.reshape(image.size[1], image.size[0], 4)[..., 0] > 0.5)\n",
        encoding="utf-8")
    run_blender(blender, "--factory-startup", "--python", str(script), "--",
                str(folder / report["textures"][0]["mask"]), str(tmp_path / "mask.npy"))
    mask = numpy.load(tmp_path / "mask.npy")
    assert mask.sum() == sum(one["textures"][0]["texels"] for one in report["regions"])
    row = int(1.4 / 1.8 * 512)
    assert mask[row, 3] and mask[row, 508] and not mask[row, 256] and not mask[20].any()
    # From a texel to its region, and from a pixel of a view to the faces the region names.
    regions = numpy.load(gzip.open(folder / report["textures"][0]["region_map"]))
    assert ((regions >= 0) == mask).all()
    stain, = (one for one in report["regions"] if one["lies_on"] == "clothing")
    assert regions[row, 3] == stain["id"]
    faces = numpy.load(gzip.open(folder / "views" / "left_faces.npy.gz"))
    middle = 512 + int((1.4 - 0.9) / report["views"]["ortho_scale"] * 1024)
    assert faces[middle, 512] in stain["faces"]
    # The same input gives the same files, but for the log: Blender prints times in it.
    again = inspect(source, blender)[1]["files"]
    assert {**again, "logs/search.log": None} == {**report["files"], "logs/search.log": None}


def test_a_stain_no_view_shows_is_left_to_a_person(blender: str, tmp_path: Path) -> None:
    _, report, _ = inspect(figure(blender, tmp_path, "stain", "cover"), blender)
    region, = report["regions"]
    assert region["type"] == "ambiguous" and region["doubts"] == ["hardly_seen"]
    assert region["views"] == {"seen": 0.0, "agree": None, "by_view": []}
    assert region["picture"] is None and region["score"] == 0.0
    assert report["review_reasons"] == ["ambiguous_regions"]


def test_a_wall_behind_the_outer_one_does_not_hide_a_stain(blender: str, tmp_path: Path) -> None:
    _, report, _ = inspect(figure(blender, tmp_path, "stain", "lining"), blender)
    region, = (one for one in report["regions"] if one["type"] != "ambiguous")
    assert region["type"] == "skin_on_clothing" and region["views"]["seen"] == 1.0
    assert region["center"] == pytest.approx([0.2, 0.0, 1.4], abs=0.01)
    assert region["area_ratio"] == pytest.approx(
        math.pi * 0.05 ** 2 / (2 * 2 * math.pi * 0.2 * 1.8), rel=0.2)
    # Half of it, and where the flat faces bring both walls into one cube a little more.
    assert 0.5 <= report["surface"]["seen"] < 0.6


def test_texels_another_surface_shows_are_not_safe_to_repair(
        blender: str, tmp_path: Path) -> None:
    _, report, _ = inspect(figure(blender, tmp_path, "stain", "twin"), blender)
    region, = report["regions"]
    assert region["unsafe_to_repair"] == ["texels_shared"]
    assert region["textures"][0]["shared_texels"] == region["textures"][0]["texels"]


def test_what_cannot_be_measured_or_compared_is_never_clean(
        blender: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    source = figure(blender, tmp_path, "moved")
    code, report, _ = inspect(source, blender)
    assert code == 1 and report["review_reasons"] == ["surface_not_measured"]
    assert "moved by" in report["surface"]["not_measured_because"]
    labels = tmp_path / "all.json"
    labels.write_text(json.dumps({"object": "Figure", "faces": {}, "default": "clothing"}),
                      encoding="utf-8")
    assert "nothing_to_compare" in inspect(source, blender, labels)[1]["review_reasons"]
    labels.write_text(json.dumps({"object": "Nobody", "labels": []}), encoding="utf-8")
    code, report, _ = inspect(source, blender, labels)
    assert code == 1 and report["status"] == "failed" and report["regions"] == []
    labels.write_text(json.dumps({"labels": []}), encoding="utf-8")
    assert main(["texture-contamination", "inspect", str(source), "--labels", str(labels),
                 "--output-root", str(tmp_path / "none"), "--blender", blender]) == 2
    assert "--object" in capsys.readouterr().err
