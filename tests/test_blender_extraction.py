"""End-to-end tests of `modularcharacter extract` against a real Blender."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import pytest
from conftest import ALL_FORMATS
from jsonschema import Draft202012Validator

from modularcharacter.adapters.blender.runner import run_blender_script, script_path
from modularcharacter import cli
from modularcharacter.adapters.blender.runner import BlenderRunError
from modularcharacter.core.rigging.fingerprint import FINGERPRINT_VERSION
from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RIGGED_FORMATS = ["fbx", "glb", "blend"]
# glTF stores triangles, so a quad counts twice there.
QUADS_PER_FACE = {"fbx": 1, "obj": 1, "blend": 1, "glb": 2}


def schema_errors(schema_name: str, document: dict) -> list[str]:
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Workspace:
    def __init__(self, root: Path) -> None:
        workspaces = [path for path in root.iterdir() if path.is_dir()]
        assert len(workspaces) == 1, workspaces
        self.path = workspaces[0]
        self.manifest = read(self.path / "manifest.json")
        self.character = read(self.path / "character.json")
        self.inspection = read(self.path / "inspection.json")
        self.parts = [read(self.path / entry["record"]) for entry in self.character["parts"]]

    def part(self, object_name: str, material_name: str | None = None) -> dict:
        found = [
            part for part in self.parts
            if part["extraction"]["object_name"] == object_name
            and material_name in (None, part["extraction"]["material_name"])
        ]
        assert len(found) == 1, [part["extraction"] for part in self.parts]
        return found[0]


def extract(blender: str, source: Path, root: Path, *extra: str) -> Workspace:
    code = main(["extract", str(source), "--output-root", str(root), "--blender", blender, *extra])
    assert code == 0
    return Workspace(root)


@pytest.fixture(scope="session")
def by_material(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    root = tmp_path_factory.mktemp("by_material")
    return {
        extension: extract(
            blender, assets / f"fixture.{extension}", root / extension, "--mode", "materials"
        )
        for extension in ALL_FORMATS
    }


@pytest.fixture(scope="session")
def by_object(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Workspace:
    return extract(blender, assets / "fixture.fbx", tmp_path_factory.mktemp("by_object"))


def reinspect(blender: str, part_file: Path, tmp_path: Path) -> dict:
    """Import an extracted part file again and inspect what is really in it."""
    output = tmp_path / (part_file.stem + ".json")
    is_blend = part_file.suffix == ".blend"
    run_blender_script(
        Path(blender), script_path("blender_inspect.py"),
        ["--output", str(output)] if is_blend
        else ["--input", str(part_file), "--output", str(output)],
        startup_file=part_file if is_blend else None,
    )
    return read(output)


def test_each_object_becomes_one_part(by_object: Workspace) -> None:
    assert sorted(p["extraction"]["object_name"] for p in by_object.parts) == [
        "Body", "Prop", "Suit",
    ]
    assert {p["extraction"]["method"] for p in by_object.parts} == {"object"}
    suit = by_object.part("Suit")
    assert suit["attributes"]["material_refs"] == ["Jacket", "Trim"]
    assert suit["segmentation"]["mask_domain"] == "object"
    assert suit["geometry"]["is_manifold"] is True
    assert suit["warnings"] == []


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_multi_material_object_is_split(by_material: dict, extension: str) -> None:
    workspace = by_material[extension]
    assert len(workspace.parts) == 4
    assert workspace.part("Body")["extraction"]["method"] == "object"
    assert workspace.part("Prop")["extraction"]["method"] == "object"

    per_face = QUADS_PER_FACE[extension]
    jacket = workspace.part("Suit", "Jacket")
    trim = workspace.part("Suit", "Trim")
    assert jacket["extraction"]["method"] == trim["extraction"]["method"] == "material"
    assert jacket["geometry"]["polygon_count"] == 4 * per_face
    assert trim["geometry"]["polygon_count"] == 2 * per_face
    assert jacket["attributes"]["material_refs"] == ["Jacket"]
    assert trim["attributes"]["material_refs"] == ["Trim"]
    assert trim["segmentation"]["mask_domain"] == "face"


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_no_polygons_are_lost(by_material: dict, extension: str) -> None:
    workspace = by_material[extension]
    stage = workspace.manifest["stages"]["extraction"]
    source_polygons = sum(
        obj["mesh"]["polygon_count"] for obj in workspace.inspection["objects"] if "mesh" in obj
    )
    assert stage["source_polygon_count"] == source_polygons
    assert stage["part_polygon_count"] == source_polygons
    assert sum(p["geometry"]["polygon_count"] for p in workspace.parts) == source_polygons
    assert stage["skipped"] == []


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_cut_edges_are_reported(by_material: dict, extension: str) -> None:
    """The Trim region's outline is six edges; both sides of the cut report them."""
    workspace = by_material[extension]
    for material in ("Jacket", "Trim"):
        part = workspace.part("Suit", material)
        geometry = part["geometry"]
        assert geometry["cut_boundary_edge_count"] == 6
        assert geometry["boundary_edge_count"] == 6
        assert geometry["connected_component_count_welded"] == 1
        assert geometry["is_manifold"] is False
        assert part["warnings"] == [
            "Splitting by material opened 6 boundary edges; the part is not closed there."
        ]
    body = workspace.part("Body")
    assert body["geometry"]["cut_boundary_edge_count"] == 0
    assert body["geometry"]["is_manifold"] is True
    assert workspace.part("Prop")["warnings"] == [
        "Part has 4 open boundary edges from the source mesh."
    ]


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_placement_is_recorded(by_material: dict, extension: str) -> None:
    prop = by_material[extension].part("Prop")
    assert prop["geometry"]["bounds_world"]["min"] == pytest.approx([1.5, -0.5, 0.0], abs=1e-5)
    assert prop["geometry"]["bounds_world"]["max"] == pytest.approx([2.5, 0.5, 0.0], abs=1e-5)
    transform = prop["transform"]
    assert transform["coordinate_system"] == "blender_z_up_neg_y_forward"
    assert transform["unit_scale"] == 1.0
    assert transform["scale"] == pytest.approx([1.0, 1.0, 1.0], abs=1e-5)
    if extension != "obj":  # OBJ has no object transforms; the importer bakes them
        assert transform["origin"] == pytest.approx([2.0, 0.0, 0.0], abs=1e-5)
        assert prop["geometry"]["bounds_local"]["min"] == pytest.approx([-0.5, -0.5, 0.0], abs=1e-5)


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_records_match_their_schemas(by_material: dict, extension: str) -> None:
    workspace = by_material[extension]
    assert schema_errors("manifest.schema.json", workspace.manifest) == []
    assert schema_errors("character.schema.json", workspace.character) == []
    assert schema_errors("inspection-report.schema.json", workspace.inspection) == []
    for part in workspace.parts:
        assert schema_errors("part.schema.json", part) == []


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_provenance_is_recorded(by_material: dict, assets: Path, extension: str) -> None:
    workspace = by_material[extension]
    source_hash = sha256(assets / f"fixture.{extension}")
    assert workspace.manifest["source"]["sha256"] == source_hash
    assert workspace.path.name == workspace.manifest["asset_id"] == "asset-" + source_hash[:16]
    assert workspace.manifest["stages"]["extraction"]["mode"] == "materials"
    assert workspace.manifest["config"]["extraction"]["mode"] == "materials"
    assert workspace.manifest["config"]["blender"]["executable"] is None

    assert [entry["part_id"] for entry in workspace.character["parts"]] == [
        part["part_id"] for part in workspace.parts
    ]
    for part in workspace.parts:
        assert part["source_asset_id"] == workspace.manifest["asset_id"]
        assert part["source_file_sha256"] == source_hash
        assert part["category"] == "unknown"
        assert part["segmentation"]["review_required"] is True
        assert part["compatibility"]["class"] == "unknown"
        assert part["compatibility"]["accepted_for_same_skeleton_mvp"] is False
        assert part["export"]["status"] == "not_exported"
        part_file = workspace.path / part["file"]["path"]
        assert part["file"]["sha256"] == sha256(part_file)


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_manifest_hashes_every_file(by_material: dict, extension: str) -> None:
    workspace = by_material[extension]
    on_disk = {
        path.relative_to(workspace.path).as_posix(): sha256(path)
        for path in workspace.path.rglob("*")
        if path.is_file() and path.name != "manifest.json"
    }
    assert workspace.manifest["files"] == on_disk
    skeletons = len(workspace.character["skeleton_profiles"])
    assert skeletons == (0 if extension == "obj" else 1)
    # What Blender printed in each stage is kept, and listed with its hash like any file.
    logs = {name for name in on_disk if name.startswith("logs/")}
    assert logs == {"logs/inspect.log", "logs/extract.log",
                    "logs/crossing_baseline.log"}
    # character, inspection, pose profile and the parts' crossings, a file and a record
    # per part, the skeleton
    assert len(on_disk) - len(logs) == 4 + 2 * len(workspace.parts) + skeletons


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_texture_reference_follows_the_part(by_material: dict, extension: str) -> None:
    attributes = by_material[extension].part("Prop")["attributes"]
    assert attributes["material_refs"] == ["Cloth"]
    assert len(attributes["texture_refs"]) == 1
    assert attributes["materials"][0]["textures"][0]["used_for"] == ["Base Color"]
    assert attributes["materials"][0]["textures"][0]["image"] == attributes["texture_refs"][0]


@pytest.mark.parametrize("extension", RIGGED_FORMATS)
def test_rig_data_stays_on_the_part(by_material: dict, extension: str) -> None:
    body = by_material[extension].part("Body")
    assert body["rig"]["status"] == "skinned"
    assert body["rig"]["weight_status"] == "valid"
    assert body["rig"]["armature_id"]
    assert {"Root", "Tip"} <= set(body["attributes"]["vertex_groups"])
    assert body["attributes"]["shape_keys"] == ["Basis", "Smile"]
    assert body["compatibility"]["reasons"] == [
        "Not yet compared with a target skeleton; the compatibility gate decides.",
        "Pose profile needs review; the asset is not confirmed to be in A-pose.",
    ]
    assert body["compatibility"]["accepted_for_same_skeleton_mvp"] is False
    profiles = by_material[extension].character["skeleton_profiles"]
    assert len(profiles) == 1
    assert body["rig"]["skeleton_profile_id"] == profiles[0]["skeleton_profile_id"]
    assert body["rig"]["skeleton_fingerprint"] == profiles[0]["skeleton_fingerprint"]
    assert body["rig"]["bind_pose_fingerprint"] == profiles[0]["bind_pose_fingerprint"]
    assert body["rig"]["fingerprint_version"] == FINGERPRINT_VERSION
    prop = by_material[extension].part("Prop")
    assert prop["rig"]["status"] == "unrigged"
    assert prop["rig"]["weight_status"] == "missing"
    assert prop["compatibility"]["reasons"][0] == "Part is not rigged."
    assert prop["rig"]["skeleton_profile_id"] is None
    # One skinned mesh among unrigged ones: the asset as a whole is only partly rigged.
    assert by_material[extension].manifest["stages"]["extraction"]["rig_status"] == "partial"


@pytest.mark.parametrize("extension", ["fbx", "glb"])
def test_part_files_contain_what_the_records_say(
    blender: str, by_material: dict, tmp_path: Path, extension: str
) -> None:
    """Read each part file again: geometry, UVs, materials, rig and placement survive."""
    workspace = by_material[extension]
    # Parts are .blend files, which keep the polygons the source was read with:
    # quads from FBX, two triangles for each of them from GLB.
    expected_polygons = {key: count * QUADS_PER_FACE[extension]
                         for key, count in {"Body": 6, "Prop": 1, "Jacket": 4, "Trim": 2}.items()}
    for part in workspace.parts:
        report = reinspect(blender, workspace.path / part["file"]["path"], tmp_path)
        meshes = [obj for obj in report["objects"] if obj["type"] == "MESH"]
        assert len(meshes) == 1
        mesh = meshes[0]
        key = part["extraction"]["material_name"] or part["extraction"]["object_name"]

        assert mesh["mesh"]["polygon_count"] == expected_polygons[key]
        assert mesh["mesh"]["uv_layers"]
        assert [m["name"] for m in mesh["materials"]] == part["attributes"]["material_refs"]
        assert mesh["mesh"]["welded"]["boundary_edge_count"] == (
            part["geometry"]["boundary_edge_count"]
        )
        bounds = part["geometry"]["bounds_world"]
        assert mesh["bounds_world"]["min"] == pytest.approx(bounds["min"], abs=1e-4)
        assert mesh["bounds_world"]["max"] == pytest.approx(bounds["max"], abs=1e-4)

        if key == "Body":
            assert report["scene"]["armature_count"] == 1
            assert {"Root", "Tip"} <= set(mesh["mesh"]["vertex_groups"])
            assert mesh["mesh"]["shape_keys"] == ["Basis", "Smile"]
            assert mesh["mesh"]["armature_modifiers"]
        else:
            assert report["scene"]["armature_count"] == 0
        if key == "Prop":
            assert len(report["images"]) == 1 and report["images"][0]["size"] == [4, 4]
        assert report["actions"] == []  # animation is not carried into parts


def test_source_file_is_not_modified(blender: str, assets: Path, tmp_path: Path) -> None:
    source = assets / "fixture.blend"
    before = sha256(source)
    extract(blender, source, tmp_path, "--mode", "materials")
    assert sha256(source) == before


def test_rerun_replaces_parts_and_keeps_ids_stable(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "fixture.fbx"
    first = extract(blender, source, tmp_path, "--mode", "materials")
    again = extract(blender, source, tmp_path, "--mode", "materials")
    assert [p["part_id"] for p in again.parts] == [p["part_id"] for p in first.parts]

    by_object = extract(blender, source, tmp_path)
    assert len(by_object.parts) == 3
    remaining = sorted(path.name for path in (by_object.path / "parts").iterdir())
    assert len(remaining) == 6, remaining  # the material parts of the earlier runs are gone
    skeleton = by_object.character["skeleton_profiles"][0]["record"]
    assert set(by_object.manifest["files"]) == {
        "character.json", "inspection.json", "pose-profile.json", skeleton,
        "intersection-baseline.json",
        # what Blender printed, listed with its hash like any file
        "logs/inspect.log", "logs/extract.log", "logs/crossing_baseline.log",
        *(f"parts/{name}" for name in remaining),
    }


def test_configuration_file_drives_the_run(blender: str, assets: Path, tmp_path: Path) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text(
        "extraction:\n"
        "  mode: materials\n"
        "  export_format: fbx\n"
        "  category_rules:\n"
        "    - {match: body, category: body, applies_to: object}\n"
        "    - {match: 'jack*', category: clothing, subcategory: jacket,\n"
        "       applies_to: material}\n",
        encoding="utf-8",
    )
    workspace = extract(
        blender, assets / "fixture.glb", tmp_path / "out", "--config", str(config)
    )
    assert workspace.part("Body")["category"] == "body"
    assert workspace.part("Body")["category_source"] == {"method": "rule", "rule": "body"}
    assert workspace.part("Body")["segmentation"]["review_required"] is False
    assert workspace.part("Suit", "Jacket")["category"] == "clothing"
    assert workspace.part("Suit", "Jacket")["subcategory"] == "jacket"
    assert workspace.part("Suit", "Trim")["category"] == "unknown"
    categories = {entry["part_id"]: entry["category"] for entry in workspace.character["parts"]}
    assert categories[workspace.part("Body")["part_id"]] == "body"
    for part in workspace.parts:
        assert part["file"]["format"] == "fbx"
        assert (workspace.path / part["file"]["path"]).suffix == ".fbx"
        assert schema_errors("part.schema.json", part) == []


@pytest.mark.parametrize("source_name, object_name", [
    ("fixture.fbx", "Prop"),  # a texture file next to the source
    ("humanoid_a_tex.blend", "Body"),  # a texture stored in the source, its file gone
])
def test_fbx_parts_carry_their_textures(
    blender: str, assets: Path, tmp_path: Path, source_name: str, object_name: str
) -> None:
    """An FBX part is read with the source and its textures gone from the disk."""
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction: {export_format: fbx}\n", encoding="utf-8")
    origin = tmp_path / "in"
    origin.mkdir()
    for name in (source_name, "cloth_color.png"):
        shutil.copyfile(assets / name, origin / name)
    workspace = extract(blender, origin / source_name, tmp_path / "out", "--config", str(config))
    shutil.rmtree(origin)
    part = next(part for part in workspace.parts
                if part["extraction"]["object_name"] == object_name)
    alone = tmp_path / "alone" / "part.fbx"
    alone.parent.mkdir()
    shutil.copyfile(workspace.path / part["file"]["path"], alone)

    report = reinspect(blender, alone, tmp_path)
    assert part["attributes"]["texture_refs"]
    sizes = {image["name"]: image["size"] for image in report["images"]}
    assert sizes and all(size == [4, 4] for size in sizes.values()), sizes
    assert not [w for w in report["warnings"] if "could not be loaded" in w]


def test_blend_export_format(blender: str, assets: Path, tmp_path: Path) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction: {export_format: blend}\n", encoding="utf-8")
    workspace = extract(blender, assets / "fixture.fbx", tmp_path / "out", "--config", str(config))
    for part in workspace.parts:
        part_file = workspace.path / part["file"]["path"]
        assert part_file.suffix == ".blend" and part_file.stat().st_size > 0


def test_inspect_command_writes_report_and_character(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    code = main(["inspect", str(assets / "fixture.obj"), "--output-root", str(tmp_path),
                 "--blender", blender])
    assert code == 0
    workspace = Workspace(tmp_path)
    assert workspace.inspection["scene"]["mesh_count"] == 3
    assert workspace.character["parts"] == []
    assert workspace.character["skeleton_profiles"] == []  # OBJ carries no skeleton
    # Inspecting alone says nothing about pose normalization or extraction.
    assert set(workspace.manifest["stages"]) == {"inspection", "skeleton_profiling"}
    assert workspace.manifest["stages"]["skeleton_profiling"]["profile_count"] == 0
    assert schema_errors("manifest.schema.json", workspace.manifest) == []


# -- pose linkage ---------------------------------------------------------------


@pytest.mark.parametrize("extension", ALL_FORMATS)
def test_unclassifiable_pose_is_recorded_and_fails_closed(by_material: dict, extension: str) -> None:
    """The test asset is no humanoid and only partly rigged: its pose stays unknown."""
    workspace = by_material[extension]
    stage = workspace.manifest["stages"]["pose_normalization"]
    profile = read(workspace.path / stage["record"])
    assert schema_errors("pose-profile.schema.json", profile) == []
    assert stage["status"] == "completed" and stage["result"] == "needs_review"
    assert stage["pose_profile_id"] == profile["pose_profile_id"]
    assert profile["source_pose"] == "unknown" and profile["review_required"] is True
    assert profile["rig_status"] == ("unrigged" if extension == "obj" else "partial")
    assert profile["normalization_method"] == "none"
    for part in workspace.parts:
        assert part["pose_profile_id"] == profile["pose_profile_id"]
        assert part["pose_status"] == "needs_review"
        assert part["transform"]["pose"] == "unknown"
        assert part["compatibility"]["class"] == "unknown"
        assert part["compatibility"]["accepted_for_same_skeleton_mvp"] is False
        assert any("needs review" in reason for reason in part["compatibility"]["reasons"])


# -- unusual names and failures ---------------------------------------------------


def test_unusual_source_file_name(blender: str, assets: Path, tmp_path: Path) -> None:
    source = tmp_path / "in" / "캐릭터 모델 (v2) #1 & co.fbx"
    source.parent.mkdir()
    shutil.copyfile(assets / "fixture.fbx", source)
    workspace = extract(blender, source, tmp_path / "out", "--mode", "materials")
    assert re.fullmatch(r"asset-[0-9a-f]{16}", workspace.path.name)
    assert workspace.manifest["source"]["file_name"] == source.name
    assert len(workspace.parts) == 4
    for part in workspace.parts:
        assert re.fullmatch(r"parts/part-[0-9a-f]{16}-[0-9a-f]{8}\.blend", part["file"]["path"])
        assert part["source"]["file_name"] == source.name
    # The same bytes under another name are the same asset.
    assert workspace.path.name == by_name(assets / "fixture.fbx")


def by_name(source: Path) -> str:
    return "asset-" + sha256(source)[:16]


def assert_failed_cleanly(root: Path, message: str) -> None:
    workspace = Workspace(root)
    stage = workspace.manifest["stages"]["extraction"]
    assert stage["status"] == "failed" and stage["files"] == [] and stage["part_count"] == 0
    assert message in stage["error"]
    assert workspace.character["parts"] == []
    assert not list((workspace.path / "parts").glob("*"))
    assert not (workspace.path / ".extraction-staging").exists()
    assert not [name for name in workspace.manifest["files"] if name.startswith("parts/")]
    assert schema_errors("manifest.schema.json", workspace.manifest) == []
    assert schema_errors("character.schema.json", workspace.character) == []


def run_extract(blender: str, source: Path, root: Path) -> int:
    return main(["extract", str(source), "--output-root", str(root), "--blender", blender,
                 "--mode", "materials"])


def test_failed_extraction_is_not_published_as_success(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    """Blender dies after writing some parts: an earlier good result must not remain."""
    source = assets / "fixture.fbx"
    assert run_extract(blender, source, tmp_path) == 0
    real = cli.run_blender_script

    def crash_midway(blender_path, script, script_args, **options):
        if script.name != "blender_extract.py":
            return real(blender_path, script, script_args, **options)
        staging = Path(script_args[script_args.index("--output-dir") + 1])
        staging.mkdir(parents=True, exist_ok=True)
        (staging / "part-half-written.blend").write_bytes(b"partial")
        raise BlenderRunError("blender_extract.py failed with exit code 1:\nsimulated crash")

    monkeypatch.setattr(cli, "run_blender_script", crash_midway)
    assert run_extract(blender, source, tmp_path) == 1
    assert "simulated crash" in capsys.readouterr().err
    assert_failed_cleanly(tmp_path, "simulated crash")

    monkeypatch.setattr(cli, "run_blender_script", real)
    assert run_extract(blender, source, tmp_path) == 0  # and it recovers on the next run
    recovered = Workspace(tmp_path)
    assert recovered.manifest["stages"]["extraction"]["status"] == "completed"
    assert len(recovered.parts) == 4


def tamper(monkeypatch: pytest.MonkeyPatch, change) -> None:
    """Let the real extraction run, then change its output before it is checked."""
    real = cli.run_blender_script

    def run(blender_path, script, script_args, **options):
        completed = real(blender_path, script, script_args, **options)
        if script.name == "blender_extract.py":
            staging = Path(script_args[script_args.index("--output-dir") + 1])
            change(staging, staging / "extraction-result.json")
        return completed

    monkeypatch.setattr(cli, "run_blender_script", run)


def test_missing_part_file_fails_the_run(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tamper(monkeypatch, lambda staging, result: next(staging.glob("*.blend")).unlink())
    assert run_extract(blender, assets / "fixture.fbx", tmp_path) == 1
    assert_failed_cleanly(tmp_path, "part file was not written")


def test_lost_geometry_fails_the_run(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def drop_a_part(staging: Path, result: Path) -> None:
        data = read(result)
        data["parts"].pop()
        result.write_text(json.dumps(data), encoding="utf-8")

    tamper(monkeypatch, drop_a_part)
    assert run_extract(blender, assets / "fixture.fbx", tmp_path) == 1
    assert_failed_cleanly(tmp_path, "geometry was lost")


def test_duplicate_part_id_fails_the_run(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def duplicate(staging: Path, result: Path) -> None:
        data = read(result)
        data["parts"][1]["part_id"] = data["parts"][0]["part_id"]
        result.write_text(json.dumps(data), encoding="utf-8")

    tamper(monkeypatch, duplicate)
    assert run_extract(blender, assets / "fixture.fbx", tmp_path) == 1
    assert_failed_cleanly(tmp_path, "same part ID")


def test_source_changed_during_the_run_is_an_error(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    source = tmp_path / "in" / "fixture.fbx"
    source.parent.mkdir()
    shutil.copyfile(assets / "fixture.fbx", source)
    real = cli.run_blender_script

    def overwrite_source(blender_path, script, script_args, **options):
        completed = real(blender_path, script, script_args, **options)
        with source.open("ab") as handle:
            handle.write(b"\0")
        return completed

    monkeypatch.setattr(cli, "run_blender_script", overwrite_source)
    code = main(["inspect", str(source), "--output-root", str(tmp_path / "out"),
                 "--blender", blender])
    assert code == 1
    assert "source file changed" in capsys.readouterr().err
    workspace = next((tmp_path / "out").iterdir())
    assert not (workspace / "manifest.json").exists()  # nothing was published
