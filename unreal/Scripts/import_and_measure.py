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

sys.path[:0] = [str(Path(__file__).resolve().parent),
                str(Path(__file__).resolve().parents[2] / "src")]
import materials as made_materials  # noqa: E402
import pictures  # noqa: E402
from interchange import import_animation, import_fbx, skeletal_meshes  # noqa: E402

from modularcharacter.core.export.naming import unreal_name  # noqa: E402
from modularcharacter.core.validation.animation import animation_track_coverage  # noqa: E402

ROOT = "/Game/Check"
HIGH_PRECISION = json.loads(os.environ.get("MODULARCHARACTER_HIGH_PRECISION", "[]"))
CONNECT = os.environ.get("MODULARCHARACTER_CONNECT_MATERIALS") == "1"
PICTURES = os.environ.get("MODULARCHARACTER_PICTURES") == "1"
library = unreal.VerifyLibrary
assets = unreal.EditorAssetLibrary


def used_textures(material):
    """The textures a material samples: those of its graph, and for an instance the
    ones its parameters are set to."""
    textures = []
    if isinstance(material, unreal.MaterialInstanceConstant):
        editing = unreal.MaterialEditingLibrary
        textures += [editing.get_material_instance_texture_parameter_value(material, name)
                     for name in editing.get_texture_parameter_names(material)]
    base = material.get_base_material()
    if base is not None:
        textures += list(unreal.MaterialEditingLibrary.get_used_textures(base))
    found = {}
    for texture in textures:
        if texture is None or texture.get_path_name() in found:
            continue
        source = texture.get_editor_property("asset_import_data")
        found[texture.get_path_name()] = {
            "name": texture.get_name(),
            "source_file": Path(source.get_first_filename()).name if source else None,
            "srgb": bool(texture.get_editor_property("srgb")),
            "compression": str(texture.get_editor_property("compression_settings"))}
    return [found[path] for path in sorted(found)]


def material_assets(mesh):
    """What each slot of a mesh draws with. A slot left with a material of the engine has
    no material of the character: the mesh shows grey or a checker."""
    slots = []
    for slot in mesh.get_editor_property("materials"):
        material = slot.get_editor_property("material_interface")
        path = material.get_path_name() if material is not None else None
        slots.append({
            "slot": str(slot.get_editor_property("material_slot_name")),
            "material": path,
            "default": path is None or path.startswith("/Engine/"),
            "textures": used_textures(material) if material is not None else []})
    return slots


def connect_materials(parts, export, folder):
    """Replace the imported materials of the parts by ones made from the manifest, and say
    what each slot then draws with, what is connected in it and whether it compiles."""
    made, _ = made_materials.make(
        export, folder, set().union(*map(made_materials.slot_names, parts.values())))
    editing = unreal.MaterialEditingLibrary
    compiled = {material.get_path_name(): {
        "connected": made_materials.connected_inputs(material),
        "pixel_shader_instructions": editing.get_statistics(material).get_editor_property(
            "num_pixel_shader_instructions")} for material in made.values()}
    found = {}
    for name, mesh in parts.items():
        made_materials.assign(mesh, made)
        found[name] = [{**slot, **compiled.get(slot["material"], {})}
                       for slot in material_assets(mesh)]
    return found


def describe(mesh):
    names, parents, heads = library.get_reference_bones(mesh)
    triangles, vertices, influences = library.get_mesh_counts(mesh)
    try:  # a fault here must not cost the skinning comparison; the check then says so
        materials = {"material_assets": material_assets(mesh)}
    except Exception:
        materials = {"materials_error": traceback.format_exc().strip().splitlines()[-1]}
    return {
        **materials,
        "asset": mesh.get_path_name(),
        "skeleton": mesh.get_editor_property("skeleton").get_path_name(),
        "triangles": triangles, "vertices": vertices, "bone_influences": influences,
        "signed_volume_cm3": library.get_signed_volume(mesh),
        "materials": [str(slot.get_editor_property("material_slot_name"))
                      for slot in mesh.get_editor_property("materials")],
        "morph_targets": sorted(str(name) for name in mesh.get_all_morph_target_names()),
        "bones": {str(name): {"parent": None if str(parent) == "None" else str(parent),
                              "head": [head.x, head.y, head.z]}
                  for name, parent, head in zip(names, parents, heads, strict=True)},
    }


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


def play(expected, parts, leader, work, folder):
    """The vertices of every part at the moments of the motion that are compared: from the
    keys as they were imported, and as Unreal plays them, compressed."""
    if not expected.get("motion"):
        return None
    animation = import_animation(work / "motion.fbx", f"{folder}/Motion",
                                 leader.get_editor_property("skeleton"))
    for raw, suffix in ((1, ""), (0, "_compressed")):
        unreal.SystemLibrary.execute_console_command(None, f"a.ForceEvalRawData {raw}")
        for moment in expected["motion"]:
            for name in moment["meshes"]:
                if not library.write_animated_vertices(
                        parts[name], leader, animation, moment["time"],
                        str(work / f"unreal_{moment['index']}_{name}{suffix}.f32")):
                    raise RuntimeError(f"{name} could not be posed: {moment['name']}")
    return animation


def draw(expected, parts, animation, work):
    """At rest, and the first moment that is compared of every clip."""
    def files(pose):
        return [work / f"unreal_{pose['index']}_{name}.f32" for name in pose["meshes"]]

    meshes = list(parts.values())
    rest = next(pose for pose in expected["poses"] if not pose["moves"] and not pose["morphs"])
    drawn, clips = pictures.draw(meshes, files(rest), ROOT, work), set()
    for moment in expected.get("motion", []) if animation else []:
        if moment["clip"] not in clips:
            clips.add(moment["clip"])
            drawn |= pictures.draw(meshes, files(moment), ROOT, work,
                                   f"unreal_motion_{unreal_name(moment['clip'])}",
                                   (animation, moment["time"]))
    return drawn


def check(work):
    expected = json.loads((work / "expected.json").read_text(encoding="utf-8"))
    export = Path(expected["export_directory"])
    folder = f"{ROOT}/{expected['name']}"
    if assets.does_directory_exist(folder):
        assets.delete_directory(folder)
    precise = work.as_posix() in HIGH_PRECISION  # 16-bit skin weights
    result = {"engine": unreal.SystemLibrary.get_engine_version(), "parts": {}}
    leader, skeleton, parts = None, None, {}
    for name, part in expected["meshes"].items():
        made = import_fbx(export / part["file"], f"{folder}/{name}", skeleton, precise)
        meshes = skeletal_meshes(made)
        if len(meshes) != 1:
            raise RuntimeError(f"{part['file']} made {len(meshes)} skeletal meshes")
        parts[name] = meshes[0]
        if leader is None:
            leader, skeleton = meshes[0], meshes[0].get_editor_property("skeleton")
        result["parts"][name] = {
            **describe(meshes[0]),
            "assets": sorted(f"{type(asset).__name__} {asset.get_name()}" for asset in made)}
    # A bone Unreal left out cannot be turned. The pose is then missing from the
    # comparison, which fails the check, and the bones and other poses are still told.
    leading = set(result["parts"][next(iter(expected["meshes"]))]["bones"])
    for pose in expected["poses"]:
        needed = {unreal_name(move["bone"], bone=True) for move in pose["moves"]}
        for name in pose["meshes"]:
            if not needed <= leading:
                continue
            write_pose(parts[name], leader, pose, work / f"unreal_{pose['index']}_{name}.f32")
    animation = play(expected, parts, leader, work, folder)
    if CONNECT:
        try:
            for name, slots in connect_materials(parts, export, f"{folder}/Materials").items():
                result["parts"][name]["material_assets"] = slots
        except Exception:
            for part in result["parts"].values():
                part.pop("material_assets", None)
                part["materials_error"] = traceback.format_exc().strip().splitlines()[-1]
            unreal.log_error(traceback.format_exc())
    if PICTURES:
        try:
            result["pictures"] = draw(expected, parts, animation, work)
        except Exception:
            result["pictures_error"] = traceback.format_exc().strip().splitlines()[-1]
            unreal.log_error(traceback.format_exc())
    result["morph_weight_from_leader"] = {
        f"{name}: {morph}": library.get_morph_weight_through_leader(
            parts[name], leader, unreal_name(morph))
        for name, part in expected["meshes"].items() for morph in part["morph_targets"]}
    made = import_fbx(export / expected["combined"], f"{folder}/Combined",
                      high_precision=precise)
    result["combined"] = [describe(mesh) for mesh in skeletal_meshes(made)]
    animations = json.loads(os.environ.get("MODULARCHARACTER_ANIMATIONS", "[]"))
    if animations:
        skeleton_bones, _, _ = library.get_reference_bones(leader)
        animation_results = []
        for asset_path in animations:
            animation = unreal.load_asset(asset_path)
            if animation is None:
                raise RuntimeError(f"Animation asset not found: {asset_path}")
            animation_library = getattr(unreal, "AnimationLibrary", None)
            if animation_library is None:
                animation_library = getattr(unreal, "AnimationBlueprintLibrary", None)
            if animation_library is None:
                raise RuntimeError("Unreal Python exposes no AnimationLibrary API")
            track_names = animation_library.get_animation_track_names(animation)
            animation_results.append({
                "asset": asset_path,
                "name": animation.get_name(),
                **animation_track_coverage(
                    [str(name) for name in track_names],
                    [str(name) for name in skeleton_bones],
                ),
            })
        result["animations"] = animation_results
    else:
        result["animations"] = []
    (work / "unreal.json").write_text(json.dumps(result, indent=1), encoding="utf-8")


for argument in json.loads(os.environ["MODULARCHARACTER_CHECK"]):
    directory = Path(argument)
    try:
        check(directory)
    except Exception:
        (directory / "unreal_error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        unreal.log_error(traceback.format_exc())
