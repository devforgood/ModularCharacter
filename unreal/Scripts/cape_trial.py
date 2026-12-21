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
import materials  # noqa: E402
from interchange import import_animation, import_fbx, skeletal_meshes  # noqa: E402

from modularcharacter.core.export.naming import unreal_name  # noqa: E402

EVERY = 6  # of 60 steps a second


def trial(work):
    job = json.loads((work / "job.json").read_text(encoding="utf-8"))
    folder = f"/Game/Cape/{job['name']}"
    if unreal.EditorAssetLibrary.does_directory_exist(folder):
        unreal.EditorAssetLibrary.delete_directory(folder)
    mesh, = skeletal_meshes(import_fbx(Path(job["fbx"]), folder, high_precision=True))
    materials.apply(mesh, Path(job["fbx"]).parent, f"{folder}/Materials", unreal_name)
    asset = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        f"PHYS_{job['name']}_Cape", folder, unreal.PhysicsAsset, None)
    roles = {key: [unreal_name(name, bone=True) for name in names]
             for key, names in job["roles"].items()}
    cloths = []
    for piece in job["cloths"]:
        settings = unreal.CapeSettings()
        for key, value in piece["settings"].items():
            settings.set_editor_property(key, value)
        cloth = unreal.CapeCloth()
        cloth.set_editor_property("chain_roots", piece["chain_roots"])
        cloth.set_editor_property("closed", piece["closed"])
        cloth.set_editor_property("settings", settings)
        cloths.append(cloth)
    roots = [name for piece in job["cloths"] for name in piece["chain_roots"]]
    if not unreal.CapeLibrary.build_cape_physics(mesh, asset, cloths):
        raise RuntimeError("the physics asset could not be built")
    if not unreal.VerifyLibrary.write_posed_vertices(mesh, None, {}, [], [], [],
                                                     str(work / "rest.f32")):
        raise RuntimeError("the reference pose could not be written")
    # Where the mesh was cut two vertices are at one place. With the chains lifted by
    # ten metres they are not, and Blender can tell which is which.
    if not unreal.VerifyLibrary.write_posed_vertices(
            mesh, None, {}, roots, [unreal.Vector(0, 0, 1000)] * len(roots),
            [unreal.Quat(0, 0, 0, 1)] * len(roots), str(work / "lifted.f32")):
        raise RuntimeError("the lifted cloth could not be written")
    bones = unreal.CapeTrialBones()
    bones.set_editor_property("chain_roots", roots)
    bones.set_editor_property("spine", roles["spine"])
    bones.set_editor_property("substeps", job.get("substeps", 1))
    for key in ("left_thigh", "left_calf", "right_thigh", "right_calf"):
        bones.set_editor_property(key, roles[key][0])
    counts, depths, crossed = {}, {}, {}
    animation = None
    if (work / "motion.fbx").is_file():
        animation = import_animation(work / "motion.fbx", f"{folder}/Motion",
                                     mesh.get_editor_property("skeleton"))
    for label, simulate in (("simulated", True), ("rigid", False)):
        out = work / label
        out.mkdir()
        counts[label], found, crossed[label] = unreal.CapeLibrary.run_cape_trial(
            mesh, asset, animation, bones, simulate, EVERY, str(out))
        crossed[label] = list(crossed[label])
        depths[label] = [round(depth, 3) for depth in found]
    names, _, _ = unreal.VerifyLibrary.get_reference_bones(mesh)
    unreal.EditorAssetLibrary.save_directory(folder, only_if_is_dirty=False, recursive=True)
    (work / "unreal.json").write_text(json.dumps({
        "physics_asset": asset.get_path_name(), "mesh": mesh.get_path_name(),
        "bones": [str(name) for name in names], "frames": counts, "depths_cm": depths,
        "crossed": crossed,
        "frames_per_second": 60 / EVERY}), encoding="utf-8")


for argument in json.loads(os.environ["MODULARCHARACTER_CAPE"]):
    directory = Path(argument)
    try:
        trial(directory)
    except Exception:
        (directory / "unreal_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        unreal.log_error(traceback.format_exc())
