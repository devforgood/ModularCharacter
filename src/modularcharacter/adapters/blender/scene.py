"""Scene setup shared by the Blender scripts. Importable only inside Blender."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import bpy
from mathutils.kdtree import KDTree

from modularcharacter.core.formats import IMPORT_EXTENSIONS
from modularcharacter.core.inspection.files import old_fbx_reason
from modularcharacter.core.inspection.topology import topology_stats, weld_by_position
from modularcharacter.core.validation.deformation import measured_bones, skeleton_size


def reset_to_empty_scene() -> None:
    """Discard the startup scene so its objects cannot leak into the results.

    Background mode loads the user's startup file, which by default contains a
    cube, a camera, a light and a material. Factory settings are used instead
    of the user's home file so the result does not depend on local preferences.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_fbx(path: Path, importer: str = "auto") -> str | None:
    """Import an FBX file; return a note when the standard importer was not the one used.

    Blender's standard importer reads binary FBX 7.1 and newer. Older and ASCII
    files go to the newer importer that Blender 4.5 added (`wm.fbx_import`),
    which reads them. The standard one stays the default because the two need
    not give a rig the same bone orientations, and skeleton fingerprints depend
    on those. `importer` forces "standard" or "new"; tests use it.
    """
    reason = old_fbx_reason(path)
    if importer == "standard" or (importer == "auto" and reason is None):
        bpy.ops.import_scene.fbx(filepath=str(path), use_anim=True)
        return None
    if not hasattr(bpy.ops.wm, "fbx_import"):
        raise RuntimeError(
            f"{path.name} cannot be read: {reason or 'the newer FBX importer was asked for'}, "
            f"and Blender {bpy.app.version_string} has only the standard FBX importer, which "
            "reads binary FBX 7.1 and newer. Use Blender 4.5 or newer, or save the file as "
            "binary FBX 7.1 (2011) or newer.")
    before = set(bpy.data.objects)
    bpy.ops.wm.fbx_import(filepath=str(path), use_anim=True)
    if not set(bpy.data.objects) - before:
        raise RuntimeError(f"{path.name} cannot be read: Blender imported nothing from it.")
    return (f"Read with Blender's newer FBX importer because {reason}."
            if reason else "Read with Blender's newer FBX importer.")


def import_asset(path: Path, *, fbx_importer: str = "auto") -> str | None:
    """Import an FBX, OBJ, GLB or glTF file into the current scene.

    Returns a note about how the file was read when that is worth recording.
    """
    ext = path.suffix.lower()
    if ext == ".fbx":
        return import_fbx(path, fbx_importer)
    if ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    elif ext in {".glb", ".gltf"}:
        options = {}
        # Newer importers add an "Icosphere" helper mesh to draw bones with. It is
        # not part of the asset, so turn it off where the option exists.
        if "disable_bone_shape" in bpy.ops.import_scene.gltf.get_rna_type().properties:
            options["disable_bone_shape"] = True
        bpy.ops.import_scene.gltf(filepath=str(path), **options)
    else:
        raise ValueError("Unsupported input: " + ext)
    return None


def export_glb(path: Path, *, use_selection: bool = False) -> None:
    """Write the scene, or the selection, as GLB without animation.

    By default the exporter keeps only the four strongest bone weights of each
    vertex and drops the rest. Parts must keep the weights they had, so all
    influences are exported where the option exists.
    """
    options = {}
    if "export_all_influences" in bpy.ops.export_scene.gltf.get_rna_type().properties:
        options["export_all_influences"] = True
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", use_selection=use_selection,
        export_animations=False, **options,
    )


def export_fbx_with_textures(path: Path, **options) -> None:
    """Write an FBX that holds its textures, so that it does not depend on where the
    files it was made from lie.

    FBX embeds files. An image the session holds without a file on disk (stored in a
    .blend, embedded in the file it was read from, or generated) is written out for
    that first; only this session's images change.
    """
    folder = Path(tempfile.mkdtemp(prefix="textures-"))
    try:
        for number, image in enumerate(bpy.data.images):
            if image.source not in {"FILE", "GENERATED"} or image.type != "IMAGE":
                continue
            if image.filepath and Path(bpy.path.abspath(image.filepath)).is_file():
                continue
            if image.source == "FILE" and image.packed_file is None and not image.has_data:
                continue  # the file is missing and nothing of it was stored
            target = folder / f"{number:03d}_{bpy.path.clean_name(Path(image.name).stem)}.png"
            try:
                image.file_format = "PNG"
                image.save(filepath=str(target))
            except RuntimeError as error:
                print(f"Image {image.name!r} could not be written into {path.name}: {error}")
        bpy.ops.export_scene.fbx(filepath=str(path), path_mode="COPY", embed_textures=True,
                                 **options)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def load_part_file(path: Path) -> list:
    """Bring one part file into the scene and return the objects it added."""
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".blend":
        with bpy.data.libraries.load(str(path)) as (source, target):
            target.objects = list(source.objects)
        for obj in target.objects:
            bpy.context.scene.collection.objects.link(obj)
        # Until this, a linked object's matrix_world is the identity whatever its
        # location and parent say, and code that keeps a mesh in place would move it.
        bpy.context.view_layer.update()
    else:
        import_asset(path)
    return [obj for obj in bpy.data.objects if obj not in before]


def replace_textures(source: Path) -> str | None:
    """Use the textures that `<source name>.textures.json` beside an asset names.

    An FBX file can name its textures by a path that is gone or, worse, holds
    another character's by now. The JSON object has `images`, from the file name
    the asset asks for to a file beside it, and optionally
    `occlusion_roughness_metallic`, one image with these three in red, green and
    blue, which FBX does not carry. Returns a note about what was done.
    """
    listing = source.with_suffix(".textures.json")
    if not listing.is_file():
        return None
    wanted = json.loads(listing.read_text(encoding="utf-8"))
    unknown = set(wanted) - {"images", "occlusion_roughness_metallic"}
    if unknown:
        raise SystemExit(f"{listing.name}: unknown entries {sorted(unknown)}.")

    def load(name: str):
        path = (listing.parent / name).resolve()
        if not path.is_file():
            raise SystemExit(f"{listing.name}: texture not found: {name}")
        return bpy.data.images.load(str(path), check_existing=True)

    replaced = set()
    for image in list(bpy.data.images):
        asked = image.filepath.replace("\\", "/").rpartition("/")[2]
        if asked in wanted.get("images", {}):
            new = load(wanted["images"][asked])
            if new != image:
                new.colorspace_settings.name = image.colorspace_settings.name
                image.user_remap(new)
                bpy.data.images.remove(image)
            replaced.add(asked)
    if missing := sorted(set(wanted.get("images", {})) - replaced):
        raise SystemExit(f"{listing.name}: the asset uses no image named {', '.join(missing)}.")

    if name := wanted.get("occlusion_roughness_metallic"):
        packed = load(name)
        packed.colorspace_settings.name = "Non-Color"
        for material in bpy.data.materials:
            tree = material.node_tree
            shader = next((node for node in tree.nodes if node.type == "BSDF_PRINCIPLED"),
                          None) if tree else None
            if shader is None:
                continue
            picture = tree.nodes.new("ShaderNodeTexImage")
            picture.image = packed
            split = tree.nodes.new("ShaderNodeSeparateColor")
            tree.links.new(picture.outputs["Color"], split.inputs["Color"])
            tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
            tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
    return f"Textures were taken from {listing.name} instead of the paths in the file."


def load_source(source: Path | None) -> str | None:
    """Reset and import `source`; with None, keep the scene Blender already opened.

    Returns the note `import_asset` gives about how the file was read.
    """
    if source is None:
        return None
    if not source.is_file():
        raise SystemExit("Input file not found: " + str(source))
    if source.suffix.lower() not in IMPORT_EXTENSIONS:
        raise SystemExit("Unsupported input format: " + source.suffix)
    reset_to_empty_scene()
    notes = [note for note in (import_asset(source), replace_textures(source)) if note]
    return " ".join(notes) or None


def rounded(values, digits: int = 6) -> list[float]:
    return [round(float(value), digits) for value in values]


def character_size(armature, meshes) -> float:
    """Height of a character in the scene, without bones that are not part of it
    (`measured_bones`)."""
    weighted: set[str] = set()
    for obj in meshes:
        names = {group.index: group.name for group in obj.vertex_groups}
        for vertex in obj.data.vertices:
            weighted.update(names[g.group] for g in vertex.groups if g.weight > 0)
    bones = {bone.name: bone for bone in armature.data.bones if bone.use_deform}
    parents = {name: next((above.name for above in bone.parent_recursive if above.use_deform),
                          None) for name, bone in bones.items()}
    heads = {name: tuple(armature.matrix_world @ bone.head_local)
             for name, bone in bones.items()}
    return skeleton_size([heads[name]
                          for name in sorted(measured_bones(parents, weighted, heads))])


def armature_bones(armature) -> list[dict]:
    """Bones of an armature object as inspection reports list them.

    Skeleton fingerprints are computed from exactly these values, rounded as
    they are here. Every script that fingerprints a skeleton must read it
    through this function, or a value near a quantization boundary can come out
    differently.
    """
    return [
        {
            "name": bone.name,
            "parent": bone.parent.name if bone.parent else None,
            "use_deform": bone.use_deform,
            # Rest transform in armature space.
            "matrix_local": [rounded(row) for row in bone.matrix_local],
        }
        for bone in armature.data.bones
    ]


def shape_key_details(obj) -> list[dict]:
    """What each shape key of a mesh object other than its first, the basis, does.

    moved_vertices counts the vertices the key moves and max_offset is the
    longest move, in world units.
    """
    keys = obj.data.shape_keys
    if not keys:
        return []
    basis = keys.key_blocks[0]
    scale = obj.matrix_world.to_3x3()
    details = []
    for block in keys.key_blocks[1:]:
        offsets = [(scale @ (point.co - basis.data[index].co)).length
                   for index, point in enumerate(block.data)]
        moved = [offset for offset in offsets if offset > 1e-6]
        details.append({
            "name": block.name,
            "value": round(float(block.value), 6),
            "moved_vertices": len(moved),
            "max_offset": round(max(moved, default=0.0), 6),
        })
    return details


def edge_bone_labels(obj) -> list[str | None]:
    """For each edge, the vertex group its first vertex is weighted to most."""
    names = {group.index: group.name for group in obj.vertex_groups}
    dominant = []
    for vertex in obj.data.vertices:
        strongest = max(vertex.groups, key=lambda g: g.weight, default=None)
        dominant.append(names.get(strongest.group) if strongest else None)
    return [dominant[edge.vertices[0]] for edge in obj.data.edges]


def triangles_of(obj) -> list[tuple[int, int, int]]:
    """Vertex indices of the mesh's faces, triangulated."""
    obj.data.calc_loop_triangles()
    return [tuple(triangle.vertices) for triangle in obj.data.loop_triangles]


def triangulated(obj, weld_tolerance: float) -> dict[str, int]:
    """What a file format cannot change about a mesh without changing the mesh.

    Formats split vertices at seams and turn polygons into triangles. The number
    of triangles, and the open and non-manifold edges of those triangles after
    welding vertices by position, stay the same through both.
    """
    world = obj.matrix_world
    mapping = weld_by_position([tuple(world @ vertex.co) for vertex in obj.data.vertices],
                               weld_tolerance)
    triangles = triangles_of(obj)
    welded = topology_stats([tuple(mapping[index] for index in triangle)
                             for triangle in triangles])
    return {"triangle_count": len(triangles),
            "boundary_edge_count": welded["boundary_edge_count"],
            "non_manifold_edge_count": welded["non_manifold_edge_count"]}


def indexed_mesh(obj) -> tuple[list[tuple], list[tuple[int, int, int]]]:
    """World positions and triangles of a mesh object, for `same_indexed_mesh`."""
    world = obj.matrix_world
    return [tuple(world @ vertex.co) for vertex in obj.data.vertices], triangles_of(obj)


TRIANGULATED_LABELS = {"triangle_count": "triangles",
                       "boundary_edge_count": "open boundary edges",
                       "non_manifold_edge_count": "non-manifold edges"}


def triangulated_differences(expected: dict[str, int], found: dict[str, int]) -> list[str]:
    return [f"{found[key]} {label} instead of {expected[key]}"
            for key, label in TRIANGULATED_LABELS.items() if found[key] != expected[key]]


FULL_WEIGHT_TOLERANCE = 1e-3  # as the default weight_sum_tolerance of the validation


def only_bone(obj, armature) -> str | None:
    """The bone every vertex of a mesh follows with its whole weight; None if there is
    no such bone."""
    bone_names = {bone.name for bone in armature.data.bones}
    names = {group.index: group.name for group in obj.vertex_groups if group.name in bone_names}
    found = set()
    for vertex in obj.data.vertices:
        weights = [(names[g.group], g.weight) for g in vertex.groups
                   if g.group in names and g.weight > 0]
        if len(weights) != 1 or abs(weights[0][1] - 1.0) > FULL_WEIGHT_TOLERANCE:
            return None
        found.add(weights[0][0])
    return found.pop() if len(found) == 1 else None


def world_points(obj) -> list[tuple[float, float, float]]:
    world = obj.matrix_world
    return [tuple(world @ vertex.co) for vertex in obj.data.vertices]


def bounds_of(points) -> dict[str, list[float]]:
    return {"min": [round(min(point[axis] for point in points), 6) for axis in range(3)],
            "max": [round(max(point[axis] for point in points), 6) for axis in range(3)]}


def farthest_apart(points, others) -> float:
    """How far the point of either set that is farthest from the other set is from it.

    Formats split and reorder vertices; that leaves this at 0. A mesh that was moved,
    turned or scaled does not, unless it is symmetrical in just that way.
    """
    def one_way(these, those) -> float:
        tree = KDTree(len(those))
        for index, point in enumerate(those):
            tree.insert(point, index)
        tree.balance()
        return max(tree.find(point)[2] for point in these)

    if not points or not others:
        return float("inf")
    return max(one_way(points, others), one_way(others, points))


def world_matrix(obj) -> list[list[float]]:
    return [rounded(row) for row in obj.matrix_world]
