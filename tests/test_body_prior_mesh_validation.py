from __future__ import annotations

from modularcharacter.core.body_prior_mesh_validation import validate_body_prior_mesh_topology


def _write_ply(path, vertices, faces):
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


def test_closed_tetrahedron_has_no_boundary_or_nonmanifold_edges(tmp_path):
    mesh = tmp_path / "tetrahedron.ply"
    _write_ply(mesh, [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)],
               [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["topology"]["topology_valid"] is True
    assert report["topology"]["boundary_edge_count"] == 0
    assert report["topology"]["non_manifold_edge_count"] == 0
    assert report["topology"]["connected_component_count"] == 1


def test_open_patch_reports_boundary_edges_without_rejecting_it(tmp_path):
    mesh = tmp_path / "patch.ply"
    _write_ply(mesh, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["topology_valid"] is True
    assert report["topology"]["boundary_edge_count"] == 3
    assert report["topology"]["non_manifold_edge_count"] == 0


def test_nonmanifold_edge_is_detected(tmp_path):
    mesh = tmp_path / "nonmanifold.ply"
    _write_ply(mesh,
               [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
               [(0, 1, 2), (1, 0, 3), (0, 1, 4)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["topology_valid"] is False
    assert report["topology"]["non_manifold_edge_count"] == 1


def test_duplicate_and_zero_area_faces_are_detected(tmp_path):
    mesh = tmp_path / "invalid.ply"
    _write_ply(mesh,
               [(0, 0, 0), (1, 0, 0), (2, 0, 0), (0, 1, 0)],
               [(0, 1, 3), (3, 1, 0), (0, 1, 2)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["duplicate_face_count"] == 1
    assert report["topology"]["zero_area_face_count"] == 1
    assert report["topology"]["topology_valid"] is False


def test_disconnected_components_and_unused_vertices_are_reported(tmp_path):
    mesh = tmp_path / "disconnected.ply"
    _write_ply(mesh,
               [(0, 0, 0), (1, 0, 0), (0, 1, 0),
                (2, 0, 0), (3, 0, 0), (2, 1, 0), (9, 9, 9)],
               [(0, 1, 2), (3, 4, 5)])
    report = validate_body_prior_mesh_topology(mesh)
    assert report["topology"]["connected_component_count"] == 2
    assert report["topology"]["unused_vertex_count"] == 1
