import json

import pytest

from modularcharacter.core.body_prior_edge_split import split_body_prior_boundary_edges
from modularcharacter.core.body_prior_reconstruction import (
    BodyPriorReconstructionError,
    reconstruct_body_prior_seam,
)
from modularcharacter.core.inspection.files import sha256_file


def _write_ply(path):
    vertices = [(0,0,0),(1,0,0),(1,1,0),(0,1,0),(0.5,0.5,-0.2),
                (0,0,0.1),(1,0,0.1),(1,1,0.1),(0,1,0.1),(0.5,0.5,0.3)]
    faces = [(0,1,4),(1,2,4),(2,3,4),(3,0,4),(6,5,9),(7,6,9),(8,7,9),(5,8,9)]
    with path.open("w", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\nproperty float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n")
        for point in vertices:
            stream.write(f"{point[0]} {point[1]} {point[2]}\n")
        for face in faces:
            stream.write(f"3 {face[0]} {face[1]} {face[2]}\n")


def _build_split(tmp_path):
    source = tmp_path / "source.ply"
    _write_ply(source)
    loops = {"loop_a": [0,1,2,3], "loop_b": [5,8,7,6]}
    locations = {
        name: [{"edge_index": i, "edge_fraction": 0.5} for i in range(4)]
        for name in loops
    }
    spec = tmp_path / "split-spec.json"
    spec.write_text(json.dumps({
        "schema_version": "1.0", "mesh_sha256": sha256_file(source),
        "boundary_loops": loops, "split_locations": locations,
    }), encoding="utf-8")
    split_mesh = tmp_path / "split.ply"
    split_body_prior_boundary_edges(mesh_path=source, split_spec_path=spec, output_path=split_mesh)
    return split_mesh, split_mesh.with_suffix(".ply.split.json")


def test_reconstructs_correspondence_samples_into_closed_seam(tmp_path):
    split_mesh, manifest = _build_split(tmp_path)
    output = tmp_path / "reconstructed.ply"
    report = reconstruct_body_prior_seam(
        split_mesh_path=split_mesh, split_manifest_path=manifest,
        output_path=output, max_gap=0.2,
    )
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["correspondence_sample_count"] == 4
    assert report["boundary_ring_vertex_count"] == 8
    assert report["seam_triangle_count"] == 16
    assert output.is_file()
    assert output.with_suffix(".ply.seam.json").is_file()
    assert output.with_suffix(".ply.reconstruction.json").is_file()


def test_rejects_stale_split_manifest(tmp_path):
    split_mesh, manifest = _build_split(tmp_path)
    split_mesh.write_text(split_mesh.read_text(encoding="ascii") + "\n", encoding="ascii")
    with pytest.raises(BodyPriorReconstructionError, match="not bound"):
        reconstruct_body_prior_seam(
            split_mesh_path=split_mesh, split_manifest_path=manifest,
            output_path=tmp_path / "bad.ply", max_gap=0.2,
        )


def test_rejects_invalid_gap_before_writing(tmp_path):
    split_mesh, manifest = _build_split(tmp_path)
    with pytest.raises(BodyPriorReconstructionError, match="max_gap"):
        reconstruct_body_prior_seam(
            split_mesh_path=split_mesh, split_manifest_path=manifest,
            output_path=tmp_path / "bad.ply", max_gap=float("nan"),
        )
