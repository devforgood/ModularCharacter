"""End-to-end tests for the Blender material refinement stage."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = ROOT / "tests" / "blender" / "make_material_fixture.py"


def run_blender(blender: str, output: Path) -> None:
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(MAKE_FIXTURE),
         "--", str(output)], capture_output=True, text=True, timeout=300, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_inspect_and_refine_preserve_source(blender: str, tmp_path: Path) -> None:
    source = tmp_path / "leather.blend"
    run_blender(blender, source)
    before = digest(source)
    root = tmp_path / "output"

    assert main(["material", "inspect", str(source), "--output-root", str(root),
                 "--blender", blender]) == 0
    assert main(["material", "refine", str(source), "--mode", "parameters",
                 "--profile", "worn_leather", "--output-root", str(root),
                 "--blender", blender]) == 0

    workspace = root / ("asset-" + before[:16]) / "materials"
    inventory = json.loads((workspace / "inventory.json").read_text(encoding="utf-8"))
    refined = json.loads((workspace / "refined.json").read_text(encoding="utf-8"))
    manifest = json.loads((workspace / "material-manifest.json").read_text(encoding="utf-8"))
    assert any(item["material_type"] == "leather" for item in inventory["materials"])
    assert refined["refinement"]["status"] == "completed"
    assert refined["refinement"]["changes"][0]["changes"]["roughness"]["after"] == pytest.approx(0.68)
    assert (workspace / "refined.blend").is_file()
    assert manifest["source"]["sha256"] == before
    assert digest(source) == before


def test_full_mode_fails_explicitly_without_comfyui(blender: str, tmp_path: Path,
                                                    capsys: pytest.CaptureFixture) -> None:
    source = tmp_path / "missing.blend"
    source.write_bytes(b"placeholder")
    assert main(["material", "refine", str(source), "--mode", "full",
                 "--output-root", str(tmp_path / "out"), "--blender", blender]) == 2
    assert "Phase 2 ComfyUI adapter" in capsys.readouterr().err
