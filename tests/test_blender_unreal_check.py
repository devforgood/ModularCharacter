"""The Unreal import check without Unreal: its Blender side and its verdicts."""
from __future__ import annotations

import array
import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

from modularcharacter.cli import main
from conftest import REPO_ROOT, run_blender

from modularcharacter.core.export.unreal_materials import material_plans

sys.path.insert(0, str(REPO_ROOT / "tools"))
from verify_unreal import (  # noqa: E402
    changed_files,
    compression,
    import_warnings,
    judge,
    picture_problems,
    renamed,
    texture_links_not_in_fbx,
    texture_links_unreal_ignores,
)

EXPECTED = {
    "bones": {"rig:Root": {"parent": None, "head": [0, 0, 1]},
              "rig:Tip": {"parent": "rig:Root", "head": [0, 0.5, 1]}},
    "meshes": {"SK_A": {"triangles": 2, "collapsible_triangles": 0, "bone_influences": 2, "materials": ["Skin.001"],
                        "signed_volume_cm3": 5.0,
                        "morph_targets": ["Wide"]}},
    "poses": [{"name": "rest", "moves": [], "morphs": [], "meshes": ["SK_A"]},
              {"name": "turn", "moves": [{}], "morphs": [], "meshes": ["SK_A"]},
              {"name": "morph Wide", "moves": [], "morphs": ["Wide"], "meshes": ["SK_A"]}],
    "textures": {"Skin.001": [
        {"file": "textures/T_Skin Color.png", "inputs": ["Base Color"], "in_fbx": True,
         "read_by_unreal": True, "srgb": True},
        {"file": "textures/T_Skin_Normal.png", "inputs": ["Normal"], "in_fbx": True,
         "read_by_unreal": True, "srgb": False},
        {"file": "textures/T_Skin_Gloss.png", "inputs": ["Roughness"], "in_fbx": False,
         "read_by_unreal": True, "srgb": False},
        {"file": "textures/T_Skin_Metal.png", "inputs": ["Metallic"], "in_fbx": True,
         "read_by_unreal": False, "srgb": False}]},
}
FOUND = {"skeleton": "S", "triangles": 2, "bone_influences": 2, "materials": ["Skin_001"],
         "signed_volume_cm3": -5.0,
         "morph_targets": ["Wide"],
         "material_assets": [{
             "slot": "Skin_001", "material": "/Game/Check/A/Skin_001.Skin_001", "default": False,
             "textures": [  # one found by the file it was imported from, one by its name
                 {"name": "Tex", "source_file": "T_Skin Color.png", "srgb": True,
                  "compression": "TC_DEFAULT"},
                 {"name": "T_Skin_Normal", "source_file": None, "srgb": False,
                  "compression": "TC_NORMALMAP"}]}],
         "bones": {"Root": {"parent": None, "head": [0, 0, 100]},
                   "Tip": {"parent": "Root", "head": [0, -50, 100]}}}
UNREAL = {"parts": {"SK_A": FOUND}, "combined": [FOUND]}


def distances(rest: float = 0.0, turn: float = 0.0, morph: float = 0.0) -> dict:
    return {"SK_A": {name: {"largest_distance_cm": value, "vertices_over_0.01_cm": 1}
                     for name, value in (("rest", rest), ("turn", turn), ("morph Wide", morph))}}


def failed(unreal: dict, compared: dict) -> set[str]:
    return {name for name, problems in judge(EXPECTED, unreal, compared).items() if problems}


def test_verdicts() -> None:
    assert failed(UNREAL, distances(turn=0.06)) == set()  # what 8-bit weights cost
    assert failed(UNREAL, distances(rest=0.06)) == {"rest"}
    assert failed(UNREAL, distances(turn=0.2, morph=0.02)) == {"poses", "morph_shapes"}
    assert failed(UNREAL, {}) == {"rest", "poses", "morph_shapes"}  # not measured, not passed
    changed = copy.deepcopy(UNREAL)
    changed["parts"]["SK_A"]["bones"]["Armature"] = {"parent": None, "head": [0, 0, 0]}
    changed["parts"]["SK_A"]["bones"]["Tip"]["head"][1] = 50  # Y not flipped
    changed["parts"]["SK_A"]["bone_influences"] = 1
    changed["combined"] = []
    assert failed(changed, distances()) == {
        "bones", "bone_positions", "bone_influences", "combined"}
    assert renamed(EXPECTED) == {"bones": {"rig:Root": "Root", "rig:Tip": "Tip"},
                                 "materials": {"Skin.001": "Skin_001"}, "morph_targets": {}}


def test_faces_that_look_inwards_do_not_pass_though_every_vertex_is_in_place() -> None:
    turned = {"parts": {"SK_A": {**FOUND, "signed_volume_cm3": 5.0}}, "combined": [dict(FOUND)]}
    assert failed(turned, distances()) == {"faces"}
    turned["combined"][0]["signed_volume_cm3"] = 5.0
    assert failed(turned, distances()) == {"faces", "combined"}
    turned["parts"]["SK_A"]["signed_volume_cm3"] = float("nan")  # not measured, not passed
    assert "faces" in failed(turned, distances())


def test_materials_made_from_the_manifest_are_held_to_it() -> None:
    links = [("Base Color", "textures/T_Skin Color.png", "rgb"),
             ("Normal", "textures/T_Skin_Normal.png", "rgb"),
             ("Roughness", "textures/T_Skin_Gloss.png", "rgb")]
    plans = material_plans({"materials": [{
        "name": "Skin.001", "shader": "principled", "values": {"Metallic": 0.0},
        "links": [{"input": key, "file": file, "channel": channel, "inverted": False}
                  for key, file, channel in links]}]})

    def problems(change) -> dict:
        unreal = copy.deepcopy(UNREAL)
        slot = unreal["parts"]["SK_A"]["material_assets"][0]
        slot["textures"].append({"name": "T_Skin_Gloss", "source_file": None, "srgb": False,
                                 "compression": "TC_MASKS"})
        slot.update(connected=["Base Color", "Metallic", "Normal", "Roughness"],
                    pixel_shader_instructions=90)
        change(slot)
        found = judge(EXPECTED, unreal, distances(), plans=plans)
        return {name: lines for name, lines in found.items() if lines}

    assert problems(lambda slot: None) == {}
    # The roughness FBX did not carry is now asked for, and as data.
    assert set(problems(lambda slot: slot["textures"].pop())) == {"textures"}
    assert set(problems(lambda slot: slot["textures"][-1].update(srgb=True))) == {
        "texture_colour_space"}
    assert problems(lambda slot: slot["connected"].remove("Metallic")) == {
        "material_inputs": ["SK_A: nothing is on Metallic of Skin.001"]}
    assert problems(lambda slot: slot.update(pixel_shader_instructions=0)) == {
        "material_inputs": ["SK_A: the material for Skin.001 does not compile"]}
    assert set(problems(lambda slot: slot.pop("connected"))) == {"material_inputs"}


def test_only_triangles_without_area_may_be_missing() -> None:
    def with_counts(collapsible: int, found: int) -> set[str]:
        expected, unreal = copy.deepcopy(EXPECTED), copy.deepcopy(UNREAL)
        expected["meshes"]["SK_A"].update(triangles=10, collapsible_triangles=collapsible)
        unreal["parts"]["SK_A"]["triangles"] = found
        unreal["combined"][0]["triangles"] = found
        return {name for name, problems in judge(expected, unreal, distances()).items()
                if problems}

    assert with_counts(0, 10) == with_counts(3, 10) == with_counts(3, 7) == set()
    assert with_counts(0, 9) == with_counts(3, 6) == with_counts(3, 11) == {
        "triangles", "combined"}


COLLAPSIBLE = """
import sys
sys.path.insert(0, {scripts!r})
import bpy
from blender_unreal_check import collapsible_triangles, signed_volume
mesh = bpy.data.meshes.new("M")
# one with an area; one drawn to an edge with equal UVs; the same with UVs apart
mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 0)], [], [(0, 1, 2), (0, 3, 1), (0, 3, 2)])
layer = mesh.uv_layers.new()
for index, uv in enumerate([(0, 0), (1, 0), (0, 1), (0, 0), (0.0005, 0), (1, 0),
                            (0, 0), (0.01, 0), (0, 1)]):
    layer.uv[index].vector = uv
obj = bpy.data.objects.new("O", mesh)
bpy.context.scene.collection.objects.link(obj)
bpy.context.view_layer.update()
assert collapsible_triangles(obj) == 1, collapsible_triangles(obj)
bpy.ops.mesh.primitive_cube_add(size=1.0, location=(3, 0, 0))
cube = bpy.context.active_object
assert abs(signed_volume(cube) - 1e6) < 1, signed_volume(cube)
cube.scale = (-1, 1, 1)  # Blender goes on showing the outside of a mirrored mesh
bpy.context.view_layer.update()
assert abs(signed_volume(cube) - 1e6) < 1, signed_volume(cube)
cube.data.flip_normals()
assert abs(signed_volume(cube) + 1e6) < 1, signed_volume(cube)
"""


@pytest.mark.blender
def test_blender_counts_the_triangles_unreal_may_drop(blender: str, tmp_path: Path) -> None:
    script = tmp_path / "count.py"
    script.write_text(COLLAPSIBLE.format(scripts=str(REPO_ROOT / "scripts")), encoding="utf-8")
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script))
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_part_without_a_material_or_its_textures_does_not_pass() -> None:
    """Slot names alone passed characters that came in white."""
    assert failed(UNREAL, distances()) == set()  # the link FBX did not carry is not looked for
    assert texture_links_not_in_fbx(EXPECTED) == [
        "Skin.001: textures/T_Skin_Gloss.png (Roughness)"]
    assert texture_links_unreal_ignores(EXPECTED) == [
        "Skin.001: textures/T_Skin_Metal.png (Metallic)"]

    grey = copy.deepcopy(UNREAL)
    grey["parts"]["SK_A"]["material_assets"][0].update(
        material="/Engine/EngineMaterials/WorldGridMaterial.WorldGridMaterial", default=True)
    checks = judge(EXPECTED, grey, distances())
    assert {name for name, problems in checks.items() if problems} == {"material_assigned"}
    assert "WorldGridMaterial" in checks["material_assigned"][0]

    white = copy.deepcopy(UNREAL)
    white["parts"]["SK_A"]["material_assets"][0]["textures"].pop(0)
    checks = judge(EXPECTED, white, distances())
    assert checks["textures"] == [
        "SK_A: the material for Skin.001 does not use textures/T_Skin Color.png"]

    wrong = copy.deepcopy(UNREAL)
    wrong["parts"]["SK_A"]["material_assets"][0]["textures"][1]["srgb"] = True
    assert judge(EXPECTED, wrong, distances())["texture_colour_space"] == [
        "SK_A: textures/T_Skin_Normal.png (Normal) is read as colour, not as data"]

    unmeasured = copy.deepcopy(UNREAL)
    del unmeasured["parts"]["SK_A"]["material_assets"]
    unmeasured["parts"]["SK_A"]["materials_error"] = "AttributeError: no such property"
    checks = judge(EXPECTED, unmeasured, distances())
    assert {name for name, problems in checks.items() if problems} == {
        "material_assigned", "textures"}  # not measured, not passed
    assert "AttributeError" in checks["textures"][0]


def test_a_result_is_tied_to_the_files_it_checked(tmp_path: Path) -> None:
    (tmp_path / "textures").mkdir()
    files = {"export.json": b"{}", "SK_A.fbx": b"fbx", "textures/T.png": b"png"}
    for name, content in files.items():
        (tmp_path / name).write_bytes(content)
    digest = {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}
    recorded = {"manifest_sha256": digest["export.json"],
                "files": {name: digest[name] for name in ("SK_A.fbx", "textures/T.png")}}
    assert changed_files(tmp_path, recorded) == []
    (tmp_path / "SK_A.fbx").write_bytes(b"another export")
    (tmp_path / "textures" / "T.png").unlink()
    assert changed_files(tmp_path, recorded) == [
        "SK_A.fbx changed while it was checked", "textures/T.png changed while it was checked"]


def test_a_warning_on_import_is_a_problem() -> None:
    log = ("LogInterchangeEngine: Warning: [D:/out/a/export/SK_A.fbx : 'Skeleton'] bind pose\n"
           "LogInit: Display: LogInterchangeEngine: Warning: [D:/out/a/export/SK_A.fbx : "
           "'Skeleton'] bind pose\nLogTemp: Warning: something else\n")
    found = import_warnings(log, Path("D:/out/a/export"))
    assert found == ["[D:/out/a/export/SK_A.fbx : 'Skeleton'] bind pose"]
    assert import_warnings(log, Path("D:/out/ab/export")) == []
    checks = judge(EXPECTED, UNREAL, distances(), warnings=found)
    assert {name for name, problems in checks.items() if problems} == {"import_warnings"}


@pytest.mark.blender
def test_blender_measures_and_compares(blender: str, assets: Path, tmp_path: Path) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: body, category: body, applies_to: object}\n"
                      "    - {match: sleeve, category: clothing, applies_to: object}\n",
                      encoding="utf-8")
    rooted = ["--output-root", str(tmp_path), "--blender", blender, "--config", str(config)]
    common = rooted[2:]
    assert main(["extract", str(assets / "humanoid_a_morph.fbx"), *rooted]) == 0
    workspace, = tmp_path.glob("asset-*")
    plan = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan)]) == 0
    assert main(["assemble", str(plan), *rooted]) == 0
    assert main(["export", str(plan), *common, "--name", "Hero", "--allow-unvalidated"]) == 0

    work = tmp_path / "work"
    work.mkdir()
    script = str(REPO_ROOT / "scripts" / "blender_unreal_check.py")

    def step(*arguments: str) -> None:
        done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", script, "--", *arguments, "--work", str(work))
        assert done.returncode == 0, done.stdout + done.stderr

    step("measure", "--export", str(plan.parent / "export"))
    expected = json.loads((work / "expected.json").read_text(encoding="utf-8"))
    assert len(expected["bones"]) == 19
    export = plan.parent / "export"
    assert expected["export"]["manifest_sha256"] == hashlib.sha256(
        (export / "export.json").read_bytes()).hexdigest()
    assert expected["export"]["files"] == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in export.glob("*.fbx")}
    assert expected["textures"] == {}  # this character has no image textures
    assert expected["meshes"]["SK_Hero_Body01"]["morph_targets"] == ["Wide", "Tall"]
    names = [pose["name"] for pose in expected["poses"]]
    assert names[0] == "rest" and "morph Wide" in names
    assert sum(name.startswith("turn ") for name in names) == 4

    # Stand in for Unreal: the same points in its axes, one of them wrong.
    for path in work.glob("blender_*.f32"):
        values = array.array("f", path.read_bytes())
        for index in range(len(values)):
            values[index] *= -100 if index % 3 == 1 else 100
        if path.name == "blender_0_SK_Hero_Body01.f32":
            values[2] -= 3
        (work / path.name.replace("blender_", "unreal_")).write_bytes(values.tobytes())
    step("compare")
    compared = json.loads((work / "compared.json").read_text(encoding="utf-8"))
    assert compared["SK_Hero_Body01"]["rest"]["largest_distance_cm"] == pytest.approx(3, abs=1e-3)
    assert compared["SK_Hero_Body01"]["morph Wide"]["largest_distance_cm"] < 1e-3
    assert compared["SK_Hero_Body01"]["morph Wide"]["bounds_unreal_cm"][1][0] == pytest.approx(20)
    assert compared["SK_Hero_Clothing01"]["rest"]["largest_distance_cm"] < 1e-3


def test_a_character_is_held_to_its_place_while_it_moves() -> None:
    expected = {**EXPECTED, "motion": [
        {"name": "walk at 1.00 s", "clip": "walk", "meshes": ["SK_A"]}]}

    def verdict(**measured) -> dict:
        compared = distances()
        compared["SK_A"].update(measured)
        return {name: problems for name, problems in judge(expected, UNREAL, compared).items()
                if problems}

    def at(away: float) -> dict:
        return {"walk at 1.00 s": {"largest_distance_cm": away, "vertices_over_0.01_cm": 1,
                                   "moved_by_compression_cm": 0.3}}

    assert verdict(**at(0.06)) == {}
    assert set(verdict(**at(0.2))) == {"motion"}
    assert verdict() == {"motion": ["SK_A: walk at 1.00 s was not measured"]}
    assert "motion" not in judge(EXPECTED, UNREAL, distances())
    assert compression({"SK_A": at(0.0)}) == 0.3 and compression(distances()) is None


def test_a_picture_that_shows_nothing_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / "unreal_lit.png").write_bytes(b"png")
    views = {"front": 0.2, "side": 0.1, "back": 0.2}
    assert picture_problems(tmp_path, {"pictures": {"unreal_lit.png": views}}) == []
    assert picture_problems(tmp_path, {"pictures": {"unreal_lit.png": {**views, "side": 0.0}}}) == [
        "unreal_lit.png: only background from the side"]
    assert picture_problems(tmp_path, {"pictures": {"unreal_colour.png": views}}) == [
        "unreal_colour.png was not written"]
    assert "no display" in picture_problems(tmp_path, {"pictures_error": "no display"})[0]
    assert picture_problems(tmp_path, {}) != []
