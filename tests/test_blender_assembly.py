"""`modularcharacter assemble` against a real Blender."""
from __future__ import annotations

import hashlib
import json
import shutil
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


def schema_errors(plan: dict) -> list[str]:
    schema = read(SCHEMAS / "assembly-plan.schema.json")
    return [error.message for error in Draft202012Validator(schema).iter_errors(plan)]


class Setup:
    def __init__(self, root: Path, blender: str, assets: Path, part_format: str = "glb") -> None:
        self.root, self.blender = root, blender
        config = root / "pipeline.yaml"
        config.write_text(RULES + f"  export_format: {part_format}\n", encoding="utf-8")
        self.workspaces = {}
        for name in ("fixture.fbx", "same_rig.fbx", "moved_bone.fbx"):
            assert main(["extract", str(assets / name), "--output-root", str(root),
                         "--blender", blender, "--config", str(config)]) == 0
            asset_id = "asset-" + hashlib.sha256((assets / name).read_bytes()).hexdigest()[:16]
            self.workspaces[name] = root / asset_id

    def body(self, name: str) -> str:
        workspace = self.workspaces[name]
        for entry in read(workspace / "character.json")["parts"]:
            if read(workspace / entry["record"])["extraction"]["object_name"] == "Body":
                return entry["part_id"]
        raise AssertionError(name)

    def plan(self, *names: str, target: str = "fixture.fbx") -> Path:
        args = ["plan", *(str(self.workspaces[name]) for name in names),
                "--target", str(self.workspaces[target]), "--output-root", str(self.root),
                "--allow-unknown-pose"]
        for name in names:
            args += ["--part", self.body(name)]
        main(args)
        plans = sorted((self.root / "assemblies").glob("*/assembly-plan.json"),
                       key=lambda path: path.stat().st_mtime)
        return plans[-1]

    def assemble(self, plan: Path, *extra: str) -> int:
        return main(["assemble", str(plan), "--output-root", str(self.root),
                     "--blender", self.blender, *extra])


@pytest.mark.parametrize("part_format, assembly_format", [
    ("fbx", "fbx"), ("fbx", "blend"), ("glb", "blend"), ("glb", "fbx"), ("blend", "glb"),
])
def test_assembly_carries_its_textures(
    blender: str, assets: Path, tmp_path: Path, part_format: str, assembly_format: str
) -> None:
    """An assembly is read after everything it was made from is gone."""
    config = tmp_path / "pipeline.yaml"
    config.write_text(
        f"extraction:\n  export_format: {part_format}\n  category_rules:\n"
        "    - {match: '*', category: body, applies_to: object}\n", encoding="utf-8")
    source = tmp_path / "in" / "humanoid_a_tex.blend"
    source.parent.mkdir()
    shutil.copyfile(assets / source.name, source)
    root = tmp_path / "out"
    assert main(["extract", str(source), "--output-root", str(root), "--blender", blender,
                 "--config", str(config)]) == 0
    [workspace] = [path for path in root.iterdir() if path.name.startswith("asset-")]
    [textured] = [entry["part_id"] for entry in read(workspace / "character.json")["parts"]
                  if read(workspace / entry["record"])["attributes"]["texture_refs"]]
    main(["plan", str(workspace), "--target", str(workspace), "--output-root", str(root),
          "--allow-unknown-pose",
          "--part", textured])
    [plan_path] = (root / "assemblies").glob("*/assembly-plan.json")
    assert main(["assemble", str(plan_path), "--output-root", str(root), "--blender", blender,
                 "--format", assembly_format]) == 0
    alone = tmp_path / "alone" / f"assembly.{assembly_format}"
    alone.parent.mkdir()
    shutil.copyfile(plan_path.parent / read(plan_path)["output"]["path"], alone)
    shutil.rmtree(source.parent)
    shutil.rmtree(workspace)

    assert main(["inspect", str(alone), "--output-root", str(tmp_path / "seen"),
                 "--blender", blender]) == 0
    [seen] = (tmp_path / "seen").glob("*/inspection.json")
    sizes = {image["name"]: image["size"] for image in read(seen)["images"]}
    assert sizes and all(size == [4, 4] for size in sizes.values()), sizes


@pytest.fixture(scope="module")
def setup(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Setup:
    return Setup(tmp_path_factory.mktemp("assembly"), blender, assets)


@pytest.fixture(scope="module")
def assembled(setup: Setup) -> tuple[Path, dict]:
    plan_path = setup.plan("fixture.fbx", "same_rig.fbx")
    assert setup.assemble(plan_path) == 0
    return plan_path, read(plan_path)


def test_parts_of_two_assets_are_assembled_on_one_skeleton(
    setup: Setup, assembled: tuple[Path, dict]
) -> None:
    plan_path, plan = assembled
    assert schema_errors(plan) == []
    assert plan["status"] == "assembled"
    output = plan_path.parent / plan["output"]["path"]
    assert output.name == plan["assembly_id"] + ".blend"
    assert hashlib.sha256(output.read_bytes()).hexdigest() == plan["output"]["sha256"]
    bodies = sorted([setup.body("fixture.fbx"), setup.body("same_rig.fbx")])
    assert plan["assembly"]["order"] == bodies
    assert [part["object_name"] for part in plan["assembly"]["parts"]] == bodies
    for part in plan["assembly"]["parts"]:
        assert part["weighted_vertex_count"] == part["vertex_count"] > 0
    assert plan["assembly"]["skeleton"]["bind_pose_fingerprint"] == (
        plan["target_bind_pose_fingerprint"])
    assert plan["validation"]["shared_skeleton"] == "passed"
    assert plan["validation"]["categories"] == "needs_review"  # two bodies
    assert plan["validation"]["category_findings"] == ["2 parts have the category body."]
    assert plan["validation"]["seams"] == "not_run"
    assert plan["validation"]["pose_profiles"] == "not_run"  # experimental override plan
    assert sorted(path.name for path in plan_path.parent.iterdir()) == sorted(
        ["assembly-plan.json", "logs", output.name, "seam-baseline.json"])
    seams = plan["assembly"]["seam_baseline"]      # where the parts' open edges were
    assert seams["parts"] == sorted(plan["assembly"]["order"]) and seams["sha256"] == (
        hashlib.sha256((plan_path.parent / seams["path"]).read_bytes()).hexdigest())
    log = plan_path.parent / plan["logs"]["assemble"]["path"]  # what Blender printed is kept
    assert plan["logs"]["assemble"]["sha256"] == hashlib.sha256(log.read_bytes()).hexdigest()
    assert log.read_text(encoding="utf-8").startswith("# blender_assemble.py, exit code 0\n")
    assert str(plan_path.parent) not in log.read_text(encoding="utf-8")  # no path of this machine


def test_assembled_file_holds_separate_meshes_on_the_target_skeleton(
    setup: Setup, assembled: tuple[Path, dict], tmp_path: Path
) -> None:
    """Inspect the output like any source asset: one rig, the target's fingerprints."""
    plan_path, plan = assembled
    output = plan_path.parent / plan["output"]["path"]
    assert main(["inspect", str(output), "--output-root", str(tmp_path),
                 "--blender", setup.blender]) == 0
    workspace = next(path for path in tmp_path.iterdir() if path.is_dir())
    report = read(workspace / "inspection.json")
    assert report["scene"]["armature_count"] == 1 and report["scene"]["mesh_count"] == 2
    meshes = {obj["name"]: obj for obj in report["objects"] if obj["type"] == "MESH"}
    assert set(meshes) == set(plan["assembly"]["order"])
    for mesh in meshes.values():
        assert mesh["mesh"]["armature_modifiers"] == ["Skeleton"]
        assert {"Root", "Tip"} <= set(mesh["mesh"]["vertex_groups"])
    sizes = sorted(round(mesh["dimensions_world"][0], 3) for mesh in meshes.values())
    assert sizes == [0.8, 1.0]  # both bodies, each at its own size
    profiles = read(workspace / "character.json")["skeleton_profiles"]
    assert [profile["skeleton_profile_id"] for profile in profiles] == [
        plan["target_skeleton_profile_id"]]
    assert report["actions"] == []


def test_rejected_plan_is_not_assembled(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    plan_path = setup.plan("moved_bone.fbx")
    assert read(plan_path)["status"] == "rejected"
    assert setup.assemble(plan_path) == 2
    assert "only a planned assembly" in capsys.readouterr().err
    assert read(plan_path)["status"] == "rejected"
    assert [path.name for path in plan_path.parent.iterdir()] == ["assembly-plan.json"]


def test_edited_plan_cannot_smuggle_in_another_skeleton(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    """A plan forced to "planned" by hand still fails: the part file itself is checked."""
    plan_path = setup.plan("moved_bone.fbx")
    plan = read(plan_path)
    plan["status"] = "planned"
    for entry in plan["parts"]:
        entry.update(accepted=True, reason_codes=[], reasons=[])
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    assert setup.assemble(plan_path) == 1
    assert "bind pose differs" in capsys.readouterr().err
    failed = read(plan_path)
    assert failed["status"] == "failed" and "bind pose differs" in failed["error"]
    assert failed["output"] is None and schema_errors(failed) == []
    # Nothing of the assembly is kept, except what Blender said while it failed.
    assert sorted(path.name for path in plan_path.parent.iterdir()) == [
        "assembly-plan.json", "logs"]
    log = plan_path.parent / failed["logs"]["assemble"]["path"]
    assert "bind pose differs" in log.read_text(encoding="utf-8")
    assert "logs/assemble.log" in failed["error"]


def test_changed_part_file_stops_before_blender(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    local = Setup(tmp_path, blender, assets)
    plan_path = local.plan("fixture.fbx")
    workspace = local.workspaces["fixture.fbx"]
    part_file = workspace / "parts" / f"{local.body('fixture.fbx')}.glb"
    part_file.write_bytes(part_file.read_bytes() + b"\0")
    assert local.assemble(plan_path) == 2
    assert "changed since the plan was made" in capsys.readouterr().err
    assert read(plan_path)["status"] == "planned"


def test_failure_then_success_and_other_formats(
    blender: str, assets: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = Setup(tmp_path, blender, assets, part_format="fbx")
    plan_path = local.plan("fixture.fbx", "same_rig.fbx")
    real = cli.run_blender_script

    def crash(*args, **options):
        raise BlenderRunError("simulated crash")

    monkeypatch.setattr(cli, "run_blender_script", crash)
    assert local.assemble(plan_path) == 1
    assert read(plan_path)["status"] == "failed"
    assert [path.name for path in plan_path.parent.iterdir()] == ["assembly-plan.json"]

    monkeypatch.setattr(cli, "run_blender_script", real)
    for export_format in ("fbx", "blend"):
        assert local.assemble(plan_path, "--format", export_format) == 0
        plan = read(plan_path)
        assert plan["status"] == "assembled" and "error" not in plan
        assert plan["output"]["format"] == export_format
        assert sorted(path.suffix for path in plan_path.parent.iterdir()) == sorted(
            ["", ".json", ".json", "." + export_format])  # "" is the logs folder
        assert schema_errors(plan) == []


def test_blend_part_files_can_be_assembled(blender: str, assets: Path, tmp_path: Path) -> None:
    local = Setup(tmp_path, blender, assets, part_format="blend")
    plan_path = local.plan("fixture.fbx", "same_rig.fbx")
    assert local.assemble(plan_path) == 0
    assert len(read(plan_path)["assembly"]["parts"]) == 2
