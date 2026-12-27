"""`modularcharacter parameters` on parts extracted by a real Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
CONFIG = """extraction:
  category_rules:
    - {match: body, category: body, applies_to: object}
    - {match: sleeve, category: clothing, applies_to: object}
customization:
  shape_key_rules:
    - {match: wide, parameter: shoulder_width}
    - {match: tall, parameter: height}
    - {match: "jaw*", parameter: jaw_length}
"""


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def extract(blender: str, source: Path, root: Path, *extra: str) -> tuple[Path, Path]:
    config = root / "pipeline.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    assert main(["extract", str(source), "--output-root", str(root), "--blender", blender,
                 "--config", str(config), *extra]) == 0
    return root / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16]), config


def records(workspace: Path) -> dict:
    found = {}
    for path in (workspace / "parts").glob("*.json"):
        record = read(path)
        made = record["extraction"]
        found[made["object_name"] + ("." + made["material_name"]
                                     if made["material_name"] else "")] = record
    return found


def test_parts_record_what_their_shape_keys_do(blender: str, assets: Path,
                                               tmp_path: Path) -> None:
    workspace, _config = extract(blender, assets / "humanoid_a_morph.fbx", tmp_path)
    parts = records(workspace)
    assert all(errors("part.schema.json", record) == [] for record in parts.values())
    assert parts["Body"]["schema_version"] == "1.3"
    assert parts["Body"]["attributes"]["shape_key_details"] == [
        {"name": "Wide", "value": 0.0, "moved_vertices": 4, "max_offset": 0.05},
        {"name": "Tall", "value": 0.5, "moved_vertices": 4, "max_offset": 0.16}]
    sleeve = parts["Sleeve"]["attributes"]["shape_key_details"]
    assert [(key["name"], key["max_offset"]) for key in sleeve] == [("Bulge", 0.05),
                                                                    ("Long", 0.03)]


def test_parameters_maps_shape_keys_and_records_the_profile(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = assets / "humanoid_a_morph.fbx"
    workspace, config = extract(blender, source, tmp_path)
    capsys.readouterr()
    assert main(["parameters", str(workspace), "--config", str(config)]) == 0
    printed = capsys.readouterr().out
    assert "passed, 2 of 13 catalog parameters supported, 2 asset parameters." in printed
    assert "'jaw*' matched no shape key" in printed and "is at 0.5 in the source" in printed

    profile = read(workspace / "deformation-profile.json")
    assert errors("deformation-profile.schema.json", profile) == []
    parts = records(workspace)
    assert profile["asset_id"] == workspace.name and profile["status"] == "passed"
    supported = {p["parameter_id"]: p for p in profile["parameters"]
                 if p["status"] == "supported"}
    assert sorted(supported) == ["height", "shoulder_width"]
    binding = supported["shoulder_width"]["bindings"][0]
    assert binding["part_id"] == parts["Body"]["part_id"] and binding["shape_key"] == "Wide"
    assert binding["max_offset"] == 0.05 and supported["height"]["range"] == [0.0, 1.0]
    assert [p["name"] for p in profile["asset_parameters"]] == ["Bulge", "Long"]
    assert {entry["part_id"]: entry["file_sha256"] for entry in profile["parts"]} == {
        record["part_id"]: record["file"]["sha256"] for record in parts.values()}

    manifest = read(workspace / "manifest.json")
    assert errors("manifest.schema.json", manifest) == []
    stage = manifest["stages"]["deformation"]
    assert stage["status"] == "completed" and stage["result"] == "passed"
    assert stage["deformation_profile_id"] == profile["deformation_profile_id"]
    assert manifest["files"]["deformation-profile.json"] == hashlib.sha256(
        (workspace / "deformation-profile.json").read_bytes()).hexdigest()
    assert sorted(manifest["files"]) == sorted(
        path.relative_to(workspace).as_posix() for path in workspace.rglob("*")
        if path.is_file() and path.name != "manifest.json")

    # Running it again gives the same profile; extracting again withdraws it.
    assert main(["parameters", str(workspace), "--config", str(config)]) == 0
    assert read(workspace / "deformation-profile.json")["deformation_profile_id"] == \
        profile["deformation_profile_id"]
    extract(blender, source, tmp_path)
    assert not (workspace / "deformation-profile.json").exists()
    manifest = read(workspace / "manifest.json")
    assert "deformation" not in manifest["stages"]
    assert "deformation-profile.json" not in manifest["files"]


def test_material_regions_without_effect_are_ignored(blender: str, assets: Path,
                                                     tmp_path: Path) -> None:
    workspace, config = extract(blender, assets / "humanoid_a_morph.fbx", tmp_path,
                                "--mode", "materials")
    assert main(["parameters", str(workspace), "--config", str(config)]) == 0
    profile = read(workspace / "deformation-profile.json")
    parts = records(workspace)
    assert profile["ignored"] == [{"part_id": parts["Body.Trim"]["part_id"],
                                   "shape_key": "Wide", "reason": "no_effect"}]
    by_id = {p["parameter_id"]: p for p in profile["parameters"]}
    assert [b["part_id"] for b in by_id["shoulder_width"]["bindings"]] == [
        parts["Body.Skin"]["part_id"]]
    assert sorted(b["part_id"] for b in by_id["height"]["bindings"]) == sorted(
        [parts["Body.Skin"]["part_id"], parts["Body.Trim"]["part_id"]])


def test_bad_input_is_refused(blender: str, assets: Path, tmp_path: Path,
                              capsys: pytest.CaptureFixture) -> None:
    assert main(["parameters", str(tmp_path)]) == 2
    assert "Not a job workspace" in capsys.readouterr().err
    workspace, _config = extract(blender, assets / "humanoid_a.fbx", tmp_path)
    bad = tmp_path / "bad.yaml"
    bad.write_text("customization:\n  shape_key_rules:\n"
                   "    - {match: tall, parameter: tail_length}\n", encoding="utf-8")
    assert main(["parameters", str(workspace), "--config", str(bad)]) == 2
    assert "not in catalog" in capsys.readouterr().err
    assert not (workspace / "deformation-profile.json").exists()

    # An asset with no shape keys gets a profile that says so.
    assert main(["parameters", str(workspace)]) == 0
    assert read(workspace / "deformation-profile.json")["status"] == "not_applicable"
    part_file = next((workspace / "parts").glob("*.blend"))
    part_file.write_bytes(part_file.read_bytes() + b" ")
    assert main(["parameters", str(workspace)]) == 2
    assert "missing or changed" in capsys.readouterr().err


def test_export_carries_the_parameters_by_exported_mesh(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    workspace, config = extract(blender, assets / "humanoid_a_morph.fbx", tmp_path)
    plan_path = tmp_path / "plan" / "assembly-plan.json"
    root = ["--output-root", str(tmp_path)]
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 0
    assert main(["assemble", str(plan_path), *root, "--blender", blender]) == 0
    assert main(["validate", str(plan_path), "--blender", blender]) == 0

    # Without a deformation profile the export says nothing about parameters.
    assert main(["export", str(plan_path), *root, "--blender", blender, "--name", "Hero"]) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    assert manifest["schema_version"] == "1.12" and manifest["customization"] is None

    assert main(["parameters", str(workspace), "--config", str(config)]) == 0
    capsys.readouterr()
    assert main(["export", str(plan_path), *root, "--blender", blender, "--name", "Hero"]) == 0
    assert "Customization passed: 2 catalog parameters, 2 asset parameters." in \
        capsys.readouterr().out
    manifest = read(plan_path.parent / "export" / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    custom = manifest["customization"]
    profile = read(workspace / "deformation-profile.json")
    assert custom["status"] == "passed" and custom["catalog"] == profile["catalog"]
    assert custom["source_profiles"] == [{
        "asset_id": workspace.name, "status": "passed",
        "deformation_profile_id": profile["deformation_profile_id"]}]
    assert custom["assets_without_profile"] == []
    supported = {p["parameter_id"]: p["bindings"] for p in custom["parameters"]
                 if p["status"] == "supported"}
    assert sorted(supported) == ["height", "shoulder_width"]
    binding = supported["shoulder_width"][0]
    assert (binding["mesh_name"], binding["file"], binding["morph_target"]) == (
        "SK_Hero_Body01", "SK_Hero_Body01.fbx", "Wide")
    assert [(p["name"], p["bindings"][0]["mesh_name"]) for p in custom["asset_parameters"]] == [
        ("Bulge", "SK_Hero_Clothing01"), ("Long", "SK_Hero_Clothing01")]
    assert all("more than 8 bones" in warning for warning in manifest["warnings"])

    # The same profile is found through --workspace when it is not under output_root.
    elsewhere = ["--output-root", str(tmp_path / "nowhere"), "--workspace", str(workspace)]
    assert main(["export", str(plan_path), *elsewhere, "--blender", blender,
                 "--name", "Hero"]) == 0
    assert read(plan_path.parent / "export" / "export.json")["customization"] == custom


BAND = """extraction:
  category_rules:
    - {match: body, category: body, applies_to: object}
    - {match: band, category: clothing, applies_to: object}
"""


def test_bone_parameters_are_generated_measured_and_exported(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = assets / "humanoid_a_band.fbx"
    config = tmp_path / "pipeline.yaml"
    config.write_text(BAND, encoding="utf-8")
    root = ["--output-root", str(tmp_path)]
    assert main(["extract", str(source), *root, "--blender", blender,
                 "--config", str(config)]) == 0
    workspace = tmp_path / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    parts = records(workspace)
    capsys.readouterr()
    assert main(["parameters", str(workspace), "--blender", blender,
                 "--bone-parameters"]) == 0
    assert "needs_review, 2 of 13 catalog parameters supported" in capsys.readouterr().out
    profile = read(workspace / "deformation-profile.json")
    assert errors("deformation-profile.schema.json", profile) == []
    assert profile["status"] == "needs_review" and profile["rejected"] == []
    assert profile["generated"]["parameters"] == ["hip_width", "shoulder_width"]
    by_id = {p["parameter_id"]: p for p in profile["parameters"]}
    skeleton_id = parts["Body"]["rig"]["skeleton_profile_id"]
    shoulders = by_id["shoulder_width"]
    # Shoulders are 0.18 from the centre line; 15% of that at value 1.
    assert [(b["joint"], b["offset"], b["skeleton_profile_id"]) for b in shoulders["bindings"]] \
        == [("left_shoulder", [0.027, 0.0, 0.0], skeleton_id),
            ("right_shoulder", [-0.027, 0.0, 0.0], skeleton_id)]
    check = shoulders["generated_check"]
    assert check["result"] == "passed" and check["joint_error"] <= 1e-5
    assert check["parts_measured"] == sorted(p["part_id"] for p in parts.values())
    # The band is 0.2 wide and half of it follows the arm. The worst change is at
    # value -1, where a 0.2 edge shrinks to 0.173.
    assert check["affected_parts"] == [parts["Band"]["part_id"]]
    assert check["max_edge_stretch"] == pytest.approx(0.2 / 0.173, abs=1e-3)
    assert [b["offset"][0] for b in by_id["hip_width"]["bindings"]] == [0.015, -0.015]
    assert by_id["hip_width"]["generated_check"]["affected_parts"] == []
    assert not list(workspace.glob(".bone-parameters-*"))
    assert errors("manifest.schema.json", read(workspace / "manifest.json")) == []

    # A tighter limit rejects the parameter that stretches the band.
    tight = tmp_path / "tight.yaml"
    tight.write_text(BAND + "customization:\n  bone_parameters:\n    enabled: true\n"
                     "    max_edge_stretch: 1.1\n    accept_generated: true\n", encoding="utf-8")
    assert main(["parameters", str(workspace), "--blender", blender,
                 "--config", str(tight)]) == 0
    assert "'shoulder_width' was rejected: an edge changes length" in capsys.readouterr().out
    profile = read(workspace / "deformation-profile.json")
    assert errors("deformation-profile.schema.json", profile) == []
    assert profile["status"] == "passed"  # what is left was accepted
    assert [r["parameter_id"] for r in profile["rejected"]] == ["shoulder_width"]
    assert profile["generated"]["parameters"] == ["hip_width"]

    # Unreviewed generated parameters travel into the export with a warning.
    assert main(["parameters", str(workspace), "--blender", blender,
                 "--bone-parameters"]) == 0
    plan_path = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path)]) == 0
    assert main(["assemble", str(plan_path), *root, "--blender", blender]) == 0
    # The band cuts into the body, so this assembly does not validate; that is not
    # what is tested here.
    assert main(["export", str(plan_path), *root, "--blender", blender, "--name", "Hero",
                 "--allow-unvalidated"]) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    custom = manifest["customization"]
    assert custom["status"] == "needs_review"
    assert any("generated parameter was not reviewed" in w for w in manifest["warnings"])
    exported = {p["parameter_id"]: p["bindings"] for p in custom["parameters"]
                if p["status"] == "supported"}
    assert sorted(exported) == ["hip_width", "shoulder_width"]
    assert exported["shoulder_width"] == shoulders["bindings"]
    assert manifest["skeleton"]["skeleton_profile_id"] == skeleton_id


def test_bone_parameters_need_a_humanoid(blender: str, assets: Path, tmp_path: Path,
                                         capsys: pytest.CaptureFixture) -> None:
    source = assets / "fixture.fbx"
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    workspace = tmp_path / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    capsys.readouterr()
    assert main(["parameters", str(workspace), "--blender", blender,
                 "--bone-parameters"]) == 0
    assert "No bone-driven parameters were generated" in capsys.readouterr().out
    profile = read(workspace / "deformation-profile.json")
    assert errors("deformation-profile.schema.json", profile) == []
    assert profile["generated"]["parameters"] == [] and profile["status"] == "passed"
    assert all(p["generated_check"] is None for p in profile["parameters"])
