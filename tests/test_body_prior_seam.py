from __future__ import annotations

import json

import pytest

from modularcharacter.core.body_prior_mesh_validation import (
    _triangles_intersect,
    validate_body_prior_mesh_topology,
)
from modularcharacter.core.body_prior_seam import BodyPriorSeamError, stitch_body_prior_boundary_loops
from modularcharacter.core.inspection.files import sha256_file


def write_ply(path, vertices, faces):
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for point in vertices:
            stream.write(f"{point[0]} {point[1]} {point[2]}\n")
        for face in faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")


def fixture(tmp_path, gap=0.2):
    mesh = tmp_path / "shell.ply"
    vertices = [(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0.5,0.5,-0.2),
                (0,0,0.1),(1,0,0.1),(1,1,0.1),(0,1,0.1),(0.5,0.5,0.3)]
    faces = [(0,1,4),(1,2,4),(2,3,4),(3,0,4),(6,5,9),(7,6,9),(8,7,9),(5,8,9)]
    write_ply(mesh, vertices, faces)
    spec = tmp_path / "seam.json"
    spec.write_text(json.dumps({"schema_version":"1.0","mesh_sha256":sha256_file(mesh),
        "boundary_loops":{"loop_a":[0,1,2,3],"loop_b":[5,6,7,8]},"max_gap":gap}), encoding="utf-8")
    return mesh, spec


def test_stitches_loops_and_writes_unapproved_manifest(tmp_path):
    mesh, spec = fixture(tmp_path)
    output = tmp_path / "stitched.ply"
    report = stitch_body_prior_boundary_loops(mesh_path=mesh, seam_spec_path=spec, output_path=output)
    assert report["status"] == "needs_review" and report["approval_ready"] is False
    assert report["seam_triangle_count"] == 8
    assert report["min_observed_gap"] <= report["mean_observed_gap"] <= report["max_observed_gap"]
    assert report["gap_standard_deviation"] >= 0
    assert report["seam_boundary_normal_angle_max_degrees"] is not None
    assert output.is_file() and output.with_suffix(".ply.seam.json").is_file()
    topology = validate_body_prior_mesh_topology(output)["topology"]
    assert topology["boundary_edge_count"] == 0 and topology["non_manifold_edge_count"] == 0
    assert topology["topology_valid"] is True


def test_rejects_stale_mesh_hash(tmp_path):
    mesh, spec = fixture(tmp_path)
    mesh.write_text(mesh.read_text(encoding="ascii") + "\n", encoding="ascii")
    with pytest.raises(BodyPriorSeamError, match="not bound"):
        stitch_body_prior_boundary_loops(mesh_path=mesh, seam_spec_path=spec, output_path=tmp_path/"out.ply")


def test_stitches_unequal_boundary_loops_with_zipper_triangulation(tmp_path):
    mesh = tmp_path / "unequal.ply"
    lower = [(0,0,0),(1,0,0),(1,1,0),(0,1,0)]
    upper = [(0,0,0.1),(0.7,0,0.1),(1,0.7,0.1),(0.5,1,0.1),(0,0.7,0.1)]
    vertices = [*lower, (0.5,0.5,-0.2), *upper, (0.5,0.5,0.3)]
    faces = [(i,(i+1)%4,4) for i in range(4)]
    faces.extend((5+(i+1)%5,5+i,10) for i in range(5))
    write_ply(mesh, vertices, faces)
    spec = tmp_path / "unequal-seam.json"
    spec.write_text(json.dumps({
        "schema_version":"1.0", "mesh_sha256":sha256_file(mesh),
        "boundary_loops":{"loop_a":[0,1,2,3],"loop_b":[5,6,7,8,9]}, "max_gap":0.5,
    }), encoding="utf-8")
    output = tmp_path / "unequal-stitched.ply"
    report = stitch_body_prior_boundary_loops(mesh_path=mesh, seam_spec_path=spec, output_path=output)
    assert report["seam_triangle_count"] == 9
    assert report["boundary_loop_vertex_count"] == 4
    assert report["boundary_loop_vertex_counts"] == {"loop_a":4,"loop_b":5}
    topology = validate_body_prior_mesh_topology(output)["topology"]
    assert topology["boundary_edge_count"] == 0
    assert topology["non_manifold_edge_count"] == 0
    assert topology["topology_valid"] is True


def test_rejects_excessive_gap_without_output(tmp_path):
    mesh, spec = fixture(tmp_path, 0.01)
    output = tmp_path / "out.ply"
    with pytest.raises(BodyPriorSeamError, match="exceeds max_gap"):
        stitch_body_prior_boundary_loops(mesh_path=mesh, seam_spec_path=spec, output_path=output)
    assert not output.exists()


def test_rejects_non_boundary_edge(tmp_path):
    mesh, spec = fixture(tmp_path)
    data = json.loads(spec.read_text(encoding="utf-8"))
    data["boundary_loops"]["loop_a"] = [0, 1, 4, 3]
    data["mesh_sha256"] = sha256_file(mesh)
    spec.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BodyPriorSeamError, match="boundary edge"):
        stitch_body_prior_boundary_loops(mesh_path=mesh, seam_spec_path=spec, output_path=tmp_path/"out.ply")


def test_topology_audit_detects_non_adjacent_triangle_intersection(tmp_path):
    mesh = tmp_path / "crossing.ply"
    vertices = [(-1,-1,0),(1,-1,0),(0,1,0),(0,-0.5,-1),(0,-0.5,1),(0,0.8,0)]
    write_ply(mesh, vertices, [(0,1,2),(3,4,5)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["self_intersection_pair_count"] == 1
    assert report["topology"]["topology_valid"] is False


def test_topology_audit_does_not_flag_separated_triangles(tmp_path):
    mesh = tmp_path / "separated.ply"
    vertices = [(0,0,0),(1,0,0),(0,1,0),(0,0,2),(1,0,2),(0,1,2)]
    write_ply(mesh, vertices, [(0,1,2),(3,4,5)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["self_intersection_pair_count"] == 0


def test_triangle_sat_separates_coplanar_disjoint_triangles():
    left=((0.,0.,0.),(1.,0.,0.),(0.,1.,0.))
    right=((2.,0.,0.),(3.,0.,0.),(2.,1.,0.))
    assert _triangles_intersect(left,right,1e-10) is False


def test_triangle_sat_detects_coplanar_overlapping_triangles():
    left=((0.,0.,0.),(2.,0.,0.),(0.,2.,0.))
    right=((.5,.5,0.),(2.,.5,0.),(.5,2.,0.))
    assert _triangles_intersect(left,right,1e-10) is True
