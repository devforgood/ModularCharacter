"""End-to-end tests that run scripts/blender_inspect.py inside a real Blender.

Skipped when Blender is not available. Point BLENDER_BIN at the executable, or put
`blender` on PATH. Set REQUIRE_BLENDER=1 to fail instead of skipping (used in CI).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

pytestmark = pytest.mark.blender

REPO_ROOT = Path(__file__).resolve().parents[1]
INSPECTOR = REPO_ROOT / "scripts" / "blender_inspect.py"
MAKE_FIXTURE = REPO_ROOT / "tests" / "blender" / "make_fixture.py"
REPORT_SCHEMA = REPO_ROOT / "schemas" / "inspection-report.schema.json"

IMPORTED_FORMATS = ["fbx", "glb", "obj"]
ALL_FORMATS = [*IMPORTED_FORMATS, "blend"]
RIGGED_FORMATS = ["fbx", "glb", "blend"]


def run_blender(blender: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [blender, "--background", *args],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


def run_inspector(blender: str, output: Path, source: Path) -> subprocess.CompletedProcess[str]:
    """Run the inspector the way docs/ASSET_INSPECTOR.md documents it."""
    script = ["--python-exit-code", "1", "--python", str(INSPECTOR), "--"]
    if source.suffix == ".blend":
        return run_blender(blender, str(source), *script, "--output", str(output))
    return run_blender(blender, *script, "--input", str(source), "--output", str(output))


@pytest.fixture(scope="session")
def blender() -> str:
    candidate = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if candidate and Path(candidate).is_file():
        return str(candidate)
    message = "Blender not found; set BLENDER_BIN or put blender on PATH."
    if os.environ.get("REQUIRE_BLENDER") == "1":
        pytest.fail(message)
    pytest.skip(message)


@pytest.fixture(scope="session")
def assets(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    out_dir = tmp_path_factory.mktemp("assets")
    result = run_blender(
        blender, "--factory-startup", "--python-exit-code", "1",
        "--python", str(MAKE_FIXTURE), "--", str(out_dir),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for extension in ALL_FORMATS:
        assert (out_dir / f"fixture.{extension}").is_file(), result.stdout + result.stderr
    return out_dir


@pytest.fixture(scope="session")
def reports(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    out_dir = tmp_path_factory.mktemp("reports")
    result = {}
    for extension in ALL_FORMATS:
        output = out_dir / f"{extension}.json"
        completed = run_inspector(blender, output, assets / f"fixture.{extension}")
        assert completed.returncode == 0, completed.stdout + completed.stderr
        result[extension] = json.loads(output.read_text(encoding="utf-8"))
    return result


def body_of(report: dict) -> dict:
    bodies = [o for o in report["objects"] if o["type"] == "MESH" and o["name"] == "Body"]
    assert len(bodies) == 1, [o["name"] for o in report["objects"]]
    return bodies[0]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_report_matches_schema(reports: dict, extension: str) -> None:
    schema = json.loads(REPORT_SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(reports[extension]), key=str)
    assert not errors, [error.message for error in errors]


@pytest.mark.parametrize("extension", IMPORTED_FORMATS)
def test_startup_scene_does_not_leak(reports: dict, extension: str) -> None:
    """Only what the file contains may appear: no startup objects, no importer helpers."""
    report = reports[extension]
    assert not [o["name"] for o in report["objects"] if o["type"] in {"CAMERA", "LIGHT"}]
    assert "Cube" not in [o["name"] for o in report["objects"]]
    mesh_names = [o["name"] for o in report["objects"] if o["type"] == "MESH"]
    assert mesh_names == ["Body"]
    assert report["scene"]["mesh_count"] == 1
    assert report["scene"]["object_count"] == len(report["objects"])


@pytest.mark.parametrize("extension", IMPORTED_FORMATS)
def test_source_is_identified(reports: dict, assets: Path, extension: str) -> None:
    source = assets / f"fixture.{extension}"
    recorded = reports[extension]["source"]
    assert recorded["file_name"] == source.name
    assert recorded["format"] == extension
    assert recorded["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()


def test_blend_source_has_no_hash(reports: dict) -> None:
    recorded = reports["blend"]["source"]
    assert recorded["format"] == "blend"
    assert recorded["file_name"] == "fixture.blend"
    assert recorded["sha256"] is None


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_mesh_is_described(reports: dict, extension: str) -> None:
    mesh = body_of(reports[extension])["mesh"]
    assert mesh["vertex_count"] >= 8
    assert mesh["polygon_count"] >= 6
    assert mesh["non_manifold_edge_count"] == 0
    if extension == "glb":
        # KI-13: glTF stores a vertex per UV/normal seam, so the closed cube arrives
        # as six unconnected quads and every edge is reported as a boundary.
        assert mesh["connected_component_count"] == 6
        assert mesh["boundary_edge_count"] > 0
    else:
        assert mesh["connected_component_count"] == 1
        assert mesh["boundary_edge_count"] == 0
    assert mesh["uv_layers"]
    assert "Mesh 'Body' has no UV layers." not in reports[extension]["warnings"]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_material_is_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert report["scene"]["material_count"] == 1
    materials = body_of(report)["materials"]
    assert [m["name"] for m in materials] == ["Skin"]


@pytest.mark.parametrize("extension", RIGGED_FORMATS)
def test_rig_is_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert report["scene"]["armature_count"] == 1
    armature = next(o for o in report["objects"] if o["type"] == "ARMATURE")
    assert {"Root", "Tip"} <= {bone["name"] for bone in armature["armature"]["bones"]}
    mesh = body_of(report)["mesh"]
    assert {"Root", "Tip"} <= set(mesh["vertex_groups"])
    assert mesh["armature_modifiers"] == [armature["name"]]


def test_obj_is_reported_as_unrigged(reports: dict) -> None:
    report = reports["obj"]
    assert report["scene"]["armature_count"] == 0
    assert any("No armature objects" in warning for warning in report["warnings"])


def test_missing_input_fails(blender: str, tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    completed = run_inspector(blender, output, tmp_path / "missing.fbx")
    assert completed.returncode != 0
    assert not output.exists()


def test_source_file_is_not_modified(blender: str, assets: Path, tmp_path: Path) -> None:
    source = assets / "fixture.fbx"
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    completed = run_inspector(blender, tmp_path / "report.json", source)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
