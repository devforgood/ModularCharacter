"""Unreal side of tools/try_cape.py: import, build the cape's physics asset, simulate.

Reads MODULARCHARACTER_CAPE, a JSON array of work directories, each with the
job.json that scripts/blender_cape_trial.py wrote. Mesh and physics asset are
saved under /Game/Cape/<name>.
"""
import json
import os
import sys
import traceback
from pathlib import Path

import unreal

sys.path[:0] = [str(Path(__file__).resolve().parent),
                str(Path(__file__).resolve().parents[2] / "src")]
from interchange import import_fbx, skeletal_meshes  # noqa: E402

from modularcharacter.core.export.naming import unreal_name  # noqa: E402

EVERY = 6  # of 60 steps a second


def trial(work):
    job = json.loads((work / "job.json").read_text(encoding="utf-8"))
    folder = f"/Game/Cape/{job['name']}"
    if unreal.EditorAssetLibrary.does_directory_exist(folder):
        unreal.EditorAssetLibrary.delete_directory(folder)
    mesh, = skeletal_meshes(import_fbx(Path(job["fbx"]), folder, high_precision=True))
    asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        f"PHYS_{job['name']}_Cape", folder, unreal.PhysicsAsset, None)
    roles = {key: [unreal_name(name, bone=True) for name in names]
             for key, names in job["roles"].items()}
    settings = unreal.CapeSettings()
    for key, value in job.get("settings", {}).items():
        settings.set_editor_property(key, value)
    if not unreal.CapeLibrary.build_cape_physics(mesh, asset, roles["chain_roots"], settings):
        raise RuntimeError("the physics asset could not be built")
    if not unreal.VerifyLibrary.write_posed_vertices(mesh, None, {}, [], [], [],
                                                     str(work / "rest.f32")):
        raise RuntimeError("the reference pose could not be written")
    bones = unreal.CapeTrialBones()
    bones.set_editor_property("chain_roots", roles["chain_roots"])
    bones.set_editor_property("spine", roles["spine"])
    for key in ("left_thigh", "left_calf", "right_thigh", "right_calf"):
        bones.set_editor_property(key, roles[key][0])
    counts, depths = {}, {}
    for label, simulate in (("simulated", True), ("rigid", False)):
        out = work / label
        out.mkdir()
        counts[label], found = unreal.CapeLibrary.run_cape_trial(
            mesh, asset, bones, simulate, EVERY, str(out))
        depths[label] = [round(depth, 3) for depth in found]
    names, _, _ = unreal.VerifyLibrary.get_reference_bones(mesh)
    unreal.EditorAssetLibrary.save_directory(folder, only_if_is_dirty=False, recursive=True)
    (work / "unreal.json").write_text(json.dumps({
        "physics_asset": asset.get_path_name(), "mesh": mesh.get_path_name(),
        "bones": [str(name) for name in names], "frames": counts, "depths_cm": depths,
        "frames_per_second": 60 / EVERY}), encoding="utf-8")


for argument in json.loads(os.environ["MODULARCHARACTER_CAPE"]):
    directory = Path(argument)
    try:
        trial(directory)
    except Exception:
        (directory / "unreal_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        unreal.log_error(traceback.format_exc())
