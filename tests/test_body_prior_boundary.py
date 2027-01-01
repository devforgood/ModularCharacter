from __future__ import annotations

from modularcharacter.core.body_prior_boundary import discover_body_prior_boundary_loops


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


def test_discovers_closed_boundary_loop_deterministically(tmp_path):
    mesh = tmp_path / "open-patch.ply"
    vertices = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.5, 0.5, 1)]
    faces = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    write_ply(mesh, vertices, faces)

    report = discover_body_prior_boundary_loops(mesh)

    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["closed_loop_count"] == 1
    assert report["rejected_component_count"] == 0
    loop = report["loops"][0]
    assert loop["vertex_count"] == 4
    assert loop["vertex_indices"][0] == min(loop["vertex_indices"])
    assert loop["perimeter"] == 4.0
    assert discover_body_prior_boundary_loops(mesh)["loops"] == report["loops"]


def test_reports_branched_boundary_component_instead_of_guessing_loop(tmp_path):
    mesh = tmp_path / "branched-boundary.ply"
    vertices = [
        (0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0)
    ]
    write_ply(mesh, vertices, [(0, 1, 2), (0, 3, 4)])

    report = discover_body_prior_boundary_loops(mesh)

    assert report["closed_loop_count"] == 0
    assert report["rejected_component_count"] == 1
    assert report["rejected_components"][0]["reason"] == (
        "boundary component is open or branched"
    )
    assert report["rejected_components"][0]["invalid_vertex_degrees"][0] == {
        "vertex_index": 0,
        "degree": 4,
    }


def test_reports_multiple_disconnected_boundary_loops(tmp_path):
    mesh = tmp_path / "two-patches.ply"
    vertices = [
        (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0.5, 0.5, 1),
        (3, 0, 0), (4, 0, 0), (4, 1, 0), (3, 1, 0), (3.5, 0.5, 1),
    ]
    faces = [
        (0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4),
        (5, 6, 9), (6, 7, 9), (7, 8, 9), (8, 5, 9),
    ]
    write_ply(mesh, vertices, faces)

    report = discover_body_prior_boundary_loops(mesh)

    assert report["closed_loop_count"] == 2
    assert report["rejected_component_count"] == 0
    assert report["loops"][0]["perimeter"] == 4.0
    assert report["loops"][1]["perimeter"] == 4.0
