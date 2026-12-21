"""Scene setup shared by the Blender scripts. Importable only inside Blender."""
from __future__ import annotations

from pathlib import Path

import bpy

from modularcharacter.core.formats import IMPORT_EXTENSIONS


def reset_to_empty_scene() -> None:
    """Discard the startup scene so its objects cannot leak into the results.

    Background mode loads the user's startup file, which by default contains a
    cube, a camera, a light and a material. Factory settings are used instead
    of the user's home file so the result does not depend on local preferences.
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)


def import_asset(path: Path) -> None:
    """Import an FBX, OBJ, GLB or glTF file into the current scene."""
    ext = path.suffix.lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path), use_anim=True)
    elif ext == ".obj":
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


def load_source(source: Path | None) -> None:
    """Reset and import `source`; with None, keep the scene Blender already opened."""
    if source is None:
        return
    if not source.is_file():
        raise SystemExit("Input file not found: " + str(source))
    if source.suffix.lower() not in IMPORT_EXTENSIONS:
        raise SystemExit("Unsupported input format: " + source.suffix)
    reset_to_empty_scene()
    import_asset(source)


def rounded(values, digits: int = 6) -> list[float]:
    return [round(float(value), digits) for value in values]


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


def world_matrix(obj) -> list[list[float]]:
    return [rounded(row) for row in obj.matrix_world]
