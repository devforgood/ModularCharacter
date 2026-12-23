"""Reference labels from a character's own objects (tools/segmentation_truth.py)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from modularcharacter.core.inspection.files import sha256_file

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "segmentation_truth.py"

pytestmark = pytest.mark.blender


def rules(source: Path, **changes) -> dict:
    data = {
        "schema_version": "1.0", "character": "fixture",
        "source": {"file_name": source.name, "sha256": sha256_file(source)},
        "joined_object": "Joined",
        "rules": [
            {"object": "Body", "label": "body"},
            {"object": "Suit", "material": "Jacket", "label": "clothing"},
            {"object": "Suit", "material": "Trim", "label": "accessory"},
        ],
        "exclude": [{"object": "Prop", "reason": "not part of the character"}],
        "provenance": {"method": "author_objects", "labelled_by": "test"},
    }
    data.update(changes)
    return data


def make(tmp_path: Path, blender: str, source: Path, data: dict,
         name: str = "case") -> subprocess.CompletedProcess[str]:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(TOOL), str(path), "--input", str(source), "--blender", blender,
         "--output-root", str(tmp_path / "out")],
        capture_output=True, text=True, timeout=600, check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")})


def test_objects_are_joined_and_every_face_keeps_its_objects_label(
        assets: Path, blender: str, tmp_path: Path) -> None:
    source = assets / "fixture.fbx"
    before = sha256_file(source)
    result = make(tmp_path, blender, source, rules(source))
    assert result.returncode == 0, result.stdout + result.stderr
    folder = tmp_path / "out" / "case"
    truth = json.loads((folder / "truth.json").read_text(encoding="utf-8"))
    joined = json.loads((folder / "join.json").read_text(encoding="utf-8"))
    assert joined["status"] == "completed" and sorted(joined["objects_joined"]) == ["Body",
                                                                                   "Suit"]
    # Body is a cube; the suit is a cube with four jacket faces and two trim faces.
    assert truth["object"] == "Joined" and truth["face_count"] == 12
    assert sorted(truth["labels"]) == ["accessory"] * 2 + ["body"] * 6 + ["clothing"] * 4
    assert [entry["face_count"] for entry in truth["provenance"]["by_rule"]] == [6, 4, 2]
    assert truth["provenance"]["excluded"][0]["object"] == "Prop"
    assert sha256_file(source) == before

    # The bookkeeping attribute is gone, so segmentation cannot read the answer.
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import bpy\n"
        "mesh = bpy.data.objects['Joined'].data\n"
        "print('ATTRS', sorted(a.name for a in mesh.attributes))\n", encoding="utf-8")
    shown = subprocess.run([blender, "--background", str(folder / "joined.blend"), "--python",
                            str(probe)], capture_output=True, text=True, timeout=300,
                           check=False)
    assert "ATTRS" in shown.stdout and "_truth_rule" not in shown.stdout

    # The reference given as labels comes back with full marks.
    run = subprocess.run(
        [sys.executable, "-m", "modularcharacter", "segment", str(folder / "joined.blend"),
         "--blender", blender, "--output-root", str(tmp_path / "seg"),
         "--labels", str(folder / "truth.json")],
        capture_output=True, text=True, timeout=600, check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    report = next((tmp_path / "seg").glob("*/segmentation/segmentation-report.json"))
    assert report.is_file(), run.stdout + run.stderr
    scored = subprocess.run(
        [sys.executable, "-m", "modularcharacter", "segment-score", str(report.parent),
         "--truth", str(folder / "truth.json")],
        capture_output=True, text=True, timeout=120, check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    assert scored.returncode == 0, scored.stdout + scored.stderr
    score = json.loads((report.parent / "segmentation-score.json").read_text(encoding="utf-8"))
    assert score["stages"]["refined"]["accuracy"] == 1.0


def test_a_rule_can_name_separate_pieces_of_an_object(
        assets: Path, blender: str, tmp_path: Path) -> None:
    pair = tmp_path / "pair.fbx"
    build = tmp_path / "build.py"
    build.write_text(
        "import bpy\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "bpy.ops.mesh.primitive_cube_add()\n"
        "bpy.ops.mesh.primitive_cone_add(vertices=5, location=(5, 0, 0))\n"
        "for obj in bpy.data.objects: obj.select_set(True)\n"
        "bpy.context.view_layer.objects.active = bpy.data.objects['Cube']\n"
        "bpy.ops.object.join()\n"
        f"bpy.ops.export_scene.fbx(filepath={str(pair)!r})\n", encoding="utf-8")
    subprocess.run([blender, "--background", "--python", str(build)], capture_output=True,
                   timeout=300, check=True)

    def labelled(face: int, name: str) -> subprocess.CompletedProcess[str]:
        return make(tmp_path, blender, pair, rules(pair, exclude=[], rules=[
            {"object": "Cube", "connected_to": [face], "label": "body"},
            {"object": "Cube", "label": "clothing"}]), name)

    # The cube (six faces) comes first; any of its faces stands for all of it, and
    # the cone (five sides and a base) falls to the next rule.
    result = labelled(3, "piece")
    assert result.returncode == 0, result.stdout + result.stderr
    truth = json.loads((tmp_path / "out" / "piece" / "truth.json").read_text(encoding="utf-8"))
    assert truth["labels"] == ["body"] * 6 + ["clothing"] * 6

    result = labelled(12, "outside")
    assert result.returncode == 1 and "does not have: [12]" in result.stderr + result.stdout
    assert not (tmp_path / "out" / "outside" / "truth.json").exists()


def test_a_face_without_a_rule_or_another_source_writes_nothing(
        assets: Path, blender: str, tmp_path: Path) -> None:
    source = assets / "fixture.fbx"
    partial = rules(source)
    partial["rules"] = partial["rules"][:2]       # nothing for the trim
    result = make(tmp_path, blender, source, partial, "partial")
    assert result.returncode == 1
    joined = json.loads((tmp_path / "out" / "partial" / "join.json").read_text(encoding="utf-8"))
    assert joined["unmatched"] == {"Suit / Trim": 2}
    assert not (tmp_path / "out" / "partial" / "truth.json").exists()

    other = rules(source)
    other["source"]["sha256"] = "0" * 64
    result = make(tmp_path, blender, source, other, "other")
    assert result.returncode == 2 and "SHA-256" in result.stderr
