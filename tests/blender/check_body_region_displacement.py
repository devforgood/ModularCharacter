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


def main(output: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    source = cube()
    source.data.materials.append(bpy.data.materials.new("TestMaterial"))
    source.vertex_groups.new(name="Root").add([0, 1, 2, 3, 4, 5, 6, 7], 1.0, "REPLACE")
    source_before = [tuple(vertex.co) for vertex in source.data.vertices]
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

    # Fold a top face through the cube to force a normal inversion/degenerate face.
    inverted = [tuple(vertex.co) for vertex in source.data.vertices]
    # A simple cube vertex permutation by coordinate reflection across z=0.
    inverted = [(x, y, -z) for x, y, z in inverted]
    rejected = apply(source, result(inverted))
    assert rejected["status"] == "failed", rejected

    shape = source.shape_key_add(name="Basis")
    shape_mesh = apply(source, result(points))
    assert shape_mesh["status"] == "failed"
    assert shape_mesh["report"]["reason"] == "shape_key_mesh_requires_dedicated_key_block_deformation"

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
    Path(output).write_text(json.dumps({
        "translation": candidate["report"],
        "inversion": rejected["report"],
        "shape_keys": shape_mesh["report"],
        "bad_count": bad_count["report"],
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]))
