"""`face regions` in Blender. The landmark model is replaced by masks painted where the
fixture's parts are, except in the last test, which needs the model and a character."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest
from conftest import pending_registry, run_blender
from fake_comfyui import FakeComfyUI
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = [pytest.mark.blender, pytest.mark.usefixtures("quick_pictures")]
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


@pytest.fixture(scope="module")
def faulty(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("faulty") / "character.blend"
    made = run_blender(blender, "--python-exit-code", "1", "--python",
                       str(ROOT / "tests" / "blender" / "make_face_fixture.py"), "--", str(path),
                       "faulty")
    assert path.is_file(), made.stdout + made.stderr
    return path


def painter(blender: str, folder: Path, found_in=("front", "front_left", "front_right")):
    """In place of the model: Blender paints where the parts are in each picture."""
    script = folder / "paint.py"
    script.write_text(f"""
import bpy, json, math, numpy, sys
job = json.load(open(sys.argv[-1])); size = job["size"]; parts = {PARTS!r}
center, scale, depth = job["center"], job["scale"], job["depth"]
views = []
for name, across in job["across"].items():
    masks = []
    boxes = dict(parts, face_skin=(-.5, .5, -.5, .5))
    drawn = {{}}
    columns, rows = numpy.meshgrid((numpy.arange(size) + .5), (numpy.arange(size) + .5))
    for region, (l, r, b, t) in boxes.items():
        x = (columns / size - .5) * scale / across + depth * job["turn"][name]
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
                  "points": [[0.0, 0.0], [100.0, 0.0]],
                  "face_box": [size * .25, size * .2, size * .75, size * .7]}})
json.dump(views, open(job["answer"], "w"))
""", encoding="utf-8")

    calls: dict[str, list[float]] = {}      # by asset: a repaired copy starts anew

    def run(python, script_path, job, job_path, result_path, timeout_seconds=600, **more):
        Path(job["output_dir"]).mkdir(parents=True, exist_ok=True)
        cosine = {"front": 1.0, "front_left": 0.5 ** 0.5, "front_right": 0.5 ** 0.5}
        note, answer = folder / "paint.json", folder / "answer.json"
        # First the head as core/face_repair places it on this figure, whose hair, 0.05
        # behind the face, is what the views turn about; then closer, about the point the
        # rays gave, half the size of the face's box behind it.
        height = 1.79
        scale, center, depth = 0.3 * height, 0.5 + height - 0.165 * height, 0.05
        seen = calls.setdefault(job["view_dir"], [])
        if seen:
            side = 0.5 * scale
            scale, center, depth = 1.7 * side, center + (0.5 - 0.45) * scale, side / 2.0
        seen.append(scale)
        note.write_text(json.dumps({
            **job, "answer": str(answer), "across": {name: cosine[name] for name in found_in},
            "center": center, "scale": scale, "depth": depth,
            "turn": {"front": 0.0, "front_left": 1.0, "front_right": -1.0}}), encoding="utf-8")
        made = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                           str(script), "--", str(note))
        assert made.returncode == 0, made.stdout + made.stderr
        painted = {view["view"]: view for view in json.loads(answer.read_text())}
        return {"adapter": "mediapipe_face_landmarker", "seconds": 0.1, "versions": {},
                "model": {"file_name": "m.task", "sha256": "1" * 64, "size_bytes": 1},
                "thresholds": {}, "views": [painted.get(name, {
                    "view": name, "detected": False, "landmark_count": 0, "masks": [],
                    "face_box": None, "points": None}) for name in job["views"]]}
    return run


def regions(character: Path, tmp_path: Path, blender: str, *extra: str,
            action: str = "regions") -> tuple[int, dict, Path]:
    code = main(["face", action, str(character), "--blender", blender, "--output-root",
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
    assert report["head"]["faces"] == "-Y"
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
    looks = []

    def blind(python, script, job, *rest, **more):
        looks.append(sorted(path.name for path in Path(job["view_dir"]).glob("*_color.png")))
        return painter(blender, tmp_path, ())(python, script, job, *rest, **more)
    monkeypatch.setattr(face_landmarks, "run_landmarker", blind)
    code, report, folder = regions(character, tmp_path, blender, *model_files(tmp_path))
    assert code == 1 and report["status"] == "needs_review"
    assert report["review_reasons"] == ["face_not_found"]
    # As it is, with see-through materials solid, and from the other side.
    assert len(looks) == 3 and report["head"]["faces"] is None
    assert report["views"][0]["name"] == "front"
    assert report["views"][0]["direction"] == [0.0, 1.0, 0.0]
    assert set(json.loads((folder / "face-region-labels.json").read_text("utf-8"))["regions"]) == {
        "unknown"}


def diagnosis(folder: Path) -> dict:
    found = json.loads((folder / "face-diagnosis.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "face-diagnosis.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(found)
    return found


def test_a_grained_skin_is_sound(character: Path, blender: str, tmp_path: Path,
                                 monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    code, _, folder = regions(character, tmp_path, blender, *model_files(tmp_path),
                              action="diagnose")
    found = diagnosis(folder)
    assert found["findings"] == [] and found["not_judged"] == [], found["findings"]
    assert code == 0 and found["status"] == "completed" and not found["review_required"]


def test_a_face_with_every_fault_has_each_of_them_named(
        faulty: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks
    monkeypatch.setattr(face_landmarks, "run_landmarker", painter(blender, tmp_path))
    before = sha256_file(faulty)
    code, report, folder = regions(faulty, tmp_path, blender, *model_files(tmp_path),
                                   action="diagnose")
    found = diagnosis(folder)
    assert code == 1 and found["review_required"] and sha256_file(faulty) == before
    assert {(entry["finding"], entry["where"]) for entry in found["findings"]} == {
        *(("lacks_fine_detail", part) for part in ("skin", "brows", "eyes", "lips")),
        ("see_through", "HeadMaterial"), ("metallic_skin", "HeadMaterial"),
        ("normal_without_image", "HeadMaterial"),
        ("texels_shared", "face_skin"), ("texels_shared", "lips")}


@pytest.fixture(scope="module")
def diagnosed(faulty: Path, blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    from modularcharacter.adapters.vision import face_landmarks
    folder = tmp_path_factory.mktemp("diagnosed")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(face_landmarks, "run_landmarker", painter(blender, folder))
        return regions(faulty, folder, blender, *model_files(folder), action="diagnose")[2]


def repair(folder: Path, blender: str, *extra: str) -> tuple[int, dict]:
    code = main(["face", "repair", str(folder), "--blender", blender,
                 "--registry", str(pending_registry(folder.parent)), *extra])
    report = json.loads((folder / "repair" / "face-repair.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "face-repair.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(report)
    return code, report


def test_a_model_nobody_approved_paints_nothing(diagnosed: Path, blender: str) -> None:
    with FakeComfyUI() as fake:
        code, report = repair(diagnosed, blender, "--comfyui-url", fake.url)
        assert fake.prompts == [] and fake.uploads == {}
    assert code == 1 and report["status"] == "failed" and report["ai_stage"] == "blocked"
    assert report["review_reasons"] == ["model_not_approved"] and report["result"] is None
    code, report = repair(diagnosed, blender, "--comfyui-url", "http://127.0.0.1:9")
    assert code == 1 and report["status"] == report["ai_stage"] == "unavailable"


def test_a_painting_is_kept_only_with_the_detail_of_a_face_and_only_inside_its_mask(
        diagnosed: Path, blender: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from modularcharacter.adapters.vision import face_landmarks

    def still(python, script, job, *rest, **more):
        return {"views": [{"points": [[0.0, 0.0], [100.0, 0.0]]}, {"points": [[1.0, 0.0],
                                                                            [101.0, 0.0]]}]}
    monkeypatch.setattr(face_landmarks, "run_landmarker", still)
    # The first painting is flat, the second a wild pattern, the third and all after it fine.
    with FakeComfyUI(colour=(180, 140, 120), size=(256, 256), grains=(0, 120, 12)) as fake:
        code, report = repair(diagnosed, blender, "--comfyui-url", fake.url, "--attempts", "3",
                              "--allow-unapproved-model", "--seed", "40", "--describe",
                              "an old sailor", "--part", "eyes", "--part", "lips",
                              *model_files(tmp_path))
        sent = [prompt["prompt"] for prompt in fake.prompts]
    assert code == 1 and report["status"] == "needs_review" and report["review_required"]
    assert report["ai_stage"] == "completed" and report["applied_to_asset"] is False
    assert [(job["name"], job["accepted"], [one["passed"] for one in job["attempts"]])
            for job in report["jobs"]] == [("eyes", 42, [False, False, True]), ("lips", 40, [True])]
    assert all(one["max_change_outside_mask"] == 0.0 for job in report["jobs"]
               for one in job["attempts"])
    assert all(job["covered"] == [] for job in report["jobs"])
    assert report["jobs"][1]["attempts"][0]["iris_hue_change"] is None
    assert report["jobs"][0]["attempts"][2]["iris_hue_change"] < 0.1
    assert set(report["review_reasons"]) == {"painted_by_an_image_model", "artifacts_left",
                                             "model_not_approved", "model_file_not_verified"}
    assert {entry["finding"] for entry in report["left"]} == {
        "see_through", "metallic_skin", "normal_without_image"}
    assert report["landmarks"]["moved"] == 0.01 and report["landmarks"]["passed"]
    assert [one["8"]["inputs"]["seed"] for one in sent] == [40, 41, 42, 40]
    assert sent[0]["8"]["inputs"]["denoise"] == 0.65 and sent[3]["8"]["inputs"]["denoise"] == 0.5
    assert sent[0]["4"]["inputs"]["text"].startswith("an old sailor, close-up")
    out = diagnosed / "repair"
    assert report["files"]["repaired.png"] == sha256_file(out / "repaired.png")
    # The lips were painted into the picture that already had the eyes.
    assert (out / "repaired.png").read_bytes() == (out / "lips_40_composite.png").read_bytes()


def test_a_folder_changed_since_its_diagnosis_is_refused(
        diagnosed: Path, blender: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    copy = tmp_path / "face"
    shutil.copytree(diagnosed, copy)
    labels = copy / "face-region-labels.json"
    labels.write_text(labels.read_text("utf-8").replace("lips", "face_skin"), encoding="utf-8")
    assert main(["face", "repair", str(copy), "--blender", blender]) == 2
    assert "run it again" in capsys.readouterr().err
    (copy / "face-diagnosis.json").unlink()
    assert main(["face", "repair", str(copy), "--blender", blender]) == 2
    assert "face diagnose" in capsys.readouterr().err
    assert main(["face", "repair", str(diagnosed), "--blender", blender, "--comfyui-url",
                 "http://example.com:8188"]) == 2
    assert "not this machine" in capsys.readouterr().err


@pytest.fixture(scope="module")
def painted(blender: str, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The smooth character, diagnosed, with all its parts painted by the stand-in."""
    from modularcharacter.adapters.vision import face_landmarks
    folder = tmp_path_factory.mktemp("painted")
    source = folder / "character.blend"
    made = run_blender(blender, "--python-exit-code", "1", "--python",
                       str(ROOT / "tests" / "blender" / "make_face_fixture.py"), "--",
                       str(source), "smooth")
    assert source.is_file(), made.stdout + made.stderr
    with pytest.MonkeyPatch.context() as patch, FakeComfyUI(
            colour=(150, 160, 120), size=(256, 256), grains=(12,)) as fake:
        patch.setattr(face_landmarks, "run_landmarker", painter(blender, folder))
        face = regions(source, folder, blender, *model_files(folder), action="diagnose")[2]
        repair(face, blender, "--comfyui-url", fake.url, "--allow-unapproved-model",
               "--part", "eyes", "--part", "lips")
    return source, face


def applied(source: Path, folder: Path, blender: str, *extra: str) -> tuple[int, dict]:
    code = main(["face", "apply", str(folder), "--source", str(source), "--blender", blender,
                 *extra])
    report = json.loads((folder / "applied" / "face-apply.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "face-apply.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(report)
    return code, report


def test_the_painting_is_put_on_a_copy_that_is_otherwise_the_asset(
        painted: tuple[Path, Path], blender: str) -> None:
    source, folder = painted
    before = sha256_file(source)
    code, report = applied(source, folder, blender, "--reviewer", "test")
    assert code == 0 and report["status"] == "completed", report["review_reasons"]
    assert sha256_file(source) == before and report["source"]["unchanged"]
    assert report["preservation"]["changed_beside_textures"] == []
    assert report["preservation"]["texture_problems"] == []
    assert report["preservation"]["checked"] > 15 and report["shown"]["shown_share"] > 0.9
    texture = report["textures"][0]
    assert texture["size"] == texture["source_size"] == [512, 512]
    assert texture["shared_ratio"] == 0.0            # the spare head at a point shows nothing
    out = folder / "applied"
    assert report["files"]["repaired.blend"] == sha256_file(out / "repaired.blend")
    assert (out / texture["file"]).is_file() and not list(out.glob("*.npz"))
    assert (out / "views" / "front_left_color.png").is_file()


def test_a_larger_texture_holds_more_and_an_unseen_painting_is_not_called_reviewed(
        painted: tuple[Path, Path], blender: str) -> None:
    code, report = applied(*painted, blender, "--texture-scale", "2")
    assert code == 1 and report["review_reasons"] == ["painting_not_reviewed"]
    assert report["textures"][0]["size"] == [1024, 1024]
    assert report["preservation"]["texture_problems"] == []


def test_a_mirrored_face_and_another_asset_are_refused(
        diagnosed: Path, faulty: Path, painted: tuple[Path, Path], blender: str, tmp_path: Path,
        capsys: pytest.CaptureFixture) -> None:
    copy = tmp_path / "face"
    shutil.copytree(diagnosed, copy)
    with FakeComfyUI(colour=(180, 140, 120), size=(256, 256), grains=(12,)) as fake:
        repair(copy, blender, "--comfyui-url", fake.url, "--allow-unapproved-model",
               "--part", "lips")
    code, report = applied(faulty, copy, blender)
    assert code == 1 and report["status"] == "failed" and report["result"] is None
    assert report["review_reasons"] == ["not_applicable"]
    assert "more than one place" in capsys.readouterr().out
    assert not list((copy / "applied").glob("*.blend")) and not list(
        (copy / "applied").glob("*.png"))
    assert main(["face", "apply", str(copy), "--source", str(painted[0]), "--blender",
                 blender]) == 2
    assert "not the asset" in capsys.readouterr().err
    (copy / "repair" / "repaired.png").write_bytes(b"another")
    assert main(["face", "apply", str(copy), "--source", str(faulty), "--blender", blender]) == 2
    assert "not as `face repair` left it" in capsys.readouterr().err


def test_whatever_else_changes_on_the_asset_is_noticed(
        painted: tuple[Path, Path], blender: str, tmp_path: Path) -> None:
    out = tmp_path / "found.json"
    made = run_blender(blender, str(painted[0]), "--python-exit-code", "1", "--python",
                       str(ROOT / "tests" / "blender" / "check_keep.py"), "--", str(out))
    assert out.is_file(), made.stdout + made.stderr
    found = json.loads(out.read_text(encoding="utf-8"))
    assert found.pop("nothing") == [] and found.pop("put back") == []
    expected = {"uv": "attribute UVMap of Head", "shape key": "shape keys Head",
                "colour": "attribute Paint of Head", "weight": "weights Head",
                "transform": "geometry Head", "slot": "materials Head", "pose": "bones Rig",
                "modifier": "modifiers Head"}
    assert {name: expected[name] in entries for name, entries in found.items()} == dict.fromkeys(
        expected, True)


@pytest.mark.comfyui
def test_a_real_comfyui_paints_and_is_never_the_last_word(diagnosed: Path, blender: str) -> None:
    """Real inference: that server, model and workflow run together. The figure is no face,
    so whether the painting passes is open; what holds either way is asserted."""
    url = os.environ.get("COMFYUI_URL")
    if not url:
        pytest.skip("No real ComfyUI here; set COMFYUI_URL.")
    code, report = repair(diagnosed, blender, "--comfyui-url", url, "--part", "lips",
                          "--allow-unapproved-model", "--attempts", "1")
    assert code == 1 and report["review_required"] and report["server"]["comfyui_version"]
    one = report["jobs"][0]["attempts"][0]
    assert one["painted_size"] == [768, 768] and one["max_change_outside_mask"] == 0.0
    assert (diagnosed / "repair" / one["painted_file"]).is_file()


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
