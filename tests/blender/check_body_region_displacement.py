"""Focused geometry checks for bounded displacement candidates, run by Blender."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from modularcharacter.adapters.blender.body_region_displacement import (  # noqa: E402
    create_bounded_displacement_candidate,
)


def cube():
    bpy.ops.mesh.primitive_cube_add()
    obj = bpy.context.object
    obj.name = "SourceCube"
    return obj


ASSET_HASH = "a" * 64
TOPOLOGY_HASH = "b" * 64


def result(points, status="candidate"):
    return {
        "status": status,
        "mesh_binding": {
            "asset_sha256": ASSET_HASH,
            "topology_sha256": TOPOLOGY_HASH,
            "vertex_count": 8,
        },
        "derived_vertices": points,
    }


def apply(source, displacement, **kwargs):
    return create_bounded_displacement_candidate(
        source, displacement,
        expected_asset_sha256=ASSET_HASH,
        expected_topology_sha256=TOPOLOGY_HASH,
        **kwargs,
    )


def intersecting_triangle_fixture():
    mesh = bpy.data.meshes.new("IntersectionFixture")
    mesh.from_pydata(
        [(-1, -1, 0), (1, -1, 0), (0, 1, 0),
         (-1, -1, 1), (1, -1, 1), (0, 1, 1)],
        [],
        [(0, 1, 2), (3, 4, 5)],
    )
    obj = bpy.data.objects.new("IntersectionFixture", mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def main(output: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    source = cube()
    source.data.materials.append(bpy.data.materials.new("TestMaterial"))
    root_group = source.vertex_groups.new(name="Root")
    root_group.add([0, 1, 2, 3], 0.75, "REPLACE")
    root_group.add([4, 5, 6, 7], 0.25, "REPLACE")
    uv_layer = source.data.uv_layers.new(name="FixtureUV")
    for loop_index, _loop in enumerate(source.data.loops):
        uv_layer.data[loop_index].uv = (loop_index / max(1, len(source.data.loops)), 0.5)
    source_before = [tuple(vertex.co) for vertex in source.data.vertices]
    uv_before = [tuple(item.uv) for item in uv_layer.data]
    weights_before = [root_group.weight(index) for index in range(8)]
    points = [tuple(vertex.co + __import__("mathutils").Vector((0.0, 0.0, 0.05)))
              for vertex in source.data.vertices]
    candidate = apply(source, result(points))
    assert candidate["status"] == "candidate", candidate
    derived = candidate["object"]
    assert derived is not source and derived.data is not source.data
    assert [tuple(vertex.co) for vertex in source.data.vertices] == source_before
    assert len(derived.data.polygons) == len(source.data.polygons)
    assert len(derived.vertex_groups) == len(source.vertex_groups)
    assert len(derived.material_slots) == len(source.material_slots)
    assert [tuple(item.uv) for item in derived.data.uv_layers["FixtureUV"].data] == uv_before
    derived_root = derived.vertex_groups["Root"]
    assert [derived_root.weight(index) for index in range(8)] == weights_before

    # Fold a top face through the cube to force a normal inversion/degenerate face.
    inverted = [tuple(vertex.co) for vertex in source.data.vertices]
    # A simple cube vertex permutation by coordinate reflection across z=0.
    inverted = [(x, y, -z) for x, y, z in inverted]
    rejected = apply(source, result(inverted))
    assert rejected["status"] == "failed", rejected

    bad_count = apply(
        source, {"status": "candidate", "mesh_binding": {
            "asset_sha256": ASSET_HASH, "topology_sha256": TOPOLOGY_HASH,
            "vertex_count": 7}, "derived_vertices": points})
    assert bad_count["status"] == "failed"
    bad_hash = apply(source, {**result(points), "mesh_binding": {
        **result(points)["mesh_binding"], "asset_sha256": "c" * 64}})
    assert bad_hash["report"]["reason"] == "mesh_asset_hash_mismatch"

    protected = apply(source, result(points), protected_vertex_indices=[0])
    assert protected["status"] == "failed"
    assert protected["report"]["reason"] == "protected_boundary_drift"
    protected_ok = apply(source, result(source_before), protected_vertex_indices=[0])
    assert protected_ok["status"] == "candidate"

    uneven = list(points)
    uneven[0] = (uneven[0][0] + 0.1, uneven[0][1], uneven[0][2])
    discontinuous = apply(
        source, result(uneven), max_edge_displacement_delta=0.01)
    assert discontinuous["status"] == "failed"
    assert discontinuous["report"]["reason"] == "edge_displacement_discontinuity"

    source.shape_key_add(name="Basis")
    shape_mesh = apply(source, result(points))
    assert shape_mesh["status"] == "failed"
    assert shape_mesh["report"]["reason"] == "shape_key_mesh_requires_dedicated_key_block_deformation"

    intersection_source = intersecting_triangle_fixture()
    original_intersection_points = [
        tuple(vertex.co) for vertex in intersection_source.data.vertices
    ]
    crossing_points = list(original_intersection_points)
    crossing_points[3] = (-1, -1, -1)
    intersection_result = {
        "status": "candidate",
        "mesh_binding": {
            "asset_sha256": ASSET_HASH,
            "topology_sha256": TOPOLOGY_HASH,
            "vertex_count": 6,
        },
        "derived_vertices": crossing_points,
    }
    self_crossing = create_bounded_displacement_candidate(
        intersection_source,
        intersection_result,
        expected_asset_sha256=ASSET_HASH,
        expected_topology_sha256=TOPOLOGY_HASH,
    )
    assert self_crossing["status"] == "failed", self_crossing
    assert "self_intersection" in self_crossing["report"]["reason"]
    assert self_crossing["report"]["geometry"]["self_intersection_pair_count"] > 0
    assert [tuple(vertex.co) for vertex in intersection_source.data.vertices] == original_intersection_points

    # A mesh that crosses itself as its author made it: moving it whole adds no crossing,
    # and one more crossing beside the old one is still found.
    layered = bpy.data.meshes.new("AlreadyCrossing")
    layered.from_pydata(
        [(-1, -1, 0), (1, -1, 0), (0, 1, 0), (-1, -1, -1), (1, -1, 1), (0, 1, 1),
         (-1, -1, 3), (1, -1, 3), (0, 1, 3)],
        [], [(0, 1, 2), (3, 4, 5), (6, 7, 8)])
    already = bpy.data.objects.new("AlreadyCrossing", layered)
    bpy.context.scene.collection.objects.link(already)

    def moved(points):
        return apply(already, {**result(points), "mesh_binding": {
            **result(points)["mesh_binding"], "vertex_count": 9}})

    as_made = [tuple(vertex.co) for vertex in layered.vertices]
    kept = moved([(x, y, z + 0.05) for x, y, z in as_made])
    assert kept["status"] == "candidate", kept
    counted = kept["report"]["geometry"]
    assert counted["self_intersection_pair_count"] == 0
    assert counted["source_self_intersection_pair_count"] == 1
    assert counted["kept_self_intersection_pair_count"] == 1
    added = moved(as_made[:6] + [(-1, -1, -0.5), (1, -1, 3), (0, 1, 3)])
    assert added["status"] == "failed", added
    assert "self_intersection" in added["report"]["reason"]
    assert all(2 in pair["triangle_indices"]
               for pair in added["report"]["geometry"]["self_intersection_pairs"])

    Path(output).write_text(json.dumps({
        "translation": candidate["report"],
        "inversion": rejected["report"],
        "shape_keys": shape_mesh["report"],
        "bad_count": bad_count["report"],
        "self_intersection": self_crossing["report"],
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
