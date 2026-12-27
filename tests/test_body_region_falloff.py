"""Tests for mesh-geodesic smooth region falloff."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_region_falloff import generate_geodesic_region_falloff


REGIONS = ["torso", "arm"]
ADJACENCY = {"torso": ["arm"], "arm": ["torso"]}


def _run(**overrides):
    args = {
        "vertex_count": 5,
        "mesh_edges": [(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0)],
        "region_ids": REGIONS,
        "region_adjacency": ADJACENCY,
        "seed_vertex_influences": {0: {"torso": 1.0}, 4: {"arm": 1.0}},
        "falloff_radius": 3.0,
    }
    args.update(overrides)
    return generate_geodesic_region_falloff(**args)


def test_geodesic_smoothstep_produces_normalized_overlapping_region_weights():
    result = _run()
    assert result["status"] == "candidate"
    samples = result["normalized_influences"]
    assert samples[0]["weights"] == pytest.approx({"torso": 1.0})
    assert samples[4]["weights"] == pytest.approx({"arm": 1.0})
    assert samples[2]["status"] == "normalized"
    assert samples[2]["weights"]["torso"] == pytest.approx(0.5)
    assert samples[2]["weights"]["arm"] == pytest.approx(0.5)
    assert all(sample["weight_sum"] == pytest.approx(1.0) for sample in samples)


def test_protected_vertex_is_a_barrier_and_is_held_for_review():
    result = _run(protected_vertex_indices=[2])
    samples = result["normalized_influences"]
    assert samples[2]["status"] == "needs_review"
    assert samples[2]["weights"] == {}
    assert samples[1]["weights"] == pytest.approx({"torso": 1.0})
    assert samples[3]["weights"] == pytest.approx({"arm": 1.0})
    assert result["status"] == "needs_review"


def test_vertices_outside_radius_are_not_extrapolated():
    result = _run(
        vertex_count=6,
        mesh_edges=[(0, 1, 1.0), (1, 2, 1.0), (2, 3, 1.0), (3, 4, 1.0), (4, 5, 1.0)],
        seed_vertex_influences={0: {"torso": 1.0}},
        falloff_radius=2.0,
        region_ids=["torso"],
        region_adjacency={"torso": []},
    )
    assert result["normalized_influences"][2]["status"] == "needs_review"
    assert result["normalized_influences"][3]["status"] == "needs_review"


@pytest.mark.parametrize("radius", [0, -1, True, float("nan"), float("inf"), "bad"])
def test_invalid_radius_is_rejected(radius):
    with pytest.raises(ValueError, match="falloff_radius"):
        _run(falloff_radius=radius)


def test_invalid_edges_and_seed_values_fail_closed():
    with pytest.raises(ValueError, match="duplicate mesh edge"):
        _run(mesh_edges=[(0, 1, 1.0), (1, 0, 1.0)])
    with pytest.raises(ValueError, match="outside the mesh"):
        _run(seed_vertex_influences={9: {"torso": 1.0}})
    with pytest.raises(ValueError, match="strengths"):
        _run(seed_vertex_influences={0: {"torso": 2.0}})


def test_unknown_region_and_protected_seed_are_rejected():
    with pytest.raises(ValueError, match="unknown region"):
        _run(seed_vertex_influences={0: {"head": 1.0}})
    with pytest.raises(ValueError, match="protected vertices"):
        _run(seed_vertex_influences={2: {"torso": 1.0}}, protected_vertex_indices=[2])


def test_invalid_edge_lengths_and_indices_are_rejected():
    with pytest.raises(ValueError, match="edge length"):
        _run(mesh_edges=[(0, 1, 0.0)])
    with pytest.raises(ValueError, match="index is outside the mesh"):
        _run(mesh_edges=[(0, 8, 1.0)])
