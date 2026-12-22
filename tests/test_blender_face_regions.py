"""`face regions` in Blender. The landmark model is replaced by masks painted where the
fixture's parts are, except in the last test, which needs the model and a character."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from conftest import run_blender
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
SIZE = 128
# Boxes on the head, from its middle, in its own size: left, right, bottom, top. Left is +X.
PARTS = {"eyebrow_left": (.1, .4, .25, .35), "eyebrow_right": (-.4, -.1, .25, .35),
         "eye_left": (.1, .4, .05, .2), "eye_right": (-.4, -.1, .05, .2),
         "iris_left": (.2, .3, .05, .2), "iris_right": (-.3, -.2, .05, .2),
         "lips": (-.2, .2, -.35, -.25)}


@pytest.fixture(scope="module")
def character(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("face") / "character.blend"
    made = run_blender(blender, "--python-exit-code", "1", "--python",
                       str(ROOT / "tests" / "blender" / "make_face_fixture.py"), "--", str(path))
    assert path.is_file(), made.stdout + made.stderr
    return path


def painter(blender: str, folder: Path, found_in=("front", "front_left", "front_right")):
    """In place of the model: Blender paints where the parts are in each picture."""
    script = folder / "paint.py"
    script.write_text(f"""
import bpy, json, math, numpy, sys
job = json.load(open(sys.argv[-1])); size = job["size"]; parts = {PARTS!r}
# What core/face_repair places on this figure: from the ground to the hair's edge.
top, low = 1.79 + 0.5, 0.5
height = top - low; center = top - 0.165 * height; scale = 0.3 * height
views = []
for name, across in job["across"].items():
    masks = []
    boxes = dict(parts, face_skin=(-.5, .5, -.5, .5))
    drawn = {{}}
    columns, rows = numpy.meshgrid((numpy.arange(size) + .5), (numpy.arange(size) + .5))
    for region, (l, r, b, t) in boxes.items():
        x = (columns / size - .5) * scale / across - job["shift"][name] / across
        z = (rows / size - .5) * scale + center - 2.1
        drawn[region] = ((x / .24 >= l) & (x / .24 < r) & (z / .24 >= b) & (z / .24 < t))
    for side in ("left", "right"):
        drawn["eye_" + side] &= ~drawn["iris_" + side]
    for region in parts:
        drawn["face_skin"] &= ~drawn[region]
    for region, mask in drawn.items():
        file = name + "_" + region + ".png"
        image = bpy.data.images.new(file, size, size)
        pixels = numpy.ones((size, size, 4), dtype=numpy.float32); pixels[..., :3] = mask[..., None]
        image.pixels.foreach_set(pixels.ravel()); image.filepath_raw = job["output_dir"] + "/" + file
        image.file_format = "PNG"; image.save()
        masks.append({{"file": file, "region": region, "pixel_count": int(mask.sum())}})
    views.append({{"view": name, "detected": True, "landmark_count": 478, "masks": masks,
                  "face_box": [size * .3, size * .3, size * .7, size * .6]}})
json.dump(views, open(job["answer"], "w"))
""", encoding="utf-8")

    def run(python, script_path, job, job_path, result_path, timeout_seconds=600):
        Path(job["output_dir"]).mkdir(parents=True, exist_ok=True)
        cosine = {"front": 1.0, "front_left": 0.5 ** 0.5, "front_right": 0.5 ** 0.5}
        note, answer = folder / "paint.json", folder / "answer.json"
        note.write_text(json.dumps({
            **job, "answer": str(answer), "across": {name: cosine[name] for name in found_in},
            # The views turn about a point 0.05 behind the head, where the hair is.
            "shift": {name: {"front": 0.0, "front_left": -0.05 * cosine[name],
                             "front_right": 0.05 * cosine[name]}[name] for name in found_in}}),
            encoding="utf-8")
        made = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                           str(script), "--", str(note))
        assert made.returncode == 0, made.stdout + made.stderr
        painted = {view["view"]: view for view in json.loads(answer.read_text())}
        return {"adapter": "mediapipe_face_landmarker", "seconds": 0.1, "versions": {},
                "model": {"file_name": "m.task", "sha256": "1" * 64, "size_bytes": 1},
                "thresholds": {}, "views": [painted.get(name, {
                    "view": name, "detected": False, "landmark_count": 0, "masks": [],
                    "face_box": None}) for name in job["views"]]}
    return run


def regions(character: Path, tmp_path: Path, blender: str, *extra: str) -> tuple[int, dict, Path]:
    code = main(["face", "regions", str(character), "--blender", blender, "--output-root",
                 str(tmp_path / "out"), "--view-size", str(SIZE), "--render-samples", "1", *extra])
    path = next((tmp_path / "out").glob("*/face/face-regions.json"))
    report = json.loads(path.read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "face-regions.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(report)
    return code, report, path.parent


def model_files(tmp_path: Path) -> list[str]:
    for name in ("python", "m.task"):
        (tmp_path / name).write_bytes(b"x")
    return ["--landmarker-python", str(tmp_path / "python"),
            "--landmarker-model", str(tmp_path / "m.task")]


def test_the_parts_painted_in_the_pictures_are_found_on_the_posed_head(
        character: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    before = sha256_file(character)
    code, report, folder = regions(character, tmp_path, blender, *model_files(tmp_path))
    assert code == 0 and report["status"] == "completed", report["review_reasons"]
    assert sha256_file(character) == before and report["source"]["unchanged"]
    # The hair has more vertices at the head; the rays through the face box hit the head.
    assert report["head"]["candidates"][0]["object"] == "Hair"
    assert report["object"] == "Head" and report["face_count"] == 400
    labels = json.loads((folder / "face-region-labels.json").read_text("utf-8"))["regions"]
    for index, label in enumerate(labels):
        x = (index % 20 + 0.5) / 20 - 0.5
        z = (index // 20 + 0.5) / 20 - 0.5
        inside = {name for name, (left, right, bottom, top) in PARTS.items()
                  if left < x < right and bottom < z < top}
        iris = {name for name in inside if name.startswith("iris")}
        assert label == ((iris or inside or {"face_skin"}).pop()), (index, x, z)
    # Measured where the pictures show the head, raised by the pose, not where it is stored.
    assert report["result"]["regions"]["lips"]["center"][2] == pytest.approx(2.1 - .3 * .24, abs=.01)


def test_no_face_found_is_a_review_and_no_model_is_unavailable(
        character: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    for name in ("FACE_LANDMARKER_PYTHON", "FACE_LANDMARKER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    code, report, folder = regions(character, tmp_path, blender)
    assert code == 1 and report["status"] == "unavailable" and report["review_required"]
    assert report["stages"]["landmarks"] == "unavailable" and report["result"] is None
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path, ()))
    code, report, folder = regions(character, tmp_path, blender, *model_files(tmp_path))
    assert code == 1 and report["status"] == "needs_review"
    assert report["review_reasons"] == ["face_not_found"]
    assert set(json.loads((folder / "face-region-labels.json").read_text("utf-8"))["regions"]) == {
        "unknown"}


@pytest.mark.landmarks
def test_the_real_model_finds_the_face_of_a_real_character(blender: str, tmp_path: Path) -> None:
    """FACE_SAMPLE: a character with a bare face. No sample is in the repository."""
    names = ("FACE_LANDMARKER_PYTHON", "FACE_LANDMARKER_MODEL", "FACE_SAMPLE")
    if not all(os.environ.get(name) and Path(os.environ[name]).is_file() for name in names):
        pytest.skip("Not set up here; set " + ", ".join(names) + ".")
    code = main(["face", "regions", os.environ["FACE_SAMPLE"], "--blender", blender,
                 "--output-root", str(tmp_path)])
    report = json.loads(next(tmp_path.glob("*/face/face-regions.json")).read_text("utf-8"))
    assert code in (0, 1) and report["stages"]["fusion"] == "completed"
    assert "front" in report["result"]["detected_views"] and not report["result"]["misplaced"]
    assert report["result"]["missing"] == []
