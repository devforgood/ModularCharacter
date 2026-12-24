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


def test_what_the_model_printed_is_kept_whether_it_failed_or_not(tmp_path: Path) -> None:
    def kept(body: str) -> str:
        script = stand_in(tmp_path, "print('마스크', job)\n" + body)
        try:
            sam2.run_sam2(Path(sys.executable), script, {}, tmp_path / "job.json",
                          tmp_path / "result.json", log_path=tmp_path / "logs" / "sam2.log",
                          redact=[(tmp_path, "<workspace>")])
        finally:
            text = (tmp_path / "logs" / "sam2.log").read_text(encoding="utf-8")
        return text

    text = kept(f"json.dump({RESULT!r}, open(result, 'w'))\n")
    assert text.startswith("# stand_in.py, exit code 0\n") and "마스크 <workspace>" in text
    with pytest.raises(Sam2Error, match="The whole output is in logs/sam2.log"):
        kept("sys.exit('no CUDA here')\n")
    assert "no CUDA here" in (tmp_path / "logs" / "sam2.log").read_text(encoding="utf-8")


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


def test_rules_written_for_a_phrase_drop_the_boxes_that_cannot_be_it(script) -> None:
    phrases = {"face": "body", "belt": "clothing", "boots": "clothing"}
    figure = [100, 0, 300, 400]       # 200 wide, 400 tall
    rules = {"face": {"max_box": [0.5, 0.25], "zone": [0.0, 0.3], "single": True},
             "belt": {"zone": [0.4, 0.6]}}
    found = [
        {"phrase": "face", "score": 0.70, "box": [150, 300, 200, 350]},   # a hand, low down
        {"phrase": "face", "score": 0.65, "box": [110, 0, 290, 90]},      # too wide for a face
        {"phrase": "face", "score": 0.60, "box": [170, 10, 230, 70]},
        {"phrase": "face", "score": 0.50, "box": [120, 20, 160, 60]},     # a second face
        {"phrase": "belt", "score": 0.55, "box": [120, 180, 280, 210]},
        {"phrase": "belt", "score": 0.45, "box": [100, 300, 140, 330]},   # a glove's cuff
        {"phrase": "boots", "score": 0.40, "box": [120, 300, 180, 400]},  # no rule for boots
    ]
    judged = script.judge_detections(found, phrases, figure, 0.8, rules)
    assert [(entry["phrase"], entry["score"], entry["dropped"]) for entry in judged] == [
        ("face", 0.70, "outside_its_zone"),
        ("face", 0.65, "too_large_for_its_part"),
        ("face", 0.60, None),
        ("belt", 0.55, None),
        ("face", 0.50, "not_the_best_of_one"),
        ("belt", 0.45, "outside_its_zone"),
        ("boots", 0.40, None),
    ]
    # Without rules every one of these boxes is asked of SAM 2, as before.
    assert all(entry["dropped"] is None
               for entry in script.judge_detections(found, phrases, figure, 0.8))


def test_boxes_of_several_queries_are_one_list_without_repeats(script) -> None:
    found = script.merged([
        {"phrase": "belt", "score": 0.40, "box": [0, 0, 10, 10]},
        {"phrase": "belt", "score": 0.60, "box": [0, 0, 10, 11]},      # the same belt, asked alone
        {"phrase": "gloves", "score": 0.50, "box": [0, 0, 10, 10]},    # another word, same place
        {"phrase": "belt", "score": 0.30, "box": [50, 50, 60, 60]},
    ])
    assert [(item["phrase"], item["score"]) for item in found] == [
        ("belt", 0.60), ("gloves", 0.50), ("belt", 0.30)]


def test_rules_are_checked_and_name_only_words_that_were_asked_for() -> None:
    phrases = {"face": "body", "belt": "clothing"}
    rules = sam2.parse_rules({"schema_version": "1.0", "name": " gear ", "phrases": {
        "face": {"max_box": [0.5, 0.25], "zone": [0, 0.3], "single": True}}}, phrases)
    assert rules == {"schema_version": "1.0", "name": "gear", "query_each_phrase": False,
                     "skin_adjacent": False,
                     "phrases": {"face": {"max_box": [0.5, 0.25], "zone": [0, 0.3],
                                          "single": True}}}
    base = {"schema_version": "1.0", "name": "gear"}
    assert sam2.parse_rules({**base, "query_each_phrase": True, "skin_adjacent": True},
                            phrases)["phrases"] == {}
    for wrong in (
            [], {"name": "gear"}, {**base, "schema_version": "2.0"}, {"schema_version": "1.0"},
            {**base, "threshold": 0.5}, {**base, "skin_adjacent": "yes"},
            {**base, "phrases": []}, {**base, "phrases": {"boots": {"single": True}}},
            {**base, "phrases": {"face": {}}}, {**base, "phrases": {"face": {"mirror": True}}},
            {**base, "phrases": {"face": {"max_box": [0.5]}}},
            {**base, "phrases": {"face": {"max_box": [0.5, 1.5]}}},
            {**base, "phrases": {"face": {"zone": [0.5, 0.2]}}},
            {**base, "phrases": {"face": {"zone": [0.0, True]}}},
            {**base, "phrases": {"face": {"single": 1}}}):
        with pytest.raises(sam2.Sam2Error):
            sam2.parse_rules(wrong, phrases)


def test_skin_coloured_cloth_that_touches_no_skin_can_be_left_out(script) -> None:
    numpy = pytest.importorskip("numpy")
    size = 40
    picture = picture_of(size, 40)            # the whole picture in the skin's colour
    picture[:, 18:22] = (10, 10, 200)         # but for a strip that parts left from right
    ids = numpy.zeros((size, size), dtype=numpy.int32)
    face = numpy.zeros((size, size), dtype=bool)
    face[0:30, 0:18] = True
    drawn = {"front": [{"label": "body", "phrase": "face", "mask": face}], "back": []}
    pictures, maps = {"front": picture, "back": picture}, {"front": ids, "back": ids}
    settings = {"phrases": ["face"], "threshold": 6.25}
    plain, summary = script.skin_colour(settings, drawn, pictures, maps)
    assert plain["front"][:, 22:].all() and summary["adjacent"] is False
    joined, summary = script.skin_colour({**settings, "adjacent": True}, drawn, pictures, maps)
    # Left of the strip the colour is joined to the face, also below the face mask.
    assert joined["front"][:, 0:18].all() and not joined["front"][:, 18:].any()
    # A view in which no skin word was found keeps none of it.
    assert not joined["back"].any()
    assert summary["pixels_not_adjacent"] == 40 * 18 + 2 * 40 * 18 and summary["masks"] == 1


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
    # Rules are for the boxes of words, and name only words that were asked for.
    rules = tmp_path / "rules.json"
    rules.write_text(json.dumps({"schema_version": "1.0", "name": "gear", "phrases": {
        "face": {"single": True}}}), encoding="utf-8")
    assert main([*base, "--grounding-model", str(tmp_path),
                 "--grounding-rules", str(rules)]) == 2
    assert "not one of the words asked for" in capsys.readouterr().err
    assert main([*base, "--grounding-model", str(tmp_path),
                 "--grounding-rules", str(tmp_path / "none.json")]) == 2
    assert "Cannot read" in capsys.readouterr().err
    assert main([str(asset), "--grounding-rules", str(rules)]) == 2
    assert "--sam2-text" in capsys.readouterr().err


def test_the_report_says_which_rules_judged_the_boxes() -> None:
    from jsonschema import Draft202012Validator

    from modularcharacter.segment_cli import with_rules_file
    schema = json.loads((ROOT / "schemas" / "segmentation-report.schema.json").read_text(
        encoding="utf-8"))["properties"]["vision"]["properties"]["model"]["properties"]["grounding"]
    rules = sam2.parse_rules({"schema_version": "1.0", "name": "gear", "phrases": {
        "face": {"max_box": [0.5, 0.25], "zone": [0, 0.3], "single": True}}}, {"face": "body"})
    ran = {"adapter": "grounding_dino", "model": "tiny", "files": [], "transformers": "4.0",
           "text": "face.", "texts": ["face."], "threshold": 0.35, "max_figure_fraction": 0.8,
           "rules": rules, "detections": [
               {"view": "front", "phrase": "face", "label": "body", "score": 0.5,
                "box": [0, 0, 5, 5], "dropped": "outside_its_zone"}]}
    record = {"file_name": "rules.json", "sha256": "a" * 64}
    reported = with_rules_file(ran, record)
    assert reported["rules"]["sha256"] == "a" * 64 and reported["rules"]["name"] == "gear"
    assert [error.message for error in Draft202012Validator(schema).iter_errors(reported)] == []
    # Without rules the report is what the detector wrote.
    plain = {**ran, "rules": None}
    assert with_rules_file(plain, None) is plain and with_rules_file(None, None) is None
    assert [error.message for error in Draft202012Validator(schema).iter_errors(plain)] == []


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
    # cloth that a clothing mask also covers, so that cloth is not taken as skin. The
    # clothing mask reaches over two columns of skin, which are skin all the same.
    picture = picture_of(size, 20)
    ids = numpy.zeros((size, size), dtype=numpy.int32)
    face = numpy.zeros((size, size), dtype=bool)
    face[:, 0:22] = True
    cloth = numpy.zeros((size, size), dtype=bool)
    cloth[:, 18:40] = True
    drawn = {"front": [{"label": "body", "phrase": "face", "mask": face},
                       {"label": "clothing", "phrase": "dress", "mask": cloth}],
             "back": []}
    pictures = {"front": picture, "back": picture}
    maps = {"front": ids, "back": ids}
    masks, summary = script.skin_colour({"phrases": ["face"], "threshold": 6.25}, drawn,
                                        pictures, maps)
    assert summary["status"] == "completed" and summary["sample_pixel_count"] == 720
    assert summary["sample_share"] == 1.0
    assert masks["front"][:, :20].all() and not masks["front"][:, 20:].any()
    # The back view has no masks of its own: its skin is found by colour, its cloth not.
    assert masks["back"][:, :20].all() and not masks["back"][:, 20:].any()
    # Off the mesh nothing is skin.
    maps["back"] = numpy.full((size, size), -1, dtype=numpy.int32)
    masks, _ = script.skin_colour({"phrases": ["face"], "threshold": 6.25}, drawn,
                                  pictures, maps)
    assert not masks["back"].any()


def test_too_little_skin_to_learn_from_gives_no_masks(script) -> None:
    numpy = pytest.importorskip("numpy")
    picture = picture_of(10, 10)
    face = numpy.ones((10, 10), dtype=bool)
    masks, summary = script.skin_colour(
        {"phrases": ["face"], "threshold": 6.25},
        {"front": [{"label": "body", "phrase": "face", "mask": face}]},
        {"front": picture}, {"front": numpy.zeros((10, 10), dtype=numpy.int32)})
    assert masks == {} and summary["status"] == "too_few_samples"
    assert summary["sample_pixel_count"] == 100


def test_the_commonest_colour_is_learnt_whatever_else_the_masks_show(script) -> None:
    numpy = pytest.importorskip("numpy")
    rng = numpy.random.default_rng(3)
    skin, hair = (60.0, 14.0, 15.0), (30.0, 30.0, 20.0)
    face = numpy.concatenate([rng.normal(skin, 1.0, size=(600, 3)),
                              rng.normal(hair, 1.0, size=(400, 3))])
    hand = rng.normal(skin, 1.0, size=(300, 3))
    # A "hand" that is a brown sleeve, with more pixels than all the skin there is.
    sleeve = rng.normal((35.0, 5.0, 25.0), 1.0, size=(5000, 3))
    mean, covariance, share = script.fit_colour([face, hand, sleeve, hand[:0]],
                                                [face, hand, sleeve])
    assert numpy.allclose(mean, skin, atol=0.5)
    assert (numpy.sqrt(numpy.diag(covariance)) < 2.0).all()
    assert share == pytest.approx((0.6 + 1.0) / 3, abs=0.02)
    # Neither the hair nor the sleeve is that colour; skin in a little shade is.
    far = script.distance(numpy.array([hair, (35.0, 5.0, 25.0), (58.0, 14.0, 15.0)]),
                          mean, covariance)
    assert far[0] > 6.25 and far[1] > 6.25 and far[2] < 6.25


def test_the_colour_of_a_bearded_face_is_sought_on_nose_and_cheeks(script) -> None:
    numpy = pytest.importorskip("numpy")
    size = 60
    hair = (40, 25, 15)
    picture = numpy.full((size, size, 3), hair, dtype=numpy.uint8)
    picture[20:40, 15:45] = SKIN                # a sixth of the picture, amid the hair
    ids = numpy.zeros((size, size), dtype=numpy.int32)
    everything = numpy.ones((size, size), dtype=bool)
    settings = {"phrases": ["face"], "threshold": 6.25}
    found = {view: script.skin_colour(
        settings, {view: [{"label": "body", "phrase": "face", "mask": everything}]},
        {view: picture}, {view: ids}) for view in ("front", "left", "back")}
    assert found["front"][0]["front"].sum() == 20 * 30 and found["front"][0]["front"][30, 30]
    # From the side the nose is not in the middle: the commonest colour is all there is.
    assert not found["left"][0]["left"][30, 30] and found["left"][0]["left"][5, 5]
    # From behind no face is seen; a helmet taken for one teaches nothing.
    assert found["back"][0] == {} and found["back"][1]["status"] == "too_few_samples"


def test_an_uncertain_skin_colour_does_not_overrule_the_clothes(script) -> None:
    numpy = pytest.importorskip("numpy")
    size = 40
    ids = numpy.zeros((size, size), dtype=numpy.int32)
    left = numpy.zeros((size, size), dtype=bool)
    left[:, :20] = True
    plain = numpy.zeros((size, size, 3), dtype=numpy.uint8)
    plain[:] = SKIN
    mixed = plain.copy()
    mixed[10:40, :20] = CLOTH                   # of the hand mask a quarter is skin
    mixed[10:25, :20] = (30, 120, 40)           # and three eighths each two other colours
    mixed[0:12, :20] = SKIN
    dress = {"label": "clothing", "phrase": "dress", "mask": ~left}
    for picture, certain in ((plain, True), (mixed, False)):
        masks, summary = script.skin_colour(
            {"phrases": ["hand"], "threshold": 6.25},
            {"front": [{"label": "body", "phrase": "hand", "mask": left}, dress]},
            {"front": picture}, {"front": ids})
        assert summary["certain"] is certain
        assert masks["front"][:, 20:].all() == certain
        assert masks["front"][:, 20:].any() == certain


def test_a_sample_of_many_colours_does_not_let_everything_pass_for_skin(script) -> None:
    numpy = pytest.importorskip("numpy")
    rng = numpy.random.default_rng(4)
    wide = rng.normal((55.0, 12.0, 14.0), 12.0, size=(4000, 3))
    _, covariance, _ = script.fit_colour([wide], [wide])
    assert (numpy.sqrt(numpy.diag(covariance)) <= numpy.array([8.0, 3.0, 3.0]) + 1e-6).all()


def test_only_patches_with_enough_sure_hair_are_kept(script) -> None:
    numpy = pytest.importorskip("numpy")
    chance = numpy.zeros((20, 40))
    chance[2:12, 2:12] = 0.4        # half of this patch is sure
    chance[2:12, 2:7] = 0.8
    chance[2:12, 20:30] = 0.4       # a fifth of this one, like a crest on a helmet
    chance[2:12, 20:22] = 0.8
    chance[15:18, 2:12] = 0.29      # and this is not even likely
    kept = script.sure_patches(chance)
    assert kept[2:12, 2:12].all() and kept.sum() == 100


def test_the_head_is_looked_for_at_the_top_of_the_figure(script) -> None:
    numpy = pytest.importorskip("numpy")
    shown = numpy.zeros((400, 400), dtype=bool)
    shown[20:60, 180:220] = True        # a head, off the middle of the outstretched arms
    shown[60:320, 60:300] = True
    left, top, side = script.head_square(shown)
    assert side == int(0.26 * 300) and left == 199 - side // 2 and top == 20 - side // 20
    picture = numpy.full((400, 400, 3), 12, dtype=numpy.uint8)
    lit = script.brightened(picture, shown)
    assert (lit[~shown] == 128).all() and abs(int(lit[30, 200, 0]) - 110) <= 1


def test_body_pixels_are_taken_out_of_the_masks_of_clothes_only(script, tmp_path: Path) -> None:
    numpy = pytest.importorskip("numpy")
    image = pytest.importorskip("PIL.Image")
    hair, cap = numpy.zeros((10, 10), dtype=bool), numpy.zeros((10, 10), dtype=bool)
    hair[:, :5], cap[:, 3:] = True, True
    drawn = [{"label": "clothing", "mask": cap, "file": "front_clothing_00.png"},
             {"label": "body", "mask": hair.copy(), "file": "front_body_01.png"}]
    masks = [{"file": entry["file"], "pixel_count": int(entry["mask"].sum())} for entry in drawn]
    assert script.take_from_others(hair, drawn, masks, tmp_path) == 20
    assert [made["pixel_count"] for made in masks] == [50, 50]
    written = numpy.array(image.open(tmp_path / "front_clothing_00.png")) > 127
    assert written[:, 5:].all() and not written[:, :5].any()
    assert not (tmp_path / "front_body_01.png").exists()


def test_hair_needs_words_and_a_model_folder(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    from modularcharacter.segment_cli import main as segment
    source = tmp_path / "character.blend"
    source.write_bytes(b"not read: the arguments are refused first")
    base = [str(source), "--output-root", str(tmp_path / "out"), "--hair"]
    assert segment([*base, "--render-views"]) == 2
    assert "give --sam2-text" in capsys.readouterr().err
    for name in ("python.exe", "sam2.1_hiera_small.pt"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "dino").mkdir()
    (tmp_path / "dino" / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("SAM2_PYTHON", str(tmp_path / "python.exe"))
    monkeypatch.setenv("SAM2_CHECKPOINT", str(tmp_path / "sam2.1_hiera_small.pt"))
    monkeypatch.setenv("GROUNDING_DINO_MODEL", str(tmp_path / "dino"))
    monkeypatch.delenv("CLIPSEG_MODEL", raising=False)
    words = tmp_path / "words.json"
    words.write_text(json.dumps({"clothing": ["dress"], "body": ["hair"]}), encoding="utf-8")
    assert segment([*base, "--sam2-text", str(words)]) == 2
    assert "--hair-model" in capsys.readouterr().err
    assert segment([*base, "--sam2-text", str(words), "--hair-model", str(tmp_path)]) == 2
    assert "No model (config.json)" in capsys.readouterr().err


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
