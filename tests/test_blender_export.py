"""`modularcharacter export` against a real Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter import cli
from modularcharacter.adapters.blender.runner import BlenderRunError
from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RULES = "extraction:\n  category_rules:\n    - {match: body, category: body, applies_to: object}\n"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Setup:
    def __init__(self, root: Path, blender: str, assets: Path) -> None:
        self.root, self.blender = root, blender
        config = root / "pipeline.yaml"
        config.write_text(RULES, encoding="utf-8")
        self.workspaces = {}
        for name in ("humanoid_a", "humanoid_a_outfit"):
            source = assets / f"{name}.fbx"
            assert main(["extract", str(source), "--output-root", str(root),
                         "--blender", blender, "--config", str(config)]) == 0
            self.workspaces[name] = root / ("asset-" + sha256(source)[:16])

    def plan(self, label: str, *names: str, validate: bool = True) -> Path:
        plan_path = self.root / "plans" / label / "assembly-plan.json"
        assert main(["plan", *(str(self.workspaces[name]) for name in names),
                     "--target", str(self.workspaces[names[0]]),
                     "--output", str(plan_path)]) == 0
        assert main(["assemble", str(plan_path), "--output-root", str(self.root),
                     "--blender", self.blender]) == 0
        if validate:
            main(["validate", str(plan_path), "--blender", self.blender])
        return plan_path

    def export(self, plan_path: Path, *extra: str) -> int:
        return main(["export", str(plan_path), "--blender", self.blender, *extra])


@pytest.fixture(scope="module")
def setup(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Setup:
    return Setup(tmp_path_factory.mktemp("export"), blender, assets)


@pytest.fixture(scope="module")
def exported(setup: Setup) -> tuple[Path, dict]:
    plan_path = setup.plan("hero", "humanoid_a")
    assert read(plan_path)["status"] == "validated"
    assert setup.export(plan_path, "--name", "Hero") == 0
    return plan_path, read(plan_path.parent / "export" / "export.json")


def test_export_writes_fbx_per_part_a_combined_fbx_and_a_review_glb(
    exported: tuple[Path, dict]
) -> None:
    plan_path, manifest = exported
    assert errors("export-manifest.schema.json", manifest) == []
    directory = plan_path.parent / "export"
    assert sorted(path.name for path in directory.iterdir()) == [
        "Hero_review.glb", "SK_Hero.fbx", "SK_Hero_Body01.fbx", "export.json"]
    assert manifest["validated"] is True and manifest["validation_result"] == "passed"
    assert manifest["warnings"] == [] and manifest["experimental_override"] is False
    assert manifest["combined"] == {"file": "SK_Hero.fbx",
                                    "sha256": sha256(directory / "SK_Hero.fbx")}
    assert manifest["review"]["sha256"] == sha256(directory / "Hero_review.glb")
    part = manifest["parts"][0]
    assert part["mesh_name"] == "SK_Hero_Body01" and part["category"] == "body"
    assert part["sha256"] == sha256(directory / part["file"])
    assert part["pose_profile_id"].startswith("pose-") and part["materials"] == ["Skin"]

    plan = read(plan_path)
    assert errors("assembly-plan.schema.json", plan) == []
    assert plan["status"] == "validated"
    assert plan["export"]["manifest"] == "export/export.json" and plan["export"]["validated"]
    assert manifest["skeleton"]["skeleton_profile_id"] == plan["target_skeleton_profile_id"]
    assert manifest["skeleton"]["bind_pose_fingerprint"] == plan["target_bind_pose_fingerprint"]
    assert manifest["source"]["sha256"] == plan["output"]["sha256"]


def test_exported_part_fbx_holds_the_named_mesh_on_the_target_skeleton(
    setup: Setup, exported: tuple[Path, dict], tmp_path: Path
) -> None:
    plan_path, manifest = exported
    part_file = plan_path.parent / "export" / "SK_Hero_Body01.fbx"
    assert main(["inspect", str(part_file), "--output-root", str(tmp_path),
                 "--blender", setup.blender]) == 0
    workspace = next(path for path in tmp_path.iterdir() if path.is_dir())
    report = read(workspace / "inspection.json")
    assert [obj["name"] for obj in report["objects"] if obj["type"] == "ARMATURE"] == ["Armature"]
    meshes = [obj for obj in report["objects"] if obj["type"] == "MESH"]
    assert [mesh["name"] for mesh in meshes] == ["SK_Hero_Body01"]
    assert meshes[0]["mesh"]["weighted_vertex_count"] == meshes[0]["mesh"]["vertex_count"]
    assert len(meshes[0]["mesh"]["vertex_groups"]) == 19  # every bone influence survived
    assert report["actions"] == []
    profiles = read(workspace / "character.json")["skeleton_profiles"]
    assert [p["skeleton_profile_id"] for p in profiles] == [
        manifest["skeleton"]["skeleton_profile_id"]]


def test_unvalidated_plan_is_refused_unless_explicitly_allowed(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    plan_path = setup.plan("two-bodies", "humanoid_a", "humanoid_a_outfit")
    assert read(plan_path)["status"] == "assembled"  # two bodies need review
    assert setup.export(plan_path, "--name", "Pair") == 2
    assert "is not validated" in capsys.readouterr().err
    assert not (plan_path.parent / "export").exists() and "export" not in read(plan_path)

    assert setup.export(plan_path, "--name", "Pair", "--allow-unvalidated") == 0
    assert "NOT VALIDATED" in capsys.readouterr().out
    manifest = read(plan_path.parent / "export" / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    assert manifest["validated"] is False and manifest["validation_result"] == "needs_review"
    assert "Not a production export." in manifest["warnings"][0]
    assert [part["mesh_name"] for part in manifest["parts"]] == [
        "SK_Pair_Body01", "SK_Pair_Body02"]
    assert {part["source_asset_id"] for part in manifest["parts"]} == {
        workspace.name for workspace in setup.workspaces.values()}
    assert read(plan_path)["export"]["validated"] is False


def test_default_name_and_bad_names(setup: Setup, capsys: pytest.CaptureFixture) -> None:
    plan_path = setup.plan("naming", "humanoid_a")
    assert setup.export(plan_path, "--name", "my hero") == 2
    assert "Invalid character name" in capsys.readouterr().err
    assert setup.export(plan_path) == 0
    manifest = read(plan_path.parent / "export" / "export.json")
    assert manifest["name"] == "Character_" + read(plan_path)["assembly_id"][-8:]


def test_failed_export_keeps_nothing_and_reassembly_drops_the_export(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan_path = setup.plan("failing", "humanoid_a")
    assert setup.export(plan_path, "--name", "First") == 0
    real = cli.run_blender_script

    def crash(blender_path, script, script_args, **options):
        if script.name == "blender_export.py":
            raise BlenderRunError("simulated crash")
        return real(blender_path, script, script_args, **options)

    monkeypatch.setattr(cli, "run_blender_script", crash)
    assert setup.export(plan_path, "--name", "Second") == 1
    assert "export" not in read(plan_path)  # the earlier export is gone, not left to mislead
    assert sorted(path.suffix for path in plan_path.parent.iterdir()) == [".glb", ".json"]

    monkeypatch.setattr(cli, "run_blender_script", real)
    assert setup.export(plan_path, "--name", "Third") == 0
    assert main(["assemble", str(plan_path), "--output-root", str(setup.root),
                 "--blender", setup.blender]) == 0
    assert "export" not in read(plan_path) and not (plan_path.parent / "export").exists()
