"""Blender background-mode fit of a body mesh to a template's landmarks.

Normally started by `python -m modularcharacter body-fit`; see docs/BODY_FIT.md. Reads the
one mesh of the source file, solves the displacement in world space, applies it to a copy,
and writes the copy as OBJ, a .blend with source and copy, and the measurements. The source
file is not changed. Decides nothing beyond what the core says.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.body_region_displacement import (  # noqa: E402
    create_bounded_displacement_candidate,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    load_part_file,
    reset_to_empty_scene,
    triangles_of,
    world_points,
)
from modularcharacter.core.body_candidate import (  # noqa: E402
    CandidateError,
    Surface,
    candidate_moves,
)
from modularcharacter.core.body_fit import fit_body  # noqa: E402

LISTED = 50      # of faces a check names
WRITTEN_TOLERANCE = 1e-5


def surface_of(obj) -> Surface:
    return Surface(world_points(obj), [tuple(face.vertices) for face in obj.data.polygons],
                   triangles_of(obj))


def attributes(obj) -> dict:
    """What moving vertices must leave as it is."""
    mesh = obj.data
    return {
        "uvs": [(layer.name, [tuple(item.uv) for item in layer.data]) for layer in mesh.uv_layers],
        "materials": ([slot.material.name if slot.material else None
                       for slot in obj.material_slots],
                      [face.material_index for face in mesh.polygons]),
        "vertex_weights": ([group.name for group in obj.vertex_groups],
                           [[(entry.group, entry.weight) for entry in vertex.groups]
                            for vertex in mesh.vertices]),
        "colour_attributes": [(layer.name, [tuple(item.color) for item in layer.data])
                              for layer in mesh.color_attributes]}


def geometry_of(checked: dict) -> dict:
    found = dict(checked.get("geometry") or {})
    found.pop("protected_vertex_indices", None)
    for name in ("flipped_face_indices", "degenerate_face_indices", "self_intersection_pairs"):
        if name in found:
            entries = found.pop(name)
            found[name] = entries[:LISTED]
            found[name.replace("_indices", "").replace("_pairs", "_pair") + "_count"] = len(entries)
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    reset_to_empty_scene()
    # Read as `assemble` reads the source of a candidate: the vertices have to be the same.
    meshes = [obj for obj in load_part_file(Path(job["source"])) if obj.type == "MESH"]

    def refuse(message: str, **more) -> None:
        args.result.write_text(json.dumps({"failed": message, **more}), encoding="utf-8")

    if len(meshes) != 1:
        return refuse(f"The source file must hold one mesh, found {len(meshes)}.")
    # World space, so that the limits mean the same whatever the object's scale.
    body = meshes[0].copy()
    body.data = meshes[0].data.copy()
    body.animation_data_clear()
    body.parent = None
    body.constraints.clear()
    body.modifiers.clear()
    if body.data.shape_keys is None:
        body.data.transform(meshes[0].matrix_world)
    body.matrix_world = Matrix.Identity(4)
    body.name = "body_source"
    bpy.context.scene.collection.objects.link(body)
    bpy.context.view_layer.update()
    source = surface_of(body)
    edges = [tuple(edge.vertices) for edge in body.data.edges]

    topology = Path(job["output_dir"]) / "topology.json"
    topology.write_text(json.dumps({
        "vertex_count": len(source.points), "edges": sorted(tuple(sorted(e)) for e in edges),
        "polygons": source.polygons}, separators=(",", ":")), encoding="utf-8", newline="\n")
    hashes = {"asset_sha256": job["source_sha256"],
              "topology_sha256": hashlib.sha256(topology.read_bytes()).hexdigest()}
    try:
        displacement, report = fit_body(source.points, edges, source.triangles, job["inputs"],
                                        **hashes)
    except ValueError as error:
        return refuse(f"The mesh cannot be fitted: {error}.")
    report["topology_sha256"] = hashes["topology_sha256"]

    made = create_bounded_displacement_candidate(
        body, displacement, expected_asset_sha256=hashes["asset_sha256"],
        expected_topology_sha256=hashes["topology_sha256"],
        protected_vertex_indices=job["inputs"]["protected_vertex_indices"],
        max_edge_displacement_delta=job["inputs"]["limits"].get("max_edge_displacement_delta"))
    report["blender_geometry"] = geometry_of(made["report"])
    if made["object"] is None:
        return refuse(f"The candidate failed a check: {made['report']['reason']}.", report=report)
    candidate = made["object"]
    candidate.name = "body_candidate"
    if not report["vertices"]["moved"]:
        args.result.write_text(json.dumps({"report": report}), encoding="utf-8")
        return None
    kept, now = attributes(body), attributes(candidate)
    report["preservation"] = {name: kept[name] == now[name] for name in kept}
    if not all(report["preservation"].values()):
        return refuse("The candidate lost attributes of the source.", report=report)

    # For the eye: both bodies in one file, the source hidden.
    for obj in [obj for obj in bpy.data.objects if obj not in (body, candidate)]:
        bpy.data.objects.remove(obj)
    body.hide_set(True)
    folder = Path(job["output_dir"])
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "review.blend"), compress=True)
    bpy.ops.object.select_all(action="DESELECT")
    candidate.select_set(True)
    bpy.context.view_layer.objects.active = candidate
    path = folder / "candidate.obj"
    bpy.ops.wm.obj_export(filepath=str(path), export_selected_objects=True,
                          export_materials=False)

    # Read again what the next stage will read.
    wanted = displacement["derived_vertices"]
    [written] = load_part_file(path)
    bpy.context.view_layer.update()
    try:
        moves = candidate_moves(Surface(wanted, source.polygons, source.triangles),
                                surface_of(written))
    except CandidateError as error:
        return refuse(f"The written candidate is not the mesh that was made: {error}.",
                      report=report)
    off = max(max(abs(value) for value in move) for move in moves)
    report["written_position_error"] = off
    size = max(max(axis) - min(axis) for axis in zip(*source.points, strict=True))
    if off > WRITTEN_TOLERANCE * max(size, 1.0):
        return refuse(f"The written candidate is up to {off:g} units off.", report=report)
    args.result.write_text(json.dumps({"report": report}), encoding="utf-8")
    return None


main()
