"""The sample for checking Unreal import by hand must build and describe itself."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

pytestmark = pytest.mark.blender


def test_sample_builds_with_expected_numbers(blender: str, tmp_path: Path) -> None:
    output = tmp_path / "sample"
    command = [sys.executable, str(REPO_ROOT / "tools" / "build_unreal_sample.py"),
               "--blender", blender, "--output", str(output)]
    done = subprocess.run(command, capture_output=True, text=True, errors="replace",
                          check=False, timeout=900)
    assert done.returncode == 0, done.stdout + done.stderr
    expected = json.loads((output / "expected.json").read_text(encoding="utf-8"))
    export = output / expected["export_directory"]
    assert (export / expected["files"]["combined"]).is_file()
    assert [part["mesh_name"] for part in expected["files"]["parts"]] == [
        "SK_Sample_Body01", "SK_Sample_Clothing01"]
    assert all((export / part["file"]).is_file() for part in expected["files"]["parts"])
    assert expected["skeleton"]["armature_name"] == "Armature"
    assert expected["skeleton"]["bone_count"] == len(expected["skeleton"]["bones"]) == 19
    assert [bone["name"] for bone in expected["skeleton"]["bones"] if bone["parent"] is None] \
        == ["Bone01"]
    assert expected["morph_targets"] == {"SK_Sample_Body01": ["Tall", "Wide"],
                                         "SK_Sample_Clothing01": ["Bulge", "Long"]}
    assert sorted(p["parameter_id"] for p in expected["parameters"]) == [
        "height", "hip_width", "shoulder_width"]

    presets = expected["presets"]
    assert all((output / preset["preview"]).is_file() for preset in presets.values())
    rest = presets["rest"]["bounds_unreal_cm_if_assumed"]
    assert rest["SK_Sample_Body01"] == {"min": [-15.0, -15.0, 105.0],
                                        "max": [15.0, 15.0, 135.0]}
    wide = presets["wide"]["bounds_unreal_cm_if_assumed"]
    assert wide["SK_Sample_Body01"]["max"][0] == pytest.approx(20.0, abs=0.01)
    assert wide["SK_Sample_Clothing01"]["min"][0] - rest["SK_Sample_Clothing01"]["min"][0] \
        == pytest.approx(2.7, abs=0.01)
    tall = presets["tall_bulge"]["bounds_unreal_cm_if_assumed"]
    assert tall["SK_Sample_Body01"]["max"][2] == pytest.approx(151.0, abs=0.01)
    assert tall["SK_Sample_Clothing01"]["min"][1] == pytest.approx(-10.0, abs=0.01)

    # Building again into the same place works; a directory that is not a sample is refused.
    assert subprocess.run(command, capture_output=True, check=False, timeout=900).returncode == 0
    other = tmp_path / "mine"
    other.mkdir()
    (other / "keep.txt").write_text("x", encoding="utf-8")
    refused = subprocess.run([*command[:-1], str(other)], capture_output=True, text=True,
                             check=False, timeout=900)
    assert refused.returncode != 0 and "is not empty" in refused.stderr
    assert (other / "keep.txt").is_file()
