"""Find where a character's head is, and which mesh object shows its face.

Run inside Blender (src/modularcharacter/face_cli.py does that). Without a job
the head is placed from the meshes alone, near their top
(core/face_repair/regions.py), so no rig is needed; the objects near it are
listed, most vertices first. That is often the hair. With a job, which gives
the box a face was found in and the view it was found from, rays are cast
through the box and the objects they hit first are counted; where they hit
places a closer view of the face. Nothing is saved
to the asset.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.core.face_repair.regions import head_frame_from_top  # noqa: E402

SAMPLED_POINTS = 20000
RAYS = 24          # per side of the face box
FACE_FRAME = 1.7   # side of the closer view, in sides of the face box


def meshes() -> list:
    return [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons]


def place_head() -> dict:
    graph = bpy.context.evaluated_depsgraph_get()
    points = {}
    for obj in meshes():
        mesh = obj.evaluated_get(graph).data
        flat = numpy.empty(len(mesh.vertices) * 3)
        mesh.vertices.foreach_get("co", flat)
        world = numpy.array(obj.matrix_world)
        points[obj.name] = flat.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    every = numpy.concatenate(list(points.values())) if points else numpy.empty((0, 3))
    frame = head_frame_from_top(every[::max(1, len(every) // SAMPLED_POINTS)].tolist())
    if frame is None:
        return {"status": "failed", "reason": "head_not_placed", "frame": None,
                "object": None, "candidates": []}
    near = [{"object": name, "vertices_near_head": int(
        (numpy.linalg.norm(found - numpy.array(frame["center"]), axis=1)
         < frame["size"] / 2.0).sum())} for name, found in points.items()]
    near = sorted((entry for entry in near if entry["vertices_near_head"]),
                  key=lambda entry: (-entry["vertices_near_head"], entry["object"]))
    return {"status": "completed" if near else "failed",
            "reason": None if near else "no_mesh_at_the_head", "frame": frame,
            "object": near[0]["object"] if near else None, "candidates": near}


def objects_in_box(job: dict) -> dict:
    """What rays through a box of a view hit first, as the view shows it."""
    toward = Vector(job["direction"]).normalized()
    right = Vector((0.0, 0.0, 1.0)).cross(toward).normalized()
    up = toward.cross(right)
    center, scale, size = Vector(job["frame"]["center"]), job["frame"]["size"], job["size"]
    left, top, far, bottom = job["box"]
    wanted = {obj.name for obj in meshes()}
    graph = bpy.context.evaluated_depsgraph_get()
    hits: dict[str, int] = {}
    depths = []
    for row in range(RAYS):
        for column in range(RAYS):
            x = left + (far - left) * (column + 0.5) / RAYS
            y = top + (bottom - top) * (row + 0.5) / RAYS
            origin = (center + right * (x / size - 0.5) * scale + up * (0.5 - y / size) * scale
                      + toward * scale * 2.0)
            found, place, _, _, obj, _ = bpy.context.scene.ray_cast(graph, origin, -toward)
            if found and obj.name in wanted:
                hits[obj.name] = hits.get(obj.name, 0) + 1
                depths.append((place - center).dot(toward))
    result = {"hits": dict(sorted(hits.items(), key=lambda item: (-item[1], item[0]))),
              "frame": None}
    if depths:
        # Half a face behind its surface, so that views from the sides centre on it too.
        side = max(far - left, bottom - top) / size * scale
        x, y = (left + far) / 2.0, (top + bottom) / 2.0
        middle = (center + right * (x / size - 0.5) * scale + up * (0.5 - y / size) * scale
                  + toward * (float(numpy.median(depths)) - side / 2.0))
        result["frame"] = {"center": [round(value, 6) for value in middle],
                           "size": round(side * FACE_FRAME, 6), "method": "found_face"}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
    else:
        load_source(args.input)
    result = (objects_in_box(json.loads(args.job.read_text(encoding="utf-8"))) if args.job
              else place_head())
    args.output.write_text(json.dumps(result), encoding="utf-8")


main()
