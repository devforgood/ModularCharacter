"""SAM 2 itself, on a machine that has it. Skipped everywhere else, CI included.

Needs Blender, and SAM2_PYTHON and SAM2_CHECKPOINT naming the Python of an
environment with PyTorch and sam2 and a checkpoint file; see docs/SEGMENTATION.md.
The mesh is the generated one with its clothes painted red: a picture a model can
read, and nothing like a real character.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.segmentation.labels import label_iou
from modularcharacter.core.segmentation.pipeline import analyze_mesh
from segmentation_meshes import tube

pytestmark = [pytest.mark.blender, pytest.mark.sam2]
ROOT = Path(__file__).resolve().parents[1]


def test_seed_faces_become_masks_and_masks_become_the_true_labels(
        blender: str, tmp_path: Path) -> None:
    python, checkpoint = os.environ.get("SAM2_PYTHON"), os.environ.get("SAM2_CHECKPOINT")
    if not python or not checkpoint or not Path(python).is_file() \
            or not Path(checkpoint).is_file():
        pytest.skip("SAM 2 is not set up here; set SAM2_PYTHON and SAM2_CHECKPOINT.")
    source = tmp_path / "character.blend"
    made = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python",
         str(ROOT / "tests" / "blender" / "make_segmentation_fixture.py"), "--", str(source),
         "--paint"], capture_output=True, text=True, timeout=300, check=False)
    assert made.returncode == 0, made.stdout + made.stderr
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    code = main(["segment", str(source), "--output-root", str(tmp_path / "out"),
                 "--sam2-seeds", str(tmp_path / "labels-seeds.json"),
                 "--unmasked-label", "unknown"])
    workspace = tmp_path / "out" / ("asset-" + before[:16]) / "segmentation"
    report = json.loads((workspace / "segmentation-report.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "segmentation-report.schema.json").read_text(
        encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    assert code in (0, 1) and report["status"] in ("completed", "needs_review")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    model = report["vision"]["model"]
    assert model["checkpoint"]["sha256"] == hashlib.sha256(
        Path(checkpoint).read_bytes()).hexdigest()
    assert model["versions"]["torch"] and model["device"] in ("cuda", "cpu")
    assert len(report["vision"]["masks"]) >= 16 and model["views_without_prompts"] == []
    assert all(0.0 <= mask["confidence"] <= 1.0 for mask in report["vision"]["masks"])

    mesh = tube()
    graph, _ = analyze_mesh(mesh, 1e-5)
    refined = json.loads((workspace / "labels-refined.json").read_text(encoding="utf-8"))
    scores = label_iou(refined["labels"], mesh["truth"], graph.areas)
    # The issue's target for fixtures. Measured with the small checkpoint: 1.0 for each.
    assert scores["clothing"] >= 0.90 and scores["body"] >= 0.90, scores


def test_words_become_boxes_and_boxes_become_masks(blender: str, tmp_path: Path) -> None:
    """That the three programs run together and say what they did. The generated mesh
    is a tube, which no detector takes for a person: nothing is asserted of the labels."""
    names = ("SAM2_PYTHON", "SAM2_CHECKPOINT", "GROUNDING_DINO_MODEL")
    if not all(os.environ.get(name) and Path(os.environ[name]).exists() for name in names):
        pytest.skip("Not set up here; set " + ", ".join(names) + ".")
    source, words = tmp_path / "character.blend", tmp_path / "words.json"
    made = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python",
         str(ROOT / "tests" / "blender" / "make_segmentation_fixture.py"), "--", str(source),
         "--paint"], capture_output=True, text=True, timeout=300, check=False)
    assert made.returncode == 0, made.stdout + made.stderr
    words.write_text(json.dumps({"clothing": ["red cloth"], "body": ["skin"]}), encoding="utf-8")
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    main(["segment", str(source), "--output-root", str(tmp_path / "out"),
          "--sam2-text", str(words), "--unmasked-label", "unknown", "--views", "4"])
    workspace = tmp_path / "out" / ("asset-" + before[:16]) / "segmentation"
    report = json.loads((workspace / "segmentation-report.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "schemas" / "segmentation-report.schema.json").read_text(
        encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    assert report["status"] in ("completed", "needs_review")
    found = report["vision"]["model"]["grounding"]
    weights = [entry for entry in found["files"] if entry["file_name"] != "config.json"]
    assert weights and found["text"] == "red cloth. skin." and found["transformers"]
    used = [entry for entry in found["detections"] if entry["dropped"] is None]
    assert used and len(used) == len(report["vision"]["masks"])
    assert all(prompt["phrase"] in ("red cloth", "skin") and prompt["box"]
               for prompt in report["vision"]["model"]["prompts"])


def test_seeds_and_points_are_asked_about_in_one_run(blender: str, tmp_path: Path) -> None:
    python, checkpoint = os.environ.get("SAM2_PYTHON"), os.environ.get("SAM2_CHECKPOINT")
    if not python or not checkpoint or not Path(python).is_file() \
            or not Path(checkpoint).is_file():
        pytest.skip("SAM 2 is not set up here; set SAM2_PYTHON and SAM2_CHECKPOINT.")
    source, points = tmp_path / "character.blend", tmp_path / "points.json"
    made = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python",
         str(ROOT / "tests" / "blender" / "make_segmentation_fixture.py"), "--", str(source),
         "--paint"], capture_output=True, text=True, timeout=300, check=False)
    assert made.returncode == 0, made.stdout + made.stderr
    points.write_text(json.dumps({"front": [{"label": "clothing", "box": [40, 40, 200, 200]}]}),
                      encoding="utf-8")
    main(["segment", str(source), "--output-root", str(tmp_path / "out"), "--views", "4",
          "--view-size", "256", "--sam2-seeds", str(tmp_path / "labels-seeds.json"),
          "--sam2-prompts", str(points), "--unmasked-label", "unknown"])
    workspace = next((tmp_path / "out").iterdir()) / "segmentation"
    report = json.loads((workspace / "segmentation-report.json").read_text(encoding="utf-8"))
    model = report["vision"]["model"]
    assert model["prompt_source"]["kind"] == "seeds"
    assert [source["kind"] for source in model["additional_prompt_sources"]] == ["prompts"]
    kinds = [prompt["source"] for prompt in model["prompts"]]
    assert kinds.count("prompts") == 1 and kinds.count("seeds") >= 4
    assert len(kinds) == len(report["vision"]["masks"])
