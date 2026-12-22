"""Tests for what goes into and comes out of the SAM 2 adapter. No model runs:
the script that would run it is replaced by small scripts run with this Python."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from modularcharacter.adapters.vision import sam2
from modularcharacter.adapters.vision.sam2 import Sam2Error
from modularcharacter.segment_cli import main

ROOT = Path(__file__).resolve().parents[1]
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


# --- words -------------------------------------------------------------------------

def test_words_are_given_per_label_and_stand_for_one_label_each() -> None:
    assert sam2.parse_phrases({"clothing": ["boots", "shoulder armor"], "body": ["face"],
                               "accessory": []}) == {
        "boots": "clothing", "shoulder armor": "clothing", "face": "body"}


@pytest.mark.parametrize("wrong", [
    [], {}, {"clothing": []}, {"unknown": ["thing"]}, {"shoes": ["boots"]},
    {"clothing": "boots"}, {"clothing": [3]}, {"clothing": ["Boots"]},
    {"clothing": ["boots. gloves"]}, {"clothing": [""]}, {"clothing": ["a" * 41]},
    {"clothing": ["boots"], "body": ["boots"]}, {"clothing": ["boots", "boots"]},
])
def test_words_that_cannot_be_used_are_refused(wrong: object) -> None:
    with pytest.raises(Sam2Error):
        sam2.parse_phrases(wrong)


def test_the_detector_is_a_folder_named_by_the_option_or_the_environment(
        tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GROUNDING_DINO_MODEL", raising=False)
    with pytest.raises(Sam2Error, match="--grounding-model"):
        sam2.find_model_directory(None)
    with pytest.raises(Sam2Error, match="config.json"):
        sam2.find_model_directory(tmp_path)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    assert sam2.find_model_directory(tmp_path) == tmp_path.resolve()
    monkeypatch.setenv("GROUNDING_DINO_MODEL", str(tmp_path))
    assert sam2.find_model_directory(None) == tmp_path.resolve()


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("sam2_masks", ROOT / "scripts" / "sam2_masks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_boxes_overlap_by_intersection_over_union(script) -> None:
    assert script.overlap([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert script.overlap([0, 0, 10, 10], [10, 0, 20, 10]) == 0.0
    assert script.overlap([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)


def test_only_boxes_that_name_a_part_of_the_mesh_are_asked_of_sam2(script) -> None:
    phrases = {"boots": "clothing", "armor": "clothing", "face": "body"}
    figure = [100, 0, 300, 400]
    judged = script.judge_detections([
        {"phrase": "boots", "score": 0.40, "box": [120, 300, 180, 400]},
        {"phrase": "boots", "score": 0.55, "box": [121, 302, 181, 400]},   # the same boot
        {"phrase": "boots", "score": 0.50, "box": [220, 300, 280, 400]},   # the other one
        {"phrase": "armor", "score": 0.60, "box": [100, 0, 300, 390]},     # the whole figure
        {"phrase": "boots face", "score": 0.45, "box": [150, 10, 200, 60]},
        {"phrase": "face", "score": 0.70, "box": [400, 10, 450, 60]},      # beside the mesh
        {"phrase": "face", "score": 0.65, "box": [170, 10, 230, 70]},
    ], phrases, figure, 0.8)
    assert [(entry["phrase"], entry["score"], entry["dropped"]) for entry in judged] == [
        ("face", 0.70, "off_the_mesh"),
        ("face", 0.65, None),
        ("armor", 0.60, "covers_the_figure"),
        ("boots", 0.55, None),
        ("boots", 0.50, None),
        ("boots face", 0.45, "not_a_phrase_asked_for"),
        ("boots", 0.40, "duplicate"),
    ]
    assert [entry["label"] for entry in judged if entry["dropped"] is None] == [
        "body", "clothing", "clothing"]
    # A view that shows nothing of the mesh has nothing to ask about.
    assert all(entry["dropped"] == "off_the_mesh" for entry in script.judge_detections(
        [{"phrase": "face", "score": 0.7, "box": [0, 0, 5, 5]}], phrases, None, 0.8))


def test_a_detector_that_was_asked_for_and_reports_nothing_is_an_error(tmp_path: Path) -> None:
    script = stand_in(tmp_path, f"json.dump({RESULT!r}, open(result, 'w'))\n")
    with pytest.raises(Sam2Error, match="detector reported nothing"):
        sam2.run_sam2(Path(sys.executable), script, {"grounding": {"phrases": {}}},
                      tmp_path / "job.json", tmp_path / "result.json", timeout_seconds=60)


def test_asking_by_words_needs_the_words_and_a_detector(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.delenv("GROUNDING_DINO_MODEL", raising=False)
    asset, words = tmp_path / "a.blend", tmp_path / "words.json"
    asset.write_bytes(b"")
    checkpoint, python = tmp_path / "sam2.1_hiera_tiny.pt", tmp_path / "python"
    checkpoint.write_bytes(b"x")
    python.write_bytes(b"")
    base = [str(asset), "--sam2-text", str(words), "--sam2-checkpoint", str(checkpoint),
            "--sam2-python", str(python)]
    words.write_text(json.dumps({"clothing": ["Boots"]}), encoding="utf-8")
    assert main(base) == 2 and "lower-case" in capsys.readouterr().err
    words.write_text(json.dumps({"clothing": ["boots"]}), encoding="utf-8")
    assert main(base) == 2 and "--grounding-model" in capsys.readouterr().err
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    assert main([*base, "--grounding-model", str(tmp_path),
                 "--grounding-threshold", "0"]) == 2
    assert "--grounding-threshold" in capsys.readouterr().err


SKIN, CLOTH = (220, 170, 140), (40, 60, 160)


def picture_of(size: int, split: int):
    """Skin left of column `split`, cloth from it on."""
    numpy = pytest.importorskip("numpy")
    picture = numpy.zeros((size, size, 3), dtype=numpy.uint8)
    picture[:, :split] = SKIN
    picture[:, split:] = CLOTH
    return picture


def test_the_skin_colour_is_learnt_from_face_masks_and_found_elsewhere(script) -> None:
    numpy = pytest.importorskip("numpy")
    size = 40
    # Left half skin, right half cloth; the face mask covers part of the skin and a little
    # cloth that a clothing mask also covers, so that cloth is not taken as skin.
    picture = picture_of(size, 20)
    ids = numpy.zeros((size, size), dtype=numpy.int32)
    face = numpy.zeros((size, size), dtype=bool)
    face[:, 0:22] = True
    cloth = numpy.zeros((size, size), dtype=bool)
    cloth[:, 20:40] = True
    drawn = {"front": [{"label": "body", "phrase": "face", "mask": face},
                       {"label": "clothing", "phrase": "dress", "mask": cloth}],
             "back": []}
    pictures = {"front": picture, "back": picture}
    maps = {"front": ids, "back": ids}
    masks, summary = script.skin_colour({"phrases": ["face"], "threshold": 9.21}, drawn,
                                        pictures, maps)
    assert summary["status"] == "completed" and summary["sample_pixel_count"] == 800
    assert masks["front"][:, :20].all() and not masks["front"][:, 20:].any()
    # The back view has no masks of its own: its skin is found by colour, its cloth not.
    assert masks["back"][:, :20].all() and not masks["back"][:, 20:].any()
    # Off the mesh nothing is skin.
    maps["back"] = numpy.full((size, size), -1, dtype=numpy.int32)
    masks, _ = script.skin_colour({"phrases": ["face"], "threshold": 9.21}, drawn,
                                  pictures, maps)
    assert not masks["back"].any()


def test_too_little_skin_to_learn_from_gives_no_masks(script) -> None:
    numpy = pytest.importorskip("numpy")
    picture = picture_of(10, 10)
    face = numpy.ones((10, 10), dtype=bool)
    masks, summary = script.skin_colour(
        {"phrases": ["face"], "threshold": 9.21},
        {"front": [{"label": "body", "phrase": "face", "mask": face}]},
        {"front": picture}, {"front": numpy.zeros((10, 10), dtype=numpy.int32)})
    assert masks == {} and summary["status"] == "too_few_samples"
    assert summary["sample_pixel_count"] == 100


def test_outliers_in_the_sample_do_not_widen_the_colour(script) -> None:
    numpy = pytest.importorskip("numpy")
    rng = numpy.random.default_rng(3)
    skin = rng.normal([110.0, 150.0], 2.0, size=(900, 2))
    eyes = rng.normal([128.0, 128.0], 1.0, size=(100, 2))
    mean, covariance = script.fit_colour(numpy.concatenate([skin, eyes]), 9.21)
    assert numpy.allclose(mean, [110.0, 150.0], atol=0.5)
    assert covariance[0, 0] < 10.0 and covariance[1, 1] < 10.0


def test_the_skin_colour_needs_words_and_a_body_word_to_learn_from(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    from modularcharacter.segment_cli import main as segment
    source = tmp_path / "character.blend"
    source.write_bytes(b"not read: the arguments are refused first")
    assert segment([str(source), "--output-root", str(tmp_path / "out"), "--skin-colour",
                    "--render-views"]) == 2
    assert "give --sam2-text" in capsys.readouterr().err
    for name in ("python.exe", "sam2.1_hiera_small.pt"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "dino").mkdir()
    (tmp_path / "dino" / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("SAM2_PYTHON", str(tmp_path / "python.exe"))
    monkeypatch.setenv("SAM2_CHECKPOINT", str(tmp_path / "sam2.1_hiera_small.pt"))
    monkeypatch.setenv("GROUNDING_DINO_MODEL", str(tmp_path / "dino"))
    words = tmp_path / "words.json"
    words.write_text(json.dumps({"clothing": ["dress"], "body": ["hair"]}), encoding="utf-8")
    assert segment([str(source), "--output-root", str(tmp_path / "out"), "--skin-colour",
                    "--sam2-text", str(words)]) == 2
    assert "None of --skin-phrases is a body word" in capsys.readouterr().err
