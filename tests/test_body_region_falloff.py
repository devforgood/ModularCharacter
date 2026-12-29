"""Tests for mesh-geodesic smooth region falloff."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_mesh_adapter import bind_region_falloff
from modularcharacter.core.body_region_displacement import apply_bounded_region_displacements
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


ASSET = "a" * 64
TOPOLOGY = "b" * 64
HASHES = {"expected_asset_sha256": ASSET, "expected_topology_sha256": TOPOLOGY}


def _line(count, length=1.0):
    return [(index, index + 1, length) for index in range(count - 1)]


def _bind(falloff, vertex_count):
    return bind_region_falloff(
        {"asset_sha256": ASSET, "topology_sha256": TOPOLOGY, "vertex_count": vertex_count},
        falloff, **HASHES)


def _moved(falloff, displacements):
    """How far each vertex of a line goes along Z."""
    count = falloff["vertex_count"]
    bound = _bind(falloff, count)
    result = apply_bounded_region_displacements(
        [(float(index), 0.0, 0.0) for index in range(count)], bound["mesh_binding"], bound,
        {region: (0.0, 0.0, amount) for region, amount in displacements.items()},
        **HASHES, max_displacement=1.0)
    return [vertex[2] for vertex in result["derived_vertices"]]


def _largest_step(values):
    return max(abs(second - first) for first, second in zip(values, values[1:], strict=False))


def test_displacement_fades_to_nothing_at_the_radius():
    falloff = _run(
        vertex_count=9, mesh_edges=_line(9), region_ids=["torso"], region_adjacency={"torso": []},
        seed_vertex_influences={0: {"torso": 1.0}}, falloff_radius=5.0)
    assert _moved(falloff, {"torso": 1.0}) == pytest.approx(
        [1.0, 0.896, 0.648, 0.352, 0.104, 0.0, 0.0, 0.0, 0.0])


def test_two_regions_that_move_alike_do_not_sag_between_their_seeds():
    falloff = _run(falloff_radius=4.0)
    assert _moved(falloff, {"torso": 0.5, "arm": 0.5}) == pytest.approx([0.5] * 5)


def test_seeds_of_different_strength_give_the_larger_influence():
    falloff = _run(
        vertex_count=8, mesh_edges=_line(8), falloff_radius=6.0,
        seed_vertex_influences={0: {"torso": 1.0}, 7: {"torso": 0.1}, 3: {"arm": 0.5}})
    fourth = falloff["normalized_influences"][4]
    # Vertex 7 is nearer to vertex 4, vertex 0 gives it more: 1 * 7/27 against 0.1 * 1/2.
    assert fourth["weights"]["torso"] * fourth["influence_strength"] == pytest.approx(7 / 27)


@pytest.mark.parametrize("displacements", [
    {"torso": 1.0, "arm": 0.0}, {"torso": 0.0, "arm": 1.0}, {"torso": 1.0, "arm": -1.0}])
def test_displacement_is_continuous_along_the_surface(displacements):
    """On the same line cut finer, steps between neighbours shrink; a jump would stay."""
    def step(parts):
        count = 12 * parts + 1
        return _largest_step(_moved(_run(
            vertex_count=count, mesh_edges=_line(count, 1.0 / parts), falloff_radius=6.0,
            seed_vertex_influences={
                0: {"torso": 1.0}, 7 * parts: {"torso": 0.1}, 3 * parts: {"arm": 0.5}},
        ), displacements))

    assert step(40) < step(4) / 8


def test_more_than_ten_vertices_stay_in_vertex_order():
    falloff = _run(
        vertex_count=12, mesh_edges=_line(12), protected_vertex_indices=[10],
        seed_vertex_influences={0: {"torso": 1.0}, 11: {"arm": 1.0}}, falloff_radius=20.0)
    samples = falloff["normalized_influences"]
    assert [sample["sample_id"] for sample in samples] == [str(index) for index in range(12)]
    assert samples[10]["status"] == "needs_review"
    assert samples[10]["influence_strength"] == 0.0
    assert samples[11]["weights"] == {"arm": 1.0}


def test_binding_refuses_another_mesh_and_other_data():
    falloff = _run()
    with pytest.raises(ValueError, match="vertex count"):
        _bind(falloff, 6)
    with pytest.raises(ValueError, match="generate_geodesic_region_falloff"):
        _bind({**falloff, "method": "something_else"}, 5)
    with pytest.raises(ValueError, match="asset hash"):
        bind_region_falloff(
            {"asset_sha256": "c" * 64, "topology_sha256": TOPOLOGY, "vertex_count": 5},
            falloff, **HASHES)


@pytest.mark.parametrize("strength", [-0.1, 1.1, True, float("nan"), "1", None])
def test_displacement_refuses_an_invalid_influence_strength(strength):
    falloff = _run()
    falloff["normalized_influences"][1]["influence_strength"] = strength
    with pytest.raises(ValueError, match="influence strength"):
        _moved(falloff, {"torso": 0.1, "arm": 0.1})
