"""Blender geometry validation for bounded region displacement candidates."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import REPO_ROOT, run_blender

pytestmark = pytest.mark.blender
SCRIPT = REPO_ROOT / "tests" / "blender" / "check_body_region_displacement.py"


def test_candidate_is_non_destructive_and_rejects_face_inversion(
    blender: str, tmp_path: Path
) -> None:
    output = tmp_path / "geometry-report.json"
    result = run_blender(
        blender, "--factory-startup", "--python-exit-code", "1",
        "--python", str(SCRIPT), "--", str(output),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["translation"]["preservation"]["source_object_and_mesh_unchanged"]
    assert report["translation"]["geometry"]["face_count"] == 6
    assert report["inversion"]["reason"] == "face_normal_inversion"
    assert report["shape_keys"]["reason"] == (
        "shape_key_mesh_requires_dedicated_key_block_deformation"
    )
    assert report["bad_count"]["reason"] == "mesh_binding_vertex_count_mismatch"
