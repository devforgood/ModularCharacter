"""End-to-end tests that run scripts/blender_inspect.py inside a real Blender.

Skipped when Blender is not available. Point BLENDER_BIN at the executable, or put
`blender` on PATH. Set REQUIRE_BLENDER=1 to fail instead of skipping (used in CI).
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
from pathlib import Path

import pytest
from conftest import ALL_FORMATS, run_blender
from jsonschema import Draft202012Validator

from modularcharacter.core.inspection.record import character_record_from_report

pytestmark = pytest.mark.blender

REPO_ROOT = Path(__file__).resolve().parents[1]
INSPECTOR = REPO_ROOT / "scripts" / "blender_inspect.py"
REPORT_SCHEMA = REPO_ROOT / "schemas" / "inspection-report.schema.json"
CHARACTER_SCHEMA = REPO_ROOT / "schemas" / "character.schema.json"

IMPORTED_FORMATS = ["fbx", "glb", "obj"]
RIGGED_FORMATS = ["fbx", "glb", "blend"]


def run_inspector(
    blender: str, output: Path, source: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    """Run the inspector the way docs/ASSET_INSPECTOR.md documents it."""
    script = ["--python-exit-code", "1", "--python", str(INSPECTOR), "--"]
    if source.suffix == ".blend":
        return run_blender(blender, str(source), *script, "--output", str(output), *extra)
    return run_blender(
        blender, *script, "--input", str(source), "--output", str(output), *extra
    )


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


def mesh_object(report: dict, name: str) -> dict:
    found = [o for o in report["objects"] if o["type"] == "MESH" and o["name"] == name]
    assert len(found) == 1, [o["name"] for o in report["objects"]]
    return found[0]


def schema_errors(schema_path: Path, document: dict) -> list[str]:
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_report_matches_schema(reports: dict, extension: str) -> None:
    assert schema_errors(REPORT_SCHEMA, reports[extension]) == []


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_report_converts_to_character_record(reports: dict, extension: str) -> None:
    record = character_record_from_report(reports[extension])
    assert schema_errors(CHARACTER_SCHEMA, record) == []
    assert record["source"]["format"] == extension
    assert record["inspection"]["mesh_count"] == 3
    assert record["inspection"]["up_axis"] == "Z"


@pytest.mark.parametrize("extension", IMPORTED_FORMATS)
def test_startup_scene_does_not_leak(reports: dict, extension: str) -> None:
    """Only what the file contains may appear: no startup objects, no importer helpers."""
    report = reports[extension]
    assert not [o["name"] for o in report["objects"] if o["type"] in {"CAMERA", "LIGHT"}]
    assert "Cube" not in [o["name"] for o in report["objects"]]
    mesh_names = sorted(o["name"] for o in report["objects"] if o["type"] == "MESH")
    assert mesh_names == ["Body", "Prop", "Suit"]
    assert report["scene"]["mesh_count"] == 3
    assert report["scene"]["object_count"] == len(report["objects"])


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_source_is_identified(reports: dict, assets: Path, extension: str) -> None:
    source = assets / f"fixture.{extension}"
    recorded = reports[extension]["source"]
    assert recorded["file_name"] == source.name
    assert recorded["format"] == extension
    assert recorded["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_absolute_paths_are_left_out_by_default(reports: dict, extension: str) -> None:
    """KI-5: reports are shared, so local paths are opt-in."""
    report = reports[extension]
    assert report["source"]["path"] is None
    assert all(image["path"] is None for image in report["images"])


def test_absolute_paths_can_be_requested(blender: str, assets: Path, tmp_path: Path) -> None:
    source = assets / "fixture.fbx"
    output = tmp_path / "report.json"
    completed = run_inspector(blender, output, source, "--include-absolute-paths")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert Path(report["source"]["path"]) == source
    assert [Path(image["path"]).name for image in report["images"]] == ["cloth_color.png"]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_closed_mesh_is_described(reports: dict, extension: str) -> None:
    mesh = mesh_object(reports[extension], "Body")["mesh"]
    assert mesh["vertex_count"] >= 8
    assert mesh["polygon_count"] >= 6
    assert mesh["non_manifold_edge_count"] == 0
    assert mesh["uv_layers"]
    assert "Mesh 'Body' has no UV layers." not in reports[extension]["warnings"]
    if extension == "glb":
        # glTF stores a vertex per UV/normal seam, so the closed cube arrives as six
        # unconnected quads. The raw counts say so; the welded counts see through it.
        assert mesh["connected_component_count"] == 6
        assert mesh["boundary_edge_count"] == 24
    else:
        assert mesh["connected_component_count"] == 1
        assert mesh["boundary_edge_count"] == 0


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_welded_topology_is_the_same_in_every_format(reports: dict, extension: str) -> None:
    """KI-13: position-welded counts are comparable across formats."""
    body = mesh_object(reports[extension], "Body")["mesh"]["welded"]
    assert body["vertex_count"] == 8
    assert body["connected_component_count"] == 1
    assert body["boundary_edge_count"] == 0
    prop = mesh_object(reports[extension], "Prop")["mesh"]["welded"]
    assert prop["vertex_count"] == 4
    assert prop["connected_component_count"] == 1
    assert prop["boundary_edge_count"] == 4


@pytest.mark.parametrize("extension", ["fbx", "glb", "blend"])
def test_rotation_is_reported_in_any_rotation_mode(reports: dict, extension: str) -> None:
    """KI-3: glTF imports use quaternion mode, where Object.rotation_euler is stale."""
    prop = mesh_object(reports[extension], "Prop")
    assert prop["rotation_mode"] == ("QUATERNION" if extension == "glb" else "XYZ")
    assert prop["rotation_euler"] == pytest.approx([0.0, 0.0, math.pi / 2], abs=1e-5)
    w, x, y, z = prop["rotation_quaternion"]
    assert [abs(w), x, y, abs(z)] == pytest.approx(
        [math.sqrt(0.5), 0.0, 0.0, math.sqrt(0.5)], abs=1e-5
    )


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_world_matrix_places_the_rotated_plane(reports: dict, extension: str) -> None:
    """Whatever each importer does with object transforms, the world result agrees."""
    prop = mesh_object(reports[extension], "Prop")
    matrix = prop["matrix_world"]
    assert matrix[3] == pytest.approx([0.0, 0.0, 0.0, 1.0])
    assert prop["bounds_world"]["min"] == pytest.approx([1.5, -0.5, 0.0], abs=1e-5)
    assert prop["bounds_world"]["max"] == pytest.approx([2.5, 0.5, 0.0], abs=1e-5)
    if extension != "obj":  # OBJ has no object transforms; the importer bakes them
        assert [row[3] for row in matrix[:3]] == pytest.approx([2.0, 0.0, 0.0], abs=1e-5)
        assert [row[0] for row in matrix[:3]] == pytest.approx([0.0, 1.0, 0.0], abs=1e-5)


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_materials_are_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert report["scene"]["material_count"] == 4
    assert [m["name"] for m in mesh_object(report, "Body")["materials"]] == ["Skin"]
    assert [m["name"] for m in mesh_object(report, "Prop")["materials"]] == ["Cloth"]
    assert [m["name"] for m in mesh_object(report, "Suit")["materials"]] == ["Jacket", "Trim"]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_textures_are_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert mesh_object(report, "Body")["materials"][0]["textures"] == []
    textures = mesh_object(report, "Prop")["materials"][0]["textures"]
    assert len(textures) == 1
    assert textures[0]["used_for"] == ["Base Color"]

    assert len(report["images"]) == 1
    image = report["images"][0]
    assert image["name"] == textures[0]["image"]
    assert image["size"] == [4, 4]
    if extension == "glb":
        assert image["packed"] is True  # GLB embeds its textures
    else:
        assert image["packed"] is False
        assert image["file_name"] == "cloth_color.png"
    assert not [w for w in report["warnings"] if "could not be loaded" in w]


@pytest.mark.parametrize("extension", RIGGED_FORMATS)
def test_rig_is_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert report["scene"]["armature_count"] == 1
    armature = next(o for o in report["objects"] if o["type"] == "ARMATURE")
    assert {"Root", "Tip"} <= {bone["name"] for bone in armature["armature"]["bones"]}
    mesh = mesh_object(report, "Body")["mesh"]
    assert {"Root", "Tip"} <= set(mesh["vertex_groups"])
    assert mesh["armature_modifiers"] == [armature["name"]]
    assert "Mesh 'Prop' has no armature modifier." in report["warnings"]
    assert "Mesh 'Body' has no armature modifier." not in report["warnings"]


@pytest.mark.parametrize("extension", RIGGED_FORMATS)
def test_shape_keys_are_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    assert mesh_object(report, "Body")["mesh"]["shape_keys"] == ["Basis", "Smile"]
    assert mesh_object(report, "Prop")["mesh"]["shape_keys"] == []


@pytest.mark.parametrize("extension", RIGGED_FORMATS)
def test_animation_is_reported(reports: dict, extension: str) -> None:
    report = reports[extension]
    armature = next(o for o in report["objects"] if o["type"] == "ARMATURE")
    names = [action["name"] for action in report["actions"]]
    assert armature["action"] in names
    assert "Walk" in armature["action"]  # FBX prefixes it with the object name
    walk = next(a for a in report["actions"] if a["name"] == armature["action"])
    assert walk["frame_range"] == pytest.approx([1.0, 10.0])


def test_obj_is_reported_as_static(reports: dict) -> None:
    report = reports["obj"]
    assert report["scene"]["armature_count"] == 0
    assert report["actions"] == []
    assert mesh_object(report, "Body")["mesh"]["shape_keys"] == []
    assert report["warnings"] == [
        "No armature objects were found; asset may be static or unrigged."
    ]


def test_coordinate_frame_is_blenders(reports: dict) -> None:
    for report in reports.values():
        assert report["scene"]["coordinate_frame"] == {
            "up_axis": "Z", "forward_axis": "-Y", "handedness": "right",
        }


def test_what_the_source_says_of_its_axes_and_unit(reports: dict) -> None:
    said = {kind: report["source"]["conventions"] for kind, report in reports.items()}
    assert {kind: (found["status"], found["up_axis"], found["front_axis"],
                   found["unit_in_metres"]) for kind, found in said.items()} == {
        "fbx": ("stated", "+Y", "+Z", 0.01), "glb": ("fixed_by_format", "+Y", "+Z", 1.0),
        "obj": ("not_stated", None, None, None), "blend": ("fixed_by_format", "+Z", "-Y", 1.0)}


@pytest.fixture(scope="module")
def described(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    found = {}
    for name in ("described.blend", "described_z_up.fbx"):
        output = tmp_path_factory.mktemp("described") / "report.json"
        completed = run_inspector(blender, output, assets / name)
        assert completed.returncode == 0, completed.stdout + completed.stderr
        found[Path(name).suffix[1:]] = json.loads(output.read_text(encoding="utf-8"))
        assert schema_errors(REPORT_SCHEMA, found[Path(name).suffix[1:]]) == []
    return found


def test_an_fbx_with_other_axes_says_so_and_is_read_alike(described: dict, reports: dict) -> None:
    said = described["fbx"]["source"]["conventions"]
    assert (said["up_axis"], said["front_axis"], said["handedness"], said["unit_in_metres"]) == (
        "+Z", "-Y", "right", 1.0)
    for corner in ("min", "max"):
        assert mesh_object(described["fbx"], "Prop")["bounds_world"][corner] == pytest.approx(
            mesh_object(reports["fbx"], "Prop")["bounds_world"][corner], abs=1e-5)


@pytest.mark.parametrize("extension", ["blend", "fbx"])
def test_actions_say_what_they_animate(described: dict, extension: str) -> None:
    moved: dict[str, set] = {"bones": set(), "shape_keys": set(), "object_transforms": set()}
    held = set()
    for action in described[extension]["actions"]:
        for kind, names in moved.items():
            for item in action["animates"][kind]:
                name = item.get("name", item.get("channel"))
                (names if item["keys_differ"] else held).add(name)
    assert moved == {"bones": {"Tip"}, "shape_keys": {"Smile"}, "object_transforms": {"location"}}
    assert "Root" in held  # it has keys and stays where it is


def test_other_objects_with_a_shape_have_bounds(described: dict) -> None:
    objects = {obj["name"]: obj for obj in described["blend"]["objects"]}
    assert objects["Line"]["bounds_world"] == {"min": [0.0, 0.0, 0.0], "max": [1.0, 2.0, 3.0]}
    assert objects["Mark"]["bounds_world"] is None
    # From joint to joint: the last bone's end is not in every format.
    assert objects["Rig"]["bounds_world"] == {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.5]}


def test_images_outside_the_materials_are_listed_apart(described: dict, reports: dict) -> None:
    report = described["blend"]
    assert [image["name"] for image in report["images"]] == ["ClothColor"]
    assert {image["name"]: image["materials"] for image in report["other_images"]} == {
        "InGroup": ["Trim"], "OnUnused": ["Unused"], "Loose": []}
    assert all(image["path"] is None for image in report["other_images"])
    assert all(found["other_images"] == [] for found in reports.values())


def test_weld_tolerance_can_be_set(blender: str, assets: Path, tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    completed = run_inspector(blender, output, assets / "fixture.glb", "--weld-tolerance", "0")
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    welded = mesh_object(report, "Body")["mesh"]["welded"]
    assert welded["tolerance"] == 0
    assert welded["connected_component_count"] == 1


def test_missing_input_fails(blender: str, tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    completed = run_inspector(blender, output, tmp_path / "missing.fbx")
    assert completed.returncode != 0
    assert not output.exists()


def test_unknown_argument_fails(blender: str, assets: Path, tmp_path: Path) -> None:
    output = tmp_path / "report.json"
    completed = run_inspector(blender, output, assets / "fixture.fbx", "--no-such-option")
    assert completed.returncode != 0
    assert not output.exists()


def test_source_file_is_not_modified(blender: str, assets: Path, tmp_path: Path) -> None:
    source = assets / "fixture.fbx"
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    completed = run_inspector(blender, tmp_path / "report.json", source)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
