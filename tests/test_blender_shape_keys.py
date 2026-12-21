"""Shape keys through extraction, pose conversion, assembly and export.

Names alone are recorded by the pipeline. These tests compare the shapes: which
positions each key moves and by how much, in world space, at every stage.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pytest

from modularcharacter.cli import main
from conftest import REPO_ROOT, run_blender

pytestmark = pytest.mark.blender

MEASURE = REPO_ROOT / "tests" / "blender" / "measure_shape_keys.py"
TOLERANCE = 1e-4  # metres; files store 32-bit floats
RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n"
         "    - {match: sleeve, category: clothing, applies_to: object}\n")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def workspace_of(root: Path, source: Path) -> Path:
    return root / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])


def part_records(workspace: Path) -> dict:
    """Part records by source object name, with ".<material>" for a material region."""
    records = {}
    for path in (workspace / "parts").glob("*.json"):
        record = read(path)
        made = record["extraction"]
        name = made["object_name"] + ("." + made["material_name"] if made["material_name"] else "")
        records[name] = record
    return records


def measure(blender: str, out: Path, *files: Path) -> list[dict]:
    """Shape keys of each file as {key name: {"value", "moved"}}, meshes merged."""
    result = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                         "--python", str(MEASURE), "--", str(out), *(str(f) for f in files))
    assert result.returncode == 0, result.stdout + result.stderr
    measured = read(out)
    merged = []
    for file in files:
        keys: dict = {}
        for mesh in measured[str(file)].values():
            for name, key in mesh.items():
                entry = keys.setdefault(name, {"value": key["value"], "moved": []})
                assert entry["value"] == pytest.approx(key["value"], abs=1e-6)
                entry["moved"] += [pair for pair in key["moved"] if not _has(entry["moved"], pair)]
        merged.append(keys)
    return merged


def _close(a: list, b: list) -> bool:
    return all(abs(x - y) <= TOLERANCE for x, y in zip(a[0] + a[1], b[0] + b[1], strict=True))


def _has(pairs: list, pair: list) -> bool:
    return any(_close(pair, other) for other in pairs)


def assert_same_shapes(expected: dict, actual: dict, where: str) -> None:
    assert list(actual) == list(expected), where
    for name, key in expected.items():
        other = actual[name]
        assert other["value"] == pytest.approx(key["value"], abs=1e-6), (where, name)
        assert len(other["moved"]) == len(key["moved"]), (where, name)
        for pair in key["moved"]:
            assert _has(other["moved"], pair), (where, name, pair)


def subset(keys: dict, *names: str) -> dict:
    return {name: keys[name] for name in names}


@pytest.mark.parametrize("extension", ["fbx", "blend"])
def test_shapes_survive_extraction_assembly_and_export(
    blender: str, assets: Path, tmp_path: Path, extension: str
) -> None:
    source = assets / f"humanoid_a_morph.{extension}"
    config = tmp_path / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    workspace = workspace_of(tmp_path, source)
    records = part_records(workspace)
    assert records["Body"]["attributes"]["shape_keys"] == ["Basis", "Wide", "Tall"]
    assert records["Sleeve"]["attributes"]["shape_keys"] == ["Basis", "Bulge", "Long"]

    plan_path = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 0
    assert main(["assemble", str(plan_path), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    assert main(["validate", str(plan_path), "--blender", blender]) == 0
    assert main(["export", str(plan_path), "--blender", blender, "--name", "Hero"]) == 0
    plan = read(plan_path)
    export = plan_path.parent / "export"
    files = {
        "source": source,
        "body part": workspace / "parts" / (records["Body"]["part_id"] + ".blend"),
        "sleeve part": workspace / "parts" / (records["Sleeve"]["part_id"] + ".blend"),
        "assembled": plan_path.parent / plan["output"]["path"],
        "combined fbx": export / "SK_Hero.fbx",
        "body fbx": export / "SK_Hero_Body01.fbx",
        "sleeve fbx": export / "SK_Hero_Clothing01.fbx",
        "review glb": export / "Hero_review.glb",
    }
    shapes = dict(zip(files, measure(blender, tmp_path / "shapes.json", *files.values()),
                      strict=True))
    expected = shapes["source"]
    assert list(expected) == ["Wide", "Tall", "Bulge", "Long"]
    assert [len(key["moved"]) for key in expected.values()] == [4, 4, 8, 4]
    assert expected["Tall"]["value"] == pytest.approx(0.5)  # a key that is not at rest
    body, sleeve = subset(expected, "Wide", "Tall"), subset(expected, "Bulge", "Long")
    assert_same_shapes(body, shapes["body part"], "body part")
    assert_same_shapes(sleeve, shapes["sleeve part"], "sleeve part")
    assert_same_shapes(body, shapes["body fbx"], "body fbx")
    assert_same_shapes(sleeve, shapes["sleeve fbx"], "sleeve fbx")
    for name in ("assembled", "combined fbx", "review glb"):
        assert_same_shapes(expected, shapes[name], name)


def test_shapes_survive_a_split_by_material(blender: str, assets: Path, tmp_path: Path) -> None:
    source = assets / "humanoid_a_morph.fbx"
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  mode: materials\n", encoding="utf-8")
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    workspace = workspace_of(tmp_path, source)
    records = part_records(workspace)
    assert sorted(records) == ["Body.Skin", "Body.Trim", "Sleeve"]
    for name in ("Body.Skin", "Body.Trim"):  # every region keeps every key of its mesh
        assert records[name]["attributes"]["shape_keys"] == ["Basis", "Wide", "Tall"]
    paths = {name: workspace / "parts" / (record["part_id"] + ".blend")
             for name, record in records.items()}
    whole, skin, trim = measure(blender, tmp_path / "shapes.json", source,
                                paths["Body.Skin"], paths["Body.Trim"])
    # The trim is one face. "Wide" does not touch it, so the key is there and moves nothing.
    assert trim["Wide"]["moved"] == [] and len(trim["Tall"]["moved"]) == 2
    for name in ("Wide", "Tall"):
        union = skin[name]["moved"] + [p for p in trim[name]["moved"]
                                       if not _has(skin[name]["moved"], p)]
        assert len(union) == len(whole[name]["moved"]) == 4
        assert all(_has(union, pair) for pair in whole[name]["moved"])
        for part in (skin, trim):  # nothing moves that did not move in the source
            assert all(_has(whole[name]["moved"], pair) for pair in part[name]["moved"])


def test_pose_conversion_turns_shape_key_offsets_with_the_arm(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_t_sleeve.fbx"
    config = tmp_path / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 0
    derived = next(tmp_path.glob("asset-*/derived/*.blend"))
    workspace = next(path.parent for path in tmp_path.glob("asset-*/parts"))
    sleeve = part_records(workspace)["Sleeve"]
    assert sleeve["attributes"]["shape_keys"] == ["Basis", "Bulge", "Long"]
    before, after, extracted = measure(
        blender, tmp_path / "shapes.json", source, derived,
        workspace / "parts" / (sleeve["part_id"] + ".blend"))
    assert_same_shapes(after, extracted, "part from the converted copy")

    # The arm was level and now points 45 degrees down; it turned about the Y axis.
    assert {tuple(pair[1]) for pair in before["Long"]["moved"]} == {(0.03, 0.0, 0.0)}
    turned = 0.03 * math.cos(math.radians(45))
    assert len(after["Long"]["moved"]) == 4
    for _position, offset in after["Long"]["moved"]:
        assert offset == pytest.approx([turned, 0.0, -turned], abs=TOLERANCE)
    # An offset along the axis of the turn stays as it was.
    for _position, offset in after["Bulge"]["moved"]:
        assert offset == pytest.approx([0.0, math.copysign(0.05, offset[1]), 0.0], abs=TOLERANCE)
    assert len(after["Bulge"]["moved"]) == len(before["Bulge"]["moved"]) == 8
    assert not any(_has(before["Bulge"]["moved"], pair) for pair in after["Bulge"]["moved"])
