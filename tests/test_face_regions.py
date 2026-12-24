"""Face regions on a mesh: placing the head, fusing views, and the reasons for a review."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from modularcharacter.adapters.vision import face_landmarks
from modularcharacter.core.face_repair.regions import (
    REGIONS, RegionParameters, fill_unseen, fuse_regions, head_frame_from_top, misplaced, summarize_regions,
)


def view(name: str, visible: dict, masks: dict, detected: bool = True) -> dict:
    return {"name": name, "detected": detected, "visible": list(visible.items()),
            "masks": [{"region": region, "faces": list(faces.items())}
                      for region, faces in masks.items()]}


def test_the_head_is_sought_above_arms_held_out_to_one_side() -> None:
    body = [(0.0, 0.0, z / 100) for z in range(0, 181)]
    arm = [(x / 100, 0.0, 1.45) for x in range(0, 90) for _ in range(5)]
    frame = head_frame_from_top(body + arm)
    assert frame["center"][:2] == [0.0, 0.0]
    assert frame["center"][2] == pytest.approx(1.8 - 0.165 * 1.8)
    assert head_frame_from_top([]) is None and head_frame_from_top([(0, 0, 1)] * 3) is None


def test_a_view_that_does_not_show_a_face_or_found_none_says_nothing() -> None:
    found = fuse_regions(3, [
        view("front", {0: 10, 1: 10}, {"lips": {0: 9}, "face_skin": {0: 1, 1: 10}}),
        view("left", {1: 40, 2: 40}, {"lips": {2: 40}}, detected=False),
        view("front_left", {1: 10}, {"face_skin": {1: 8}})])
    assert found["labels"] == ["lips", "face_skin", "unknown"]
    assert found["shares"] == [0.9, 0.9, 0.0] and found["conflicts"] == []


def test_a_face_mostly_outside_every_region_or_hardly_seen_stays_unknown() -> None:
    found = fuse_regions(2, [view("front", {0: 10, 1: 3}, {"lips": {0: 4, 1: 3}})])
    assert found["labels"] == ["unknown", "unknown"]
    with pytest.raises(ValueError, match="Unknown face region"):
        fuse_regions(1, [view("front", {0: 5}, {"beard": {0: 5}})])
    with pytest.raises(ValueError, match="min_share"):
        fuse_regions(1, [], RegionParameters(min_share=0.0))


def test_views_that_name_a_face_differently_are_counted() -> None:
    found = fuse_regions(1, [view("front", {0: 10}, {"eye_left": {0: 10}}),
                             view("front_left", {0: 30}, {"eyebrow_left": {0: 30}})])
    assert found["labels"] == ["eyebrow_left"] and found["conflicts"] == [0]


def test_only_faces_nobody_saw_are_filled_and_only_a_few_deep() -> None:
    # Eight quads in a row; the seventh was seen and is no part of the face.
    row = [(i, i + 1, i + 11, i + 10) for i in range(8)]
    fused = {"labels": ["lips"] + ["unknown"] * 7, "shares": [1.0] + [0.0] * 7,
             "conflicts": [], "unseen": [False] + [True] * 5 + [False, True]}
    found = fill_unseen(fused, row, rounds=3)
    assert found["labels"] == ["lips"] + ["unknown"] * 7     # half of the neighbours is not most
    fused["labels"][2] = "lips"
    found = fill_unseen(fused, row, rounds=3)
    assert found["labels"][:4] == ["lips"] * 3 + ["unknown"] and found["filled"] == [1]
    ring = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
    fused = {"labels": ["lips"] * 4 + ["unknown"], "shares": [1.0] * 4 + [0.0],
             "conflicts": [], "unseen": [False] * 5}
    assert fill_unseen(fused, ring)["labels"][4] == "unknown"      # it was seen
    fused["unseen"][4] = True
    assert fill_unseen(fused, ring)["labels"][4] == "lips"


CENTERS = {"face_skin": (0, 0, 1.0), "eyebrow_left": (.1, 0, 1.3), "eyebrow_right": (-.1, 0, 1.3),
           "eye_left": (.1, 0, 1.2), "eye_right": (-.1, 0, 1.2), "iris_left": (.1, 0, 1.2),
           "iris_right": (-.1, 0, 1.2), "lips": (0, 0, .9)}


def face(centers: dict, views=("front", "front_left")) -> dict:
    """A mesh with three faces per region, each seen whole in every view."""
    masks = {region: {number * 3 + index: 10 for index in range(3)}
             for number, region in enumerate(REGIONS)}
    shown = [view(name, {index: 10 for index in range(24)}, masks) for name in views]
    where = [centers[region] for region in REGIONS for _ in range(3)]
    return summarize_regions(fuse_regions(24, shown), [1.0] * 24, where, shown)


def test_a_whole_face_in_its_place_has_nothing_to_review() -> None:
    found = face(CENTERS)
    assert found["review_reasons"] == [] and found["labelled_face_count"] == 24
    assert found["regions"]["lips"] == {"face_count": 3, "area": 3.0, "center": [0, 0, .9],
                                        "agreement": 1.0, "views": ["front", "front_left"]}


def test_what_lies_where_no_face_has_it_is_reviewed() -> None:
    swapped = {**CENTERS, "eye_left": CENTERS["eye_right"], "eye_right": CENTERS["eye_left"]}
    assert face(swapped)["review_reasons"] == ["regions_out_of_place"]
    assert misplaced(swapped) == ["eye_left is not on the left of eye_right"]
    assert misplaced({**CENTERS, "lips": (0, 0, 1.25)}) == [
        "eye_left is not above lips", "eye_right is not above lips"]


def test_few_views_and_missing_parts_are_reviewed() -> None:
    assert face(CENTERS, ("left",))["review_reasons"] == ["face_not_found_in_front",
                                                          "face_found_in_one_view"]
    nothing = summarize_regions(fuse_regions(2, []), [1.0, 1.0], [(0, 0, 0)] * 2, [])
    assert nothing["review_reasons"] == ["face_not_found"] and len(nothing["missing"]) == 8


def test_the_landmarker_has_to_be_there_and_to_answer(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    monkeypatch.delenv("FACE_LANDMARKER_MODEL", raising=False)
    with pytest.raises(face_landmarks.LandmarkerUnavailable, match="FACE_LANDMARKER_MODEL"):
        face_landmarks.find(None, "FACE_LANDMARKER_MODEL", "a model file", "--landmarker-model")
    with pytest.raises(face_landmarks.LandmarkerUnavailable, match="Not found"):
        face_landmarks.find(tmp_path / "no.task", "X", "a model file", "--landmarker-model")

    def run(body: str) -> dict:
        script = tmp_path / "script.py"
        script.write_text("import json, sys\nresult = sys.argv[4]\n" + body, encoding="utf-8")
        return face_landmarks.run_landmarker(Path(sys.executable), script, {"views": ["front"]},
                                             tmp_path / "job.json", tmp_path / "result.json",
                                             log_path=tmp_path / "logs" / "landmarks.log")
    answer = {"views": [{"view": "front"}]}
    assert run(f"open(result, 'w').write({json.dumps(json.dumps(answer))})") == answer
    with pytest.raises(face_landmarks.LandmarkError, match="exit 1.*boom.*logs/landmarks.log"):
        run("raise SystemExit('boom')")
    assert "boom" in (tmp_path / "logs" / "landmarks.log").read_text(encoding="utf-8")
    with pytest.raises(face_landmarks.LandmarkError, match="every view"):
        run("""open(result, 'w').write('{"views": []}')""")
    with pytest.raises(face_landmarks.LandmarkError, match="no readable result"):
        run("pass")
    assert not (tmp_path / "job.json").exists()
