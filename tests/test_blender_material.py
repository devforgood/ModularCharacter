"""End-to-end tests for the Blender material refinement stage."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = ROOT / "tests" / "blender" / "make_material_fixture.py"


def run_blender(blender: str, output: Path, *more: str) -> None:
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(MAKE_FIXTURE),
         "--", str(output), *more], capture_output=True, text=True, timeout=300, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_errors(manifest: dict) -> list[str]:
    schema = read(ROOT / "schemas" / "material-manifest.schema.json")
    return [error.message for error in Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER).iter_errors(manifest)]


@pytest.fixture(scope="module")
def outfit(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A skinned mesh with two leather materials, a fabric one and an unknown one."""
    directory = tmp_path_factory.mktemp("material_fixture")
    run_blender(blender, directory / "leather.blend", str(directory / "outfit.blend"))
    return directory / "outfit.blend"


def workspace_of(root: Path, source: Path) -> Path:
    return root / ("asset-" + digest(source)[:16]) / "materials"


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


def test_inventory_says_what_drives_each_input_and_what_is_missing(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    assert main(["material", "inspect", str(outfit), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    workspace = workspace_of(tmp_path, outfit)
    materials = {item["name"]: item for item in read(workspace / "inventory.json")["materials"]}
    assert {name: item["material_type"] for name, item in materials.items()} == {
        "Leather_Coat": "leather", "Leather_Strap": "leather", "Linen_Shirt": "fabric",
        "Material.001": "unknown"}
    coat, strap = materials["Leather_Coat"], materials["Leather_Strap"]
    assert coat["connections"]["Roughness"] == {"linked": False, "images": [], "nodes": []}
    assert coat["connections"]["Normal"]["images"] == ["coat_normal"]
    assert coat["connections"]["Normal"]["nodes"] == ["BUMP", "NORMAL_MAP", "TEX_IMAGE"]
    assert strap["connections"]["Roughness"]["images"] == ["strap_roughness"]
    assert [entry["polygon_count"] for entry in coat["assignments"]] == [2]
    assert coat["problems"] == [] and strap["problems"] == []
    assert any("has no image" in problem for problem in materials["Material.001"]["problems"])
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["operation"] == "inspect" and manifest["materials"] == []
    assert manifest["files"] == {"inventory.json": digest(workspace / "inventory.json")}


def test_refinement_changes_one_material_and_keeps_everything_else(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    before = digest(outfit)
    assert main(["material", "refine", str(outfit), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    assert "Material refine: completed" in capsys.readouterr().out
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "completed" and manifest["review_required"] is False
    assert manifest["profile_id"] == "worn_leather" and manifest["profile_version"] == "1.1"
    assert manifest["preservation"]["status"] == "passed"
    assert manifest["preservation"]["checks"] == {
        "geometry": "passed", "uvs": "passed", "material_assignments": "passed",
        "skin_weights": "passed", "armatures": "passed"}
    assert manifest["files"] == {name: digest(workspace / name)
                                 for name in ("refined.json", "refined.blend")}
    assert digest(outfit) == before

    assert [entry["source_material"] for entry in manifest["materials"]] == ["Leather_Coat"]
    entry = manifest["materials"][0]
    assert entry["refined_material"] == "Leather_Coat_refined_worn_leather"
    assert entry["classification_confidence"] == 0.75
    assert entry["changes"]["roughness"] == {"before": pytest.approx(0.2),
                                             "after": pytest.approx(0.68)}
    assert entry["changes"]["coat_weight"] == {"before": 0.5, "after": 0.0}
    assert entry["changes"]["normal_strength"] == {"before": 1.0, "after": 0.25}
    assert entry["changes"]["bump_strength"] == {"before": 1.0, "after": 0.12}
    assert entry["skipped"] == {}

    # The refined file, inspected as an asset of its own, says the same.
    refined = workspace / "refined.blend"
    assert main(["material", "inspect", str(refined), "--output-root", str(tmp_path / "again"),
                 "--blender", blender]) == 0
    again = {item["name"]: item for item in read(
        workspace_of(tmp_path / "again", refined) / "inventory.json")["materials"]}
    assert main(["material", "inspect", str(outfit), "--output-root", str(tmp_path / "source"),
                 "--blender", blender]) == 0
    source = {item["name"]: item for item in read(
        workspace_of(tmp_path / "source", outfit) / "inventory.json")["materials"]}
    new = again["Leather_Coat_refined_worn_leather"]
    assert new["principled"]["roughness"] == pytest.approx(0.68)
    assert new["principled"]["metallic"] == 0.0
    assert new["assignments"] == source["Leather_Coat"]["assignments"]
    assert new["connections"] == source["Leather_Coat"]["connections"]
    assert again["Leather_Coat"]["assignments"] == []  # the source material, kept and unused
    assert again["Leather_Coat"]["principled"] == source["Leather_Coat"]["principled"]
    for name in ("Leather_Strap", "Linen_Shirt", "Material.001"):
        assert again[name]["principled"] == source[name]["principled"]
        assert again[name]["assignments"] == source[name]["assignments"]


def test_all_materials_means_every_material_of_the_profile_type_only(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    assert main(["material", "refine", str(outfit), "--all-materials",
                 "--output-root", str(tmp_path), "--blender", blender]) == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert [entry["source_material"] for entry in manifest["materials"]] == [
        "Leather_Coat", "Leather_Strap"]
    strap = manifest["materials"][1]
    # A number behind a texture does nothing, so it is not reported as a change.
    assert "roughness" not in strap["changes"] and "metallic" in strap["changes"]
    assert strap["skipped"]["roughness"] == "Roughness is driven by a texture or node"
    assert "Leather_Strap: roughness not set" in capsys.readouterr().out
    assert any("Leather_Strap: roughness not set" in warning for warning in manifest["warnings"])
    assert manifest["preservation"]["status"] == "passed"


def test_nothing_to_refine_needs_review_and_writes_no_file(
    blender: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = tmp_path / "shirt.blend"
    run_blender(blender, tmp_path / "leather.blend", str(source), "plain")
    assert main(["material", "refine", str(source), "--output-root", str(tmp_path / "out"),
                 "--blender", blender]) == 1
    printed = capsys.readouterr().out
    assert "No material is classified as leather" in printed and "--material" in printed
    workspace = workspace_of(tmp_path / "out", source)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "needs_review" and manifest["review_required"] is True
    assert manifest["output"] is None and manifest["materials"] == []
    assert not (workspace / "refined.blend").exists()


def test_bad_input_is_refused_before_blender_runs(tmp_path: Path, blender: str,
                                                  capsys: pytest.CaptureFixture) -> None:
    source = tmp_path / "asset.blend"
    source.write_bytes(b"placeholder")
    common = ["--output-root", str(tmp_path / "out"), "--blender", blender]
    assert main(["material", "inspect", str(tmp_path / "nothing.fbx"), *common]) == 2
    assert main(["material", "refine", str(source), "--profile", "made_up", *common]) == 2
    assert "Material profile not found" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    # A file Blender cannot read is a failed run, not bad input.
    assert main(["material", "refine", str(source), *common]) == 1
    assert "Material refine failed" in capsys.readouterr().err


def test_a_named_material_is_refined_whatever_it_is_called(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "refine", str(outfit), "--material", "Material.001", *common]) == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert [(entry["source_material"], entry["classification_method"],
             entry["classification_confidence"]) for entry in manifest["materials"]] == [
        ("Material.001", "user", 1.0)]
    assert manifest["materials"][0]["changes"]["roughness"]["before"] == pytest.approx(0.1)
    capsys.readouterr()
    assert main(["material", "refine", str(outfit), "--material", "Nothing", *common]) == 1
    assert "No material named Nothing. The asset has: Leather_Coat" in capsys.readouterr().err
    assert not (workspace_of(tmp_path, outfit) / "refined.blend").exists()
