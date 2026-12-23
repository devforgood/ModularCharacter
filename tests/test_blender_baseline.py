"""The baseline `extract` records: where an asset's own parts cut into each other."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                     / "intersection-baseline.schema.json").read_text(encoding="utf-8"))
NAME = "intersection-baseline.json"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def extract(blender: str, source: Path, root: Path) -> Path:
    assert main(["extract", str(source), "--output-root", str(root), "--blender", blender]) == 0
    return max((path for path in root.iterdir() if (path / NAME).is_file()),
               key=lambda path: (path / NAME).stat().st_mtime)


def checked(workspace: Path) -> dict:
    record = read(workspace / NAME)
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(record)] == []
    manifest = read(workspace / "manifest.json")
    assert NAME in manifest["files"] and NAME in manifest["stages"]["extraction"]["files"]
    parts = [read(workspace / entry["record"])
             for entry in read(workspace / "character.json")["parts"]]
    assert record["parts"] == {part["part_id"]: part["file"]["sha256"] for part in parts}
    assert record["asset_id"] == manifest["asset_id"]
    return record


def test_parts_of_one_asset_that_cross_are_recorded_when_extracted(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # A band across the shoulder that cuts into the body, as the asset was made.
    workspace = extract(blender, assets / "humanoid_a_band.fbx", tmp_path)
    record = checked(workspace)
    assert record["measured_on"] == "source" and record["pair_count"] == 1
    [pair] = record["pairs"]
    assert [pair["a"], pair["b"]] == sorted(record["parts"]) and pair["face_pairs"] > 0
    assert pair["in_a"]["faces"] > 0 and pair["in_b"]["faces"] > 0
    # Extracting again measures again, and gives the same figures.
    measured_at = record["measured_at"]
    again = checked(extract(blender, assets / "humanoid_a_band.fbx", tmp_path))
    assert again["measured_at"] != measured_at and again["pairs"] == record["pairs"]


def test_parts_that_do_not_cross_have_a_baseline_without_pairs(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    record = checked(extract(blender, assets / "fixture.fbx", tmp_path))
    assert len(record["parts"]) == 3 and record["pair_count"] == 3 and record["pairs"] == []


def test_a_baseline_of_a_converted_copy_says_what_it_was_measured_on(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # The T-pose asset is converted first; its parts are cut from the copy.
    record = checked(extract(blender, assets / "humanoid_t_sleeve.fbx", tmp_path))
    assert record["measured_on"] == "derived_copy"
