"""An approved body candidate in the exported character, from file to FBX."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from body_region_cases import geometry
from jsonschema import Draft202012Validator

from modularcharacter import cli, review_cli
from modularcharacter.core.body_reconstruction import assess_candidate_region

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n")

WRITE_MESHES = """
import sys
import bpy
part, source, candidate, subdivided = sys.argv[sys.argv.index("--") + 1:]
with bpy.data.libraries.load(part) as (found, wanted):
    wanted.objects = list(found.objects)
for obj in wanted.objects:
    bpy.context.scene.collection.objects.link(obj)
bpy.context.view_layer.update()
[body] = [obj for obj in wanted.objects if obj.type == "MESH"]
world = body.matrix_world.copy()
mesh = body.data.copy()
mesh.transform(world)
loose = bpy.data.objects.new("Loose", mesh)
bpy.context.scene.collection.objects.link(loose)
def write(path):
    bpy.ops.object.select_all(action="DESELECT")
    loose.select_set(True)
    bpy.ops.wm.obj_export(filepath=path, export_selected_objects=True, export_materials=False)
write(source)
top = max(vertex.co.z for vertex in mesh.vertices)
for vertex in mesh.vertices:
    if vertex.co.z > top - 1e-4:
        vertex.co.z += 0.02
write(candidate)
import bmesh
grown = bmesh.new()
grown.from_mesh(mesh)
bmesh.ops.subdivide_edges(grown, edges=grown.edges[:], cuts=1)
grown.to_mesh(mesh)
write(subdivided)
"""

MEASURE = """
import json, sys
import bpy
out, *files = sys.argv[sys.argv.index("--") + 1:]
found = []
for path in files:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        bpy.ops.wm.open_mainfile(filepath=path)
    [mesh] = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    heights = [(mesh.matrix_world @ vertex.co).z for vertex in mesh.data.vertices]
    found.append({"low": min(heights), "high": max(heights), "groups": sorted(
        {mesh.vertex_groups[g.group].name for v in mesh.data.vertices for g in v.groups if g.weight > 0}),
        "uvs": len(mesh.data.uv_layers), "materials": len(mesh.data.materials)})
open(out, "w").write(json.dumps(found))
"""


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def in_blender(blender: str, folder: Path, code: str, *args: object) -> None:
    script = folder / "script.py"
    script.write_text(code, encoding="utf-8")
    ran = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1",
         "--python", str(script), "--", *map(str, args)],
        capture_output=True, text=True, timeout=300, check=False)
    assert ran.returncode == 0, ran.stdout + ran.stderr


def binding(folder: Path, asset_id: str, source: Path, candidate: Path) -> Path:
    folder.mkdir()
    topology = folder / "topology.json"
    topology.write_text("{}", encoding="utf-8")
    region = {"region_id": "chest", "status": "complete", "expected_area": 1.0,
              "geometry_validation": geometry("needs_review", "boundary_gap")}
    region["candidate_assessment"] = assess_candidate_region(
        region, digest(candidate), observed_area=1.0, confidence=1.0,
        evidence=[{"kind": "surface_correspondence", "source": "synthetic-test"}])
    report = folder / "report.json"
    cli.write_json(report, {"schema_version": "1.1", "regions": [region],
                            "source": {"asset_id": asset_id, "sha256": digest(source)}})
    path = folder / "binding.json"
    cli.write_json(path, {
        "workspace": str(folder / "approvals"), "report": str(report),
        "artifacts": {"report": str(report), "source_mesh": str(source),
                      "candidate_mesh": str(candidate), "topology": str(topology)}})
    return path


def test_an_approved_candidate_moves_the_exported_body_and_nothing_else(
        blender: str, assets: Path, tmp_path: Path) -> None:
    asset = assets / "humanoid_a.fbx"
    config = tmp_path / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")

    def run(*more: str) -> tuple[int, dict]:
        before = set((tmp_path / "runs").glob("*")) if (tmp_path / "runs").is_dir() else set()
        code = cli.main(["run", str(asset), "--output-root", str(tmp_path), "--blender",
                         blender, "--config", str(config), "--name", "Hero", *more])
        folders = set((tmp_path / "runs").glob("*"))
        [made] = (folders - before) or [folder for folder in folders if folder == last[0]]
        last[0] = made
        return code, read(made / "run-report.json")

    last: list = [None]
    code, plain = run()
    assert code == 0
    before = (tmp_path / plain["plan"]).parent
    assert read(before / "export" / "export.json")["body_candidate"] is None

    [part] = (tmp_path / plain["workspaces"][0] / "parts").glob("*.blend")
    source, candidate, subdivided = (tmp_path / f"{name}.obj" for name in (
        "source", "candidate", "subdivided"))
    in_blender(blender, tmp_path, WRITE_MESHES, part, source, candidate, subdivided)
    asset_id = "asset-" + digest(asset)[:16]

    bound = f"--body-reconstruction={binding(tmp_path / 'evidence', asset_id, source, candidate)}"
    code, waiting = run(bound)
    assert code == 1 and (waiting["status"], waiting["stopped_at"]) == ("needs_review", "export")
    assembled = next(entry for entry in waiting["stages"] if entry["stage"] == "assemble")
    assert any("4 of 8 vertices moved, up to 0.02 units" in text
               for text in assembled["findings"]), assembled["findings"]
    folder = (tmp_path / waiting["plan"]).parent
    assert folder != before and not (folder / "export").exists()
    [request] = review_cli.list_reviews(last[0])["requests"]
    review_cli.decide(last[0], request["request_id"], "approve", "reviewer")
    code, done = run(bound)
    assert code == 0 and done["status"] == "completed", done

    plan, manifest = read(folder / "assembly-plan.json"), read(folder / "export" / "export.json")
    for name, document in (("assembly-plan", plan), ("export-manifest", manifest)):
        schema = read(SCHEMAS / f"{name}.schema.json")
        assert [error.message for error in Draft202012Validator(schema).iter_errors(document)] == []
    told = manifest["body_candidate"]
    assert told["part_id"] == plan["parts"][0]["part_id"]
    assert (told["vertex_count"], told["moved_vertex_count"]) == (8, 4)
    assert told["max_displacement"] == pytest.approx(0.02, abs=2e-6)
    assert told["source_mesh_sha256"] == digest(source)
    assert told["candidate_mesh_sha256"] == digest(candidate)
    assert [(entry["region_id"], entry["reviewer"], entry["kind"])
            for entry in told["approvals"]] == [("chest", "reviewer", "human")]

    measured = tmp_path / "measured.json"
    in_blender(blender, tmp_path, MEASURE, measured, before / "export" / "SK_Hero.fbx",
               folder / "export" / "SK_Hero.fbx")
    was, now = read(measured)
    assert now["high"] - was["high"] == pytest.approx(0.02, abs=1e-5)
    assert now["low"] == pytest.approx(was["low"], abs=1e-5)
    assert all(now[key] == was[key] for key in ("groups", "uvs", "materials"))

    # An assembly that does not say it holds this candidate is not exported.
    stripped = json.loads(json.dumps(plan))
    del stripped["assembly"]["parts"][0]["body_candidate"]
    cli.write_json(folder / "assembly-plan.json", stripped)
    with pytest.raises(cli.UsageError, match="does not hold the body candidate"):
        cli.export(folder / "assembly-plan.json", cli.load_config(config), "Hero")

    # New faces are not moved vertices, and another mesh is not the part.
    for name, first, second, message in (
            ("more", source, subdivided, "only moved vertices"),
            ("other", candidate, candidate, "none of them")):
        code, failed = run("--body-reconstruction="
                           + str(binding(tmp_path / name, asset_id, first, second)))
        assert code == 1 and (failed["status"], failed["stopped_at"]) == ("failed", "assemble")
        assert message in json.dumps(failed["stages"]), failed["stages"]
