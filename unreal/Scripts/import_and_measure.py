"""Unreal side of the import check; run by tools/verify_unreal.py in a commandlet.

For each work directory listed in MODULARCHARACTER_CHECK (a JSON array): imports the part files on one Skeleton and the
combined file on its own, with Interchange's default pipeline, and writes what
Unreal made of them (unreal.json) and the vertices it skins for each pose of
expected.json.
"""
import json
import math
import os
import sys
import traceback
from pathlib import Path

import unreal

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from modularcharacter.core.export.naming import unreal_name  # noqa: E402

ROOT = "/Game/Check"
HIGH_PRECISION = os.environ.get("MODULARCHARACTER_HIGH_PRECISION") == "1"
library = unreal.VerifyLibrary
assets = unreal.EditorAssetLibrary


def import_fbx(path, folder, skeleton=None):
    pipeline = unreal.new_object(unreal.InterchangeGenericAssetsPipeline)
    if HIGH_PRECISION:
        pipeline.get_editor_property("mesh_pipeline").set_editor_property(
            "use_high_precision_skin_weights", True)
    if skeleton:
        shared = pipeline.get_editor_property("common_skeletal_meshes_and_animations_properties")
        shared.set_editor_property("skeleton", skeleton)
    parameters = unreal.ImportAssetParameters()
    parameters.set_editor_property("is_automated", True)
    parameters.set_editor_property("replace_existing", True)
    parameters.set_editor_property(
        "override_pipelines", [unreal.SoftObjectPath(pipeline.get_path_name())])
    source = unreal.InterchangeManager.create_source_data(str(path))
    manager = unreal.InterchangeManager.get_interchange_manager_scripted()
    if not manager.import_asset(folder, source, parameters):
        raise RuntimeError(f"Interchange refused {path.name}")
    return [assets.load_asset(name) for name in assets.list_assets(folder, recursive=True)]


def describe(mesh):
    names, parents, heads = library.get_reference_bones(mesh)
    triangles, vertices, influences = library.get_mesh_counts(mesh)
    return {
        "asset": mesh.get_path_name(),
        "skeleton": mesh.get_editor_property("skeleton").get_path_name(),
        "triangles": triangles, "vertices": vertices, "bone_influences": influences,
        "materials": [str(slot.get_editor_property("material_slot_name"))
                      for slot in mesh.get_editor_property("materials")],
        "morph_targets": sorted(str(name) for name in mesh.get_all_morph_target_names()),
        "bones": {str(name): {"parent": None if str(parent) == "None" else str(parent),
                              "head": [head.x, head.y, head.z]}
                  for name, parent, head in zip(names, parents, heads, strict=True)},
    }


def meshes_in(found):
    return [asset for asset in found if isinstance(asset, unreal.SkeletalMesh)]


def write_pose(mesh, leader, pose, path):
    bones, offsets, turns = [], [], []
    for move in pose["moves"]:
        bones.append(unreal_name(move["bone"], bone=True))
        x, y, z = move["offset"]
        offsets.append(unreal.Vector(x * 100, -y * 100, z * 100))
        # Y flips between the two programs, so a turn about X changes its sign.
        half = -math.radians(move["degrees"]) / 2
        turns.append(unreal.Quat(math.sin(half), 0, 0, math.cos(half)))
    if not library.write_posed_vertices(mesh, leader, {unreal_name(name): 1.0 for name in pose["morphs"]},
                                        bones, offsets, turns, str(path)):
        raise RuntimeError(f"{mesh.get_name()} could not be posed: {pose['name']}")


def check(work):
    expected = json.loads((work / "expected.json").read_text(encoding="utf-8"))
    export = Path(expected["export_directory"])
    folder = f"{ROOT}/{expected['name']}"
    if assets.does_directory_exist(folder):
        assets.delete_directory(folder)
    result = {"engine": unreal.SystemLibrary.get_engine_version(), "parts": {}}
    leader, skeleton, parts = None, None, {}
    for name, part in expected["meshes"].items():
        made = import_fbx(export / part["file"], f"{folder}/{name}", skeleton)
        meshes = meshes_in(made)
        if len(meshes) != 1:
            raise RuntimeError(f"{part['file']} made {len(meshes)} skeletal meshes")
        parts[name] = meshes[0]
        if leader is None:
            leader, skeleton = meshes[0], meshes[0].get_editor_property("skeleton")
        result["parts"][name] = {
            **describe(meshes[0]),
            "assets": sorted(f"{type(asset).__name__} {asset.get_name()}" for asset in made)}
    for pose in expected["poses"]:
        for name in pose["meshes"]:
            write_pose(parts[name], leader, pose, work / f"unreal_{pose['index']}_{name}.f32")
    result["morph_weight_from_leader"] = {
        f"{name}: {morph}": library.get_morph_weight_through_leader(
            parts[name], leader, unreal_name(morph))
        for name, part in expected["meshes"].items() for morph in part["morph_targets"]}
    made = import_fbx(export / expected["combined"], f"{folder}/Combined")
    result["combined"] = [describe(mesh) for mesh in meshes_in(made)]
    (work / "unreal.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


for argument in json.loads(os.environ["MODULARCHARACTER_CHECK"]):
    directory = Path(argument)
    try:
        check(directory)
    except Exception:
        (directory / "unreal_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        unreal.log_error(traceback.format_exc())
