"""Blender BVH and seam-normal audit for a stitched body-prior PLY.

Run with:
  blender --background --python scripts/body_prior_blender_validate.py -- \
    --mesh stitched-candidate.ply --seam-manifest stitched-candidate.ply.seam.json \
    --result blender-validation.json

The input mesh is imported into a temporary Blender scene and is never saved or
modified on disk. The report is diagnostic only and never grants approval.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def parse_arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--seam-manifest", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--epsilon", type=float, default=1e-6)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    if not math.isfinite(args.epsilon) or args.epsilon < 0:
        raise SystemExit("--epsilon must be finite and non-negative")
    return args


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    args = parse_arguments()
    mesh_path = args.mesh.expanduser().resolve()
    manifest_path = args.seam_manifest.expanduser().resolve()
    result_path = args.result.expanduser().resolve()
    if not mesh_path.is_file() or not manifest_path.is_file():
        raise SystemExit("mesh and seam manifest must exist")
    if result_path in (mesh_path, manifest_path) or result_path.exists():
        raise SystemExit("result must be a new path")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("output_mesh_sha256") != sha256(mesh_path):
        raise SystemExit("seam manifest does not match the exact input mesh")
    seam_start = manifest.get("seam_face_start_index")
    seam_end = manifest.get("seam_face_end_index")
    if type(seam_start) is not int or type(seam_end) is not int:
        raise SystemExit("seam face range is missing from the manifest")

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.wm.ply_import(filepath=str(mesh_path))
    objects = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if len(objects) != 1:
        raise SystemExit("PLY import did not produce exactly one mesh object")

    obj = objects[0]
    mesh = obj.data
    mesh.calc_loop_triangles()
    points = [tuple(vertex.co) for vertex in mesh.vertices]
    triangles = [tuple(triangle.vertices) for triangle in mesh.loop_triangles]
    tree = BVHTree.FromPolygons(
        [Vector(point) for point in points], triangles, epsilon=args.epsilon,
        all_triangles=True,
    )
    raw_pairs = tree.overlap(tree)
    intersections = []
    for first, second in raw_pairs:
        if first >= second:
            continue
        if set(triangles[first]).intersection(triangles[second]):
            continue
        intersections.append((first, second))

    edge_faces = defaultdict(list)
    face_normals = [polygon.normal.copy() for polygon in mesh.polygons]
    for face_index, polygon in enumerate(mesh.polygons):
        vertices = tuple(polygon.vertices)
        for start, end in zip(vertices, vertices[1:] + vertices[:1]):
            edge_faces[tuple(sorted((start, end)))].append(face_index)

    seam_angles = []
    malformed_seam_edges = 0
    for edge, adjacent in edge_faces.items():
        if len(adjacent) != 2:
            continue
        first, second = adjacent
        first_is_seam = seam_start <= first < seam_end
        second_is_seam = seam_start <= second < seam_end
        if first_is_seam == second_is_seam:
            continue
        angle = math.degrees(math.acos(max(
            -1.0, min(1.0, face_normals[first].dot(face_normals[second]))
        )))
        seam_angles.append(angle)

    if seam_end > len(mesh.polygons) or seam_start < 0 or seam_end < seam_start:
        raise SystemExit("seam face range is outside the imported mesh")

    report = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "blender_bvhtree_self_intersection_and_seam_normal_audit_v1",
        "blender_version": bpy.app.version_string,
        "mesh_sha256": sha256(mesh_path),
        "seam_manifest_sha256": sha256(manifest_path),
        "epsilon": args.epsilon,
        "triangle_count": len(triangles),
        "self_intersection_pair_count": len(intersections),
        "self_intersection_face_pairs_sample": [list(pair) for pair in intersections[:100]],
        "seam_face_range": [seam_start, seam_end],
        "seam_boundary_edge_pair_count": len(seam_angles),
        "seam_normal_angle_mean_degrees": (
            sum(seam_angles) / len(seam_angles) if seam_angles else None
        ),
        "seam_normal_angle_max_degrees": max(seam_angles) if seam_angles else None,
        "review_reasons": [
            "BVH overlap pairs sharing a vertex are excluded as adjacent faces",
            "normal-angle metrics are diagnostic and have no universal pass threshold",
            "UVs, materials, skin weights, anatomical coverage and surface fairing are not validated",
            "human review remains mandatory; no approval is granted",
        ],
    }
    result_path.parent.mkdir(parents=True, exist_ok=True)
    with result_path.open("x", encoding="utf-8", newline="\\n") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\\n")


if __name__ == "__main__":
    main()
