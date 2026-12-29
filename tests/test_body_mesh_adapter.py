"""Tests for hash-bound explicit mesh region influence adapter."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_mesh_adapter import bind_mesh_region_weights
from modularcharacter.core.body_region_displacement import apply_bounded_region_displacements


ASSET_HASH = "a" * 64
TOPOLOGY_HASH = "b" * 64
MANIFEST = {
    "asset_sha256": ASSET_HASH,
    "topology_sha256": TOPOLOGY_HASH,
    "vertex_count": 3,
}
REGIONS = ["torso", "arm", "foot"]
ADJACENCY = {"torso": ["arm"], "arm": ["torso"], "foot": []}


def _bind(influences, **kwargs):
    return bind_mesh_region_weights(
        MANIFEST,
        expected_asset_sha256=ASSET_HASH,
        expected_topology_sha256=TOPOLOGY_HASH,
        region_ids=REGIONS,
        adjacency=ADJACENCY,
        vertex_region_influences=influences,
        **kwargs,
    )


def test_hash_bound_vertex_influences_are_normalized() -> None:
    result = _bind({
        0: {"torso": 2.0, "arm": 1.0},
        1: {"torso": 1.0},
        2: {"foot": 1.0},
    })
    assert result["mesh_binding"]["vertex_count"] == 3
    assert result["summary"] == {
        "vertex_count": 3,
        "normalized_vertex_count": 3,
        "needs_review_vertex_count": 0,
    }
    assert result["normalized_influences"][0]["weights"] == pytest.approx(
        {"torso": 2 / 3, "arm": 1 / 3}
    )


def test_protected_vertices_are_not_blended() -> None:
    result = _bind(
        {0: {"torso": 1.0}, 1: {"torso": 0.5, "arm": 0.5}, 2: {"foot": 1.0}},
        protected_vertex_indices=[1],
    )
    sample = result["normalized_influences"][1]
    assert sample["status"] == "needs_review"
    assert sample["weights"] == {}
    assert result["summary"]["needs_review_vertex_count"] == 1


def test_unassigned_vertices_are_reported_for_review() -> None:
    result = _bind({0: {"torso": 1.0}, 1: {}, 2: {"foot": 1.0}})
    assert result["normalized_influences"][1]["status"] == "needs_review"
    assert result["summary"]["needs_review_vertex_count"] == 1


def test_more_than_ten_vertices_stay_in_order_and_can_be_displaced() -> None:
    hashes = {"expected_asset_sha256": ASSET_HASH, "expected_topology_sha256": TOPOLOGY_HASH}
    bound = bind_mesh_region_weights(
        {**MANIFEST, "vertex_count": 12}, **hashes, region_ids=REGIONS, adjacency=ADJACENCY,
        vertex_region_influences={
            index: {"torso" if index < 6 else "foot": 1.0} for index in range(12)},
        protected_vertex_indices=[10],
    )
    assert [sample["sample_id"] for sample in bound["normalized_influences"]] == [
        str(index) for index in range(12)]
    moved = apply_bounded_region_displacements(
        [(float(index), 0.0, 0.0) for index in range(12)], bound["mesh_binding"], bound,
        {"torso": (0.0, 0.0, 1.0), "foot": (0.0, 0.0, -1.0)}, **hashes, max_displacement=1.0)
    assert [vertex[2] for vertex in moved["derived_vertices"]] == [
        *[1.0] * 6, *[-1.0] * 4, 0.0, -1.0]


def test_hash_mismatch_fails_before_weight_processing() -> None:
    with pytest.raises(ValueError, match="asset hash"):
        bind_mesh_region_weights(
            {**MANIFEST, "asset_sha256": "c" * 64},
            expected_asset_sha256=ASSET_HASH,
            expected_topology_sha256=TOPOLOGY_HASH,
            region_ids=REGIONS,
            adjacency=ADJACENCY,
            vertex_region_influences={0: {}, 1: {}, 2: {}},
        )
    with pytest.raises(ValueError, match="topology hash"):
        bind_mesh_region_weights(
            {**MANIFEST, "topology_sha256": "c" * 64},
            expected_asset_sha256=ASSET_HASH,
            expected_topology_sha256=TOPOLOGY_HASH,
            region_ids=REGIONS,
            adjacency=ADJACENCY,
            vertex_region_influences={0: {}, 1: {}, 2: {}},
        )


def test_missing_or_out_of_range_vertex_indices_fail_closed() -> None:
    with pytest.raises(ValueError, match="coverage is incomplete"):
        _bind({0: {"torso": 1.0}, 1: {"arm": 1.0}})
    with pytest.raises(ValueError, match="outside the mesh"):
        _bind({0: {"torso": 1.0}, 1: {"arm": 1.0}, 3: {"foot": 1.0}})


def test_invalid_protected_vertex_index_is_rejected() -> None:
    with pytest.raises(ValueError, match="protected vertex indices"):
        _bind(
            {0: {"torso": 1.0}, 1: {"arm": 1.0}, 2: {"foot": 1.0}},
            protected_vertex_indices=[True],
        )


def test_protected_vertex_indices_reject_non_sequences_and_invalid_values() -> None:
    valid = {0: {"torso": 1.0}, 1: {"arm": 1.0}, 2: {"foot": 1.0}}
    for invalid in ("1", b"1", 1):
        with pytest.raises(ValueError, match="must be a sequence"):
            _bind(valid, protected_vertex_indices=invalid)

    for invalid in ([1.5], [True], ["1"], [[1]]):
        with pytest.raises(ValueError, match="must be integers"):
            _bind(valid, protected_vertex_indices=invalid)


def test_protected_vertex_indices_reject_out_of_range_values() -> None:
    valid = {0: {"torso": 1.0}, 1: {"arm": 1.0}, 2: {"foot": 1.0}}
    with pytest.raises(ValueError, match="outside the mesh"):
        _bind(valid, protected_vertex_indices=[3])


def test_vertex_indices_reject_boolean_keys() -> None:
    with pytest.raises(ValueError, match="vertex indices must be integers"):
        _bind({True: {"torso": 1.0}, 0: {"arm": 1.0}, 2: {"foot": 1.0}})


def test_vertex_indices_reject_float_keys() -> None:
    with pytest.raises(ValueError, match="vertex indices must be integers"):
        _bind({0: {"torso": 1.0}, 1.0: {"arm": 1.0}, 2: {"foot": 1.0}})


def test_manifest_vertex_count_must_be_positive_non_boolean_integer() -> None:
    valid = {0: {"torso": 1.0}, 1: {"arm": 1.0}, 2: {"foot": 1.0}}
    for count in (0, -1, True, 3.0):
        with pytest.raises(ValueError, match="positive integer"):
            bind_mesh_region_weights(
                {**MANIFEST, "vertex_count": count},
                expected_asset_sha256=ASSET_HASH,
                expected_topology_sha256=TOPOLOGY_HASH,
                region_ids=REGIONS,
                adjacency=ADJACENCY,
                vertex_region_influences=valid,
            )
