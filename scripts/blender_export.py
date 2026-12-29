"""Blender background-mode export of an assembled character.

Normally started by `python -m modularcharacter export`; see docs/EXPORT.md.

Writes one FBX with every part, one FBX per part (each with the whole skeleton),
a GLB for review, and the textures the materials use as files beside them, which
the FBX files refer to by relative path. Every FBX is then imported again and
compared with what was exported. The assembled file is not changed.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import sys
from pathlib import Path

import bpy

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones,
    export_glb,
    farthest_apart,
    import_asset,
    indexed_mesh,
    load_source,
    only_bone,
    reset_to_empty_scene,
    triangulated,
    triangulated_differences,
    world_matrix,
)
from modularcharacter.core.export.fbx import fbx_options, missing_options  # noqa: E402
from modularcharacter.core.inspection.topology import same_indexed_mesh  # noqa: E402
from modularcharacter.core.rigging.fingerprint import (  # noqa: E402
    VERIFY_POSITION_TOLERANCE,
    bind_pose_fingerprint,
    deform_rest_matrices,
    structural_fingerprint,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


@contextlib.contextmanager
def without_bind_poses():
    """Let Blender's FBX exporter leave out the list of bind poses, for which it has no option.

    A file says twice where the bones were bound: at every bone's weights, and in that
    list. Unreal Engine 5.9 compares the list with the hierarchy to within 0.0001 of a
    degree, closer than the exporter's numbers are, and on a rig with bones in the wrong
    direction it throws the bind pose away: the character came in 100 times too large.
    Without the list it makes its own from what is at the weights, which agrees
    (docs/UNREAL_VERIFICATION.md). Blender reads the same from both.
    """
    from io_scene_fbx import export_fbx_bin

    name = "fbx_data_bindpose_element"
    written = getattr(export_fbx_bin, name, None)
    if written is None:
        raise RuntimeError(
            f"The FBX exporter of Blender {bpy.app.version_string} does not write bind poses "
            "the way this export knows how to leave out; see docs/EXPORT.md.")

    def elsewhere(root, *args, **kwargs):  # its matrices are needed, its element is not
        return written(export_fbx_bin.elem_empty(None, b"Objects"), *args, **kwargs)

    setattr(export_fbx_bin, name, elsewhere)
    try:
        yield
    finally:
        setattr(export_fbx_bin, name, written)


def export_fbx(path: Path, objects, settings: dict) -> None:
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = objects[0]
    options = fbx_options(deform_bones_only=settings["deform_bones_only"],
                          mesh_smooth_type=settings["mesh_smooth_type"])
    missing = missing_options(options, bpy.ops.export_scene.fbx.get_rna_type().properties.keys())
    if missing:
        raise RuntimeError(
            f"The FBX exporter of Blender {bpy.app.version_string} has no option "
            + ", ".join(missing) + ". The export names every option; see docs/EXPORT.md.")
    with without_bind_poses():
        bpy.ops.export_scene.fbx(
            filepath=str(path), **{**options, "object_types": set(options["object_types"])})
    if not path.is_file():
        raise RuntimeError(f"Exporter did not write {path.name}.")
    if b"BindPose" in path.read_bytes():
        raise RuntimeError(f"{path.name} holds a list of bind poses that was to be left out.")


IMAGE_SIGNATURES = ((b"\x89PNG", ".png"), (b"\xff\xd8", ".jpg"), (b"DDS ", ".dds"),
                    (b"BM", ".bmp"), (b"II*\x00", ".tif"), (b"MM\x00*", ".tif"),
                    (b"\x76\x2f\x31\x01", ".exr"), (b"#?RADIANCE", ".hdr"))
IMAGE_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "TARGA": ".tga", "TARGA_RAW": ".tga",
                 "BMP": ".bmp", "TIFF": ".tif", "OPEN_EXR": ".exr", "HDR": ".hdr"}


def shader_inputs(node) -> list[str]:
    """Names of the Principled BSDF inputs an image node reaches, through any nodes between."""
    reached, seen, queue = set(), {node.name}, [node]
    while queue:
        for output in queue.pop().outputs:
            for link in output.links:
                if link.to_node.type == "BSDF_PRINCIPLED":
                    reached.add(link.to_socket.name)
                elif link.to_node.name not in seen:
                    seen.add(link.to_node.name)
                    queue.append(link.to_node)
    return sorted(reached)


def texture_uses(meshes) -> list[tuple]:
    """(material, image node) for every image a material of these meshes uses."""
    uses, seen = [], set()
    for mesh in meshes:
        for slot in mesh.material_slots:
            material = slot.material
            if material is None or material.name in seen or material.node_tree is None:
                continue
            seen.add(material.name)
            uses += [(material, node) for node in material.node_tree.nodes
                     if node.type == "TEX_IMAGE" and node.image is not None]
    return uses


# The Principled inputs whose value matters where no texture is on them.
SHADER_VALUES = ("Base Color", "Metallic", "Roughness", "Specular IOR Level", "Alpha",
                 "Emission Color", "Emission Strength")


def image_behind(socket, first_uv: set[str]):
    """(image node, channel, inverted) that alone makes the value of a linked input, or
    None when anything else has a part in it: a mix, a curve, another UV map. The strength
    of a normal map is for the caller to read."""
    link = socket.links[0]
    node, output = link.from_node, link.from_socket.name
    if link.is_muted or node.mute:
        return None
    if node.type == "TEX_IMAGE":
        placed = node.inputs["Vector"]
        if placed.is_linked:
            source = placed.links[0].from_node
            named = source.uv_map if source.type == "UVMAP" else None
            plain = (source.type == "TEX_COORD" and placed.links[0].from_socket.name == "UV"
                     or named == "" or named is not None and first_uv == {named})
            if not plain:
                return None
        if node.image is None or node.projection != "FLAT":
            return None
        return node, "a" if output == "Alpha" else "rgb", False
    if node.type == "REROUTE":
        source = node.inputs[0]
    elif node.type == "SEPARATE_COLOR" and node.mode == "RGB":
        source = node.inputs["Color"]
    elif (node.type == "NORMAL_MAP" and node.space == "TANGENT"
          and not node.inputs["Strength"].is_linked
          and (not node.uv_map or first_uv == {node.uv_map})):
        source = node.inputs["Color"]
    elif (node.type == "INVERT" and not node.inputs[0].is_linked
          and node.inputs[0].default_value == 1):
        source = node.inputs["Color"]
    else:
        return None
    found = image_behind(source, first_uv) if source.is_linked else None
    if found is None:
        return None
    image, channel, inverted = found
    if node.type == "SEPARATE_COLOR":
        if channel != "rgb":
            return None
        channel = {"Red": "r", "Green": "g", "Blue": "b"}[output]
    return image, channel, inverted != (node.type == "INVERT")


def describe_materials(meshes, textures: list[dict]) -> list[dict]:
    """What each material is made of: the texture and channel on each input, and the value
    of the inputs without one. A link that is more than a picture has no file."""
    file_of = {name: entry["file"] for entry in textures
               for name in (entry["image"], *entry.get("same_content_images", []))}
    users: dict[str, tuple] = {}
    for mesh in meshes:
        for slot in mesh.material_slots:
            if slot.material is not None:
                _, first_uv = users.setdefault(slot.material.name, (slot.material, set()))
                first_uv.update(layer.name for layer in mesh.data.uv_layers[:1])
    described = []
    for name, (material, first_uv) in sorted(users.items()):
        tree = material.node_tree
        output = tree.get_output_node("ALL") if tree is not None else None
        surface = output.inputs["Surface"] if output is not None else None
        shader = surface.links[0].from_node if surface is not None and surface.is_linked else None
        entry = {"name": name, "shader": None, "links": [], "values": {}}
        described.append(entry)
        if shader is None or shader.type != "BSDF_PRINCIPLED":
            continue
        entry["shader"] = "principled"
        for socket in shader.inputs:
            if socket.is_linked:
                before = socket.links[0].from_node
                bump = before.type == "NORMAL_MAP" and not before.inputs["Strength"].is_linked
                strength = max(before.inputs["Strength"].default_value, 0.0) if bump else None
                if strength == 0 and not before.mute:
                    continue  # the surface as it is, whatever the picture
                found = image_behind(socket, first_uv)
                if found is not None and socket.name == "Normal" and (
                        not bump or found[1:] != ("rgb", False)):
                    found = None  # a normal map is a picture through a Normal Map node
                image, channel, inverted = found or (None, None, False)
                entry["links"].append({
                    "input": socket.name, "file": image and file_of[image.image.name],
                    "channel": channel, "inverted": inverted,
                    **({"strength": round(strength, 6)} if found and bump else {})})
            elif socket.name in SHADER_VALUES:
                value = socket.default_value
                entry["values"][socket.name] = (
                    [round(part, 6) for part in value[:3]] if socket.type == "RGBA"
                    else round(value, 6))
    return described


def write_textures(out_dir: Path, meshes) -> list[dict]:
    """Write every image the materials use to `textures/` and point the image at the file.

    The bytes are the ones stored in the assembled file, not a re-encoding. FBX
    files written afterwards refer to these files by relative path. Images that
    hold the same bytes are written once: parts cut from one mesh each bring
    their own copy of its materials and images.
    """
    written: dict[str, dict] = {}
    by_content: dict[str, dict] = {}
    taken: set[str] = set()
    for material, node in texture_uses(meshes):
        image = node.image
        entry = written.get(image.name)
        if entry is None:
            source = Path(bpy.path.abspath(image.filepath)) if image.filepath else None
            if image.packed_file is not None:
                data = bytes(image.packed_file.data)
            elif source is not None and source.is_file():
                data = source.read_bytes()
            elif image.source == "GENERATED" and image.size[0] > 0:
                data = None  # pixels exist only in memory; Blender encodes them below
            else:
                raise RuntimeError(f"Texture {image.name} of material {material.name} is "
                                   "not in the assembled file and not on disk.")
            suffix = ".png" if data is None else next(
                (ext for magic, ext in IMAGE_SIGNATURES if data.startswith(magic)),
                IMAGE_FORMATS.get(image.file_format))
            if suffix is None:
                raise RuntimeError(f"Texture {image.name} has an unsupported image format.")
            stem = "T_" + (re.sub(r"[^A-Za-z0-9_]+", "_", Path(image.name).stem).strip("_")
                           or "Texture")
            name, index = stem, 1
            while name.lower() in taken:
                index += 1
                name = f"{stem}_{index:02d}"
            taken.add(name.lower())
            path = out_dir / "textures" / (name + suffix)
            path.parent.mkdir(parents=True, exist_ok=True)
            if data is None:
                image.file_format = "PNG"
                image.save(filepath=str(path))
                data = path.read_bytes()
            else:
                path.write_bytes(data)
            content = hashlib.sha256(data).hexdigest()
            entry = by_content.get(content)
            if entry is not None:
                # The same picture under another name: keep the file already written.
                path.unlink()
                taken.discard(name.lower())
                image.filepath_raw = str(out_dir / entry["file"])
                entry.setdefault("same_content_images", []).append(image.name)
                written[image.name] = entry
            else:
                image.filepath_raw = str(path)
                entry = written[image.name] = by_content[content] = {
                    "file": f"textures/{path.name}", "image": image.name,
                    "width": image.size[0], "height": image.size[1], "used_by": [],
                }
        entry["used_by"].append({"material": material.name, "inputs": shader_inputs(node)})
    return list({id(entry): entry for entry in written.values()}.values())


def weighted_count(mesh, armature) -> int:
    bone_names = {bone.name for bone in armature.data.bones}
    groups = {group.index for group in mesh.vertex_groups if group.name in bone_names}
    return sum(1 for vertex in mesh.data.vertices
               if any(g.group in groups and g.weight > 0 for g in vertex.groups))


def bone_influence_metrics(mesh, armature) -> dict:
    """Measure exported per-vertex weights without truncating or normalizing them."""
    bone_names = {bone.name for bone in armature.data.bones}
    groups = {group.index for group in mesh.vertex_groups if group.name in bone_names}
    counts: dict[int, int] = {}
    small_weights = 0
    for vertex in mesh.data.vertices:
        weights = [group.weight for group in vertex.groups
                   if group.group in groups and group.weight > 0]
        if weights:
            counts[len(weights)] = counts.get(len(weights), 0) + 1
            small_weights += sum(weight < 1 / 255 for weight in weights)
    return {
        "max_bone_influences": max(counts, default=0),
        "vertices_over_8_bone_influences": sum(
            vertices for count, vertices in counts.items() if count > 8),
        "small_weight_count": small_weights,
        "bone_influence_counts": {str(count): counts[count] for count in sorted(counts)},
    }


def read_back(path: Path, weld_tolerance: float, exported: dict[str, tuple],
              anchored: dict[str, str]) -> dict:
    """Import an exported FBX into an empty scene and describe what it holds.

    `exported` has the `indexed_mesh` of each mesh that was written. A mesh that
    is still the same vertex by vertex is marked `identical`. `anchored` names the
    bone of each mesh an anchor placed; how far those are from where they were is
    measured as well.
    """
    reset_to_empty_scene()
    import_asset(path)
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"]
    described = {"armatures": [obj.name for obj in armatures], "meshes": {}, "textures": []}
    for material, node in texture_uses(meshes):
        found = Path(bpy.path.abspath(node.image.filepath))
        readable = found.is_file() and node.image.size[0] > 0 and found.parent.name == "textures"
        described["textures"].append({
            "material": material.name, "image": node.image.name,
            "file": f"textures/{found.name}" if readable else None,
            "inputs": shader_inputs(node),
        })
    if len(armatures) == 1:
        bones = armature_bones(armatures[0])
        described["skeleton_fingerprint"] = structural_fingerprint(bones)
        described["bind_pose_fingerprint"] = bind_pose_fingerprint(
            bones, world_matrix(armatures[0]))
        described["rest_matrices"] = deform_rest_matrices(bones, world_matrix(armatures[0]))
        described["bone_count"] = len(bones)
        for mesh in meshes:
            described["meshes"][mesh.name] = {
                "vertex_count": len(mesh.data.vertices),
                "polygon_count": len(mesh.data.polygons),
                "triangulated": triangulated(mesh, weld_tolerance),
                "identical": mesh.name in exported and same_indexed_mesh(
                    *exported[mesh.name], *indexed_mesh(mesh), weld_tolerance),
                "weighted_vertex_count": weighted_count(mesh, armatures[0]),
                **bone_influence_metrics(mesh, armatures[0]),
                "only_bone": only_bone(mesh, armatures[0]),
                "apart": farthest_apart(exported[mesh.name][0], indexed_mesh(mesh)[0])
                if mesh.name in anchored else None,
                "materials": [slot.material.name for slot in mesh.material_slots if slot.material],
                "shape_keys": ([key.name for key in mesh.data.shape_keys.key_blocks[1:]]
                               if mesh.data.shape_keys else []),
            }
    return described


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    load_source(args.input.expanduser().resolve() if args.input else None)
    out_dir = Path(job["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    scene = bpy.context.scene
    armatures = [obj for obj in scene.objects if obj.type == "ARMATURE"]
    if len(armatures) != 1:
        raise RuntimeError(f"Expected one armature in the assembled file, found {len(armatures)}.")
    armature = armatures[0]
    armature.name = job["armature"]
    armature.data.name = job["armature"]
    meshes = {}
    for part in job["parts"]:
        mesh = scene.objects.get(part["part_id"])
        if mesh is None or mesh.type != "MESH":
            raise RuntimeError(f"Part {part['part_id']} is not in the assembled file.")
        meshes[part["part_id"]] = mesh
    for part in job["parts"]:  # rename after all were found, so names cannot collide midway
        meshes[part["part_id"]].name = part["mesh_name"]
        meshes[part["part_id"]].data.name = part["mesh_name"]

    weld_tolerance = job.get("weld_tolerance", 1e-5)
    expected, exported = {}, {}
    for part in job["parts"]:
        mesh = meshes[part["part_id"]]
        exported[part["mesh_name"]] = indexed_mesh(mesh)
        expected[part["mesh_name"]] = {
            "vertex_count": len(mesh.data.vertices),
            "weighted_vertex_count": weighted_count(mesh, armature),
            "triangulated": triangulated(mesh, weld_tolerance),
        }
    export_glb(out_dir / job["review"])
    textures = write_textures(out_dir, list(meshes.values()))
    materials = describe_materials(list(meshes.values()), textures)
    materials_of = {part["mesh_name"]: {slot.material.name for slot in
                                        meshes[part["part_id"]].material_slots if slot.material}
                    for part in job["parts"]}
    export_fbx(out_dir / job["combined"], [armature, *meshes.values()], job["fbx"])
    for part in job["parts"]:
        export_fbx(out_dir / part["file"], [armature, meshes[part["part_id"]]], job["fbx"])

    files = {job["combined"]: [part["mesh_name"] for part in job["parts"]],
             **{part["file"]: [part["mesh_name"]] for part in job["parts"]}}
    anchored = {part["mesh_name"]: part["anchor_bone"] for part in job["parts"]
                if part.get("anchor_bone")}
    checked = {}
    for file_name, mesh_names in files.items():
        found = read_back(out_dir / file_name, weld_tolerance, exported, anchored)
        problems = []
        if found["armatures"] != [job["armature"]]:
            problems.append(f"armatures are {found['armatures']}")
        if sorted(found["meshes"]) != sorted(mesh_names):
            problems.append(f"meshes are {sorted(found['meshes'])}")
        for name in mesh_names:
            mesh = found["meshes"].get(name)
            if mesh and mesh["weighted_vertex_count"] != mesh["vertex_count"]:
                problems.append(f"{name} has vertices without weight")
            if mesh and mesh["vertex_count"] < expected[name]["vertex_count"]:
                problems.append(f"{name} lost vertices")
            if mesh and name in anchored:
                if mesh["only_bone"] != anchored[name]:
                    problems.append(f"{name} is not wholly bound to its bone {anchored[name]}")
                if not mesh["apart"] <= VERIFY_POSITION_TOLERANCE:
                    problems.append(f"{name} is {mesh['apart']:g} units from where its "
                                    "anchor puts it")
            # Welding snaps to a grid, so on a dense mesh the rounding of a file can
            # change these counts. They decide only where the mesh is not the same
            # vertex by vertex.
            if mesh and not mesh["identical"] and (differences := triangulated_differences(
                    expected[name]["triangulated"], mesh["triangulated"])):
                problems.append(f"{name} is not the assembled mesh: " + ", ".join(differences))
        # A texture the file names must be readable; one it does not name is still
        # written, and reported so that it can be connected by hand.
        problems += [f"material {use['material']} names texture {use['image']}, which "
                     "cannot be read" for use in found["textures"] if use["file"] is None]
        referenced = {(use["material"], use["file"]) for use in found["textures"]}
        in_file = set().union(*(materials_of[name] for name in mesh_names))
        unreferenced = sorted(
            (use["material"], texture["file"], ", ".join(use["inputs"]) or "no shader input")
            for texture in textures for use in texture["used_by"]
            if use["material"] in in_file and (use["material"], texture["file"]) not in referenced)
        checked[file_name] = {**found, "problems": problems, "unreferenced_textures": [
            {"material": material, "file": file, "inputs": inputs}
            for material, file, inputs in unreferenced]}

    result = {"blender": {"version": bpy.app.version_string}, "files": checked,
              "textures": textures, "materials": materials}
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Exported {len(files)} FBX files and a review GLB.")


if __name__ == "__main__":
    main()
