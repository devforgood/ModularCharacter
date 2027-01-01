import json

import pytest

from modularcharacter.core.body_prior_edge_split import (
    BodyPriorEdgeSplitError,
    split_body_prior_boundary_edges,
)
from modularcharacter.core.inspection.files import sha256_file


def _write_fixture(path):
    path.write_text(
        "ply\nformat ascii 1.0\nelement vertex 4\n"
        "property float x\nproperty float y\nproperty float z\n"
        "element face 2\nproperty list uchar int vertex_indices\nend_header\n"
        "0 0 0\n1 0 0\n1 1 0\n0 1 0\n"
        "3 0 1 2\n3 0 2 3\n",
        encoding="ascii",
    )


def _spec(mesh, **overrides):
    data = {
        "schema_version": "1.0",
        "mesh_sha256": sha256_file(mesh),
        "boundary_loops": {"loop_a": [0, 1, 2, 3]},
        "split_locations": {
            "loop_a": [
                {"edge_index": 0, "edge_fraction": 0.25},
                {"edge_index": 0, "edge_fraction": 0.75},
                {"edge_index": 1, "edge_fraction": 0.5},
                {"edge_index": 2, "edge_fraction": 0.5},
            ]
        },
    }
    data.update(overrides)
    return data


def test_splits_boundary_edges_and_maps_samples(tmp_path):
    mesh = tmp_path / "source.ply"
    _write_fixture(mesh)
    spec = tmp_path / "split.json"
    spec.write_text(json.dumps(_spec(mesh)), encoding="utf-8")
    output = tmp_path / "split.ply"

    report = split_body_prior_boundary_edges(
        mesh_path=mesh, split_spec_path=spec, output_path=output
    )

    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False
    assert report["source_vertex_count"] == 4
    assert report["output_vertex_count"] == 10
    assert report["split_face_count"] == 2
    assert len(report["sample_vertex_indices"]["loop_a"]) == 4
    assert len(report["split_boundary_loops"]["loop_a"]) == 8
    assert output.is_file()
    assert (tmp_path / "split.ply.split.json").is_file()


def test_rejects_stale_mesh_hash(tmp_path):
    mesh = tmp_path / "source.ply"
    _write_fixture(mesh)
    spec = tmp_path / "split.json"
    data = _spec(mesh)
    data["mesh_sha256"] = "0" * 64
    spec.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(BodyPriorEdgeSplitError, match="exact mesh"):
        split_body_prior_boundary_edges(
            mesh_path=mesh, split_spec_path=spec, output_path=tmp_path / "out.ply"
        )


def test_rejects_non_boundary_edge(tmp_path):
    mesh = tmp_path / "source.ply"
    _write_fixture(mesh)
    spec = tmp_path / "split.json"
    data = _spec(mesh)
    data["boundary_loops"] = {"loop_a": [0, 2, 3]}
    data["split_locations"] = {
        "loop_a": [{"edge_index": 0, "edge_fraction": 0.5},
                   {"edge_index": 1, "edge_fraction": 0.5},
                   {"edge_index": 2, "edge_fraction": 0.5}]
    }
    spec.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(BodyPriorEdgeSplitError, match="boundary edges"):
        split_body_prior_boundary_edges(
            mesh_path=mesh, split_spec_path=spec, output_path=tmp_path / "out.ply"
        )


def test_rejects_duplicate_fractions_and_preserves_existing_output(tmp_path):
    mesh = tmp_path / "source.ply"
    _write_fixture(mesh)
    spec = tmp_path / "split.json"
    data = _spec(mesh)
    data["split_locations"]["loop_a"][1]["edge_fraction"] = 0.25
    spec.write_text(json.dumps(data), encoding="utf-8")
    output = tmp_path / "out.ply"
    output.write_text("do not overwrite", encoding="ascii")

    with pytest.raises(BodyPriorEdgeSplitError, match="new paths"):
        split_body_prior_boundary_edges(mesh_path=mesh, split_spec_path=spec, output_path=output)


def test_reuses_existing_vertices_for_samples_at_edge_starts(tmp_path):
    mesh = tmp_path / "source.ply"
    _write_fixture(mesh)
    spec = tmp_path / "split.json"
    data = _spec(mesh)
    data["split_locations"]["loop_a"] = [
        {"edge_index": index, "edge_fraction": 0.0} for index in range(4)
    ]
    spec.write_text(json.dumps(data), encoding="utf-8")
    report = split_body_prior_boundary_edges(
        mesh_path=mesh, split_spec_path=spec, output_path=tmp_path / "out.ply"
    )
    assert report["sample_vertex_indices"]["loop_a"] == [0, 1, 2, 3]
    assert report["output_vertex_count"] == report["source_vertex_count"]
    assert report["split_face_count"] == 0
