"""A skeleton must still be recognized after its files were written and read again.

Real rigs do not have joints at round coordinates. A value that lies between two
steps of the fingerprint's grid can land on either step after a file round trip,
which changes the hash although the skeleton is the same.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from modularcharacter.cli import main

pytestmark = pytest.mark.blender


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("part_format", ["glb", "fbx"])
def test_scaled_rig_is_recognized_after_every_file_round_trip(
    blender: str, assets: Path, tmp_path: Path, part_format: str
) -> None:
    source = assets / "humanoid_a_cm.fbx"
    config = tmp_path / "pipeline.yaml"
    config.write_text(
        "extraction:\n  export_format: " + part_format + "\n  category_rules:\n"
        "    - {match: body, category: body, applies_to: object}\n", encoding="utf-8")
    common = ["--output-root", str(tmp_path), "--blender", blender, "--config", str(config)]
    workspace = tmp_path / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    plan = tmp_path / "plan" / "assembly-plan.json"
    assert main(["extract", str(source), *common]) == 0
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan)]) == 0
    assert main(["assemble", str(plan), *common]) == 0
    assert main(["validate", str(plan), *common]) == 0
    assert read(plan)["status"] == "validated"
    assert main(["export", str(plan), *common, "--name", "Hero"]) == 0
