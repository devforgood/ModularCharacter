from __future__ import annotations

from modularcharacter.body_prior_mesh_validation_cli import main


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


def test_cli_returns_zero_for_open_patch_without_topology_defects(tmp_path, capsys):
    mesh = tmp_path / "patch.ply"
    _write_ply(mesh, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    assert main(["--mesh", str(mesh)]) == 0
    assert '"boundary_edge_count": 3' in capsys.readouterr().out


def test_cli_returns_one_for_nonmanifold_mesh(tmp_path, capsys):
    mesh = tmp_path / "nonmanifold.ply"
    _write_ply(mesh,
               [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1)],
               [(0, 1, 2), (1, 0, 3), (0, 1, 4)])
    assert main(["--mesh", str(mesh)]) == 1
    assert '"topology_valid": false' in capsys.readouterr().out
