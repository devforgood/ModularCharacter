"""Tests for bounded region displacement field application."""
from __future__ import annotations

import copy

import pytest

from modularcharacter.core.body_region_displacement import apply_bounded_region_displacements


ASSET = "a" * 64
TOPOLOGY = "b" * 64
BINDING = {"asset_sha256": ASSET, "topology_sha256": TOPOLOGY, "vertex_count": 3}
INFLUENCES = {
    "mesh_binding": BINDING,
    "normalized_influences": [
        {"sample_id": "0", "status": "normalized", "weights": {"torso": 1.0}},
        {"sample_id": "1", "status": "normalized", "weights": {"torso": 0.5, "arm": 0.5}},
        {"sample_id": "2", "status": "needs_review", "weights": {}, "review_reasons": ["protected_boundary"]},
    ],
}


def _apply(vertices=None, influences=None, displacements=None, **kwargs):
    return apply_bounded_region_displacements(
        vertices if vertices is not None else [(0, 0, 0), (1, 0, 0), (2, 0, 0)],
        BINDING,
        influences if influences is not None else INFLUENCES,
        displacements if displacements is not None else {
            "torso": (0.02, 0, 0), "arm": (0, 0.02, 0),
        },
        expected_asset_sha256=ASSET,
        expected_topology_sha256=TOPOLOGY,
        max_displacement=kwargs.pop("max_displacement", 0.05),
        **kwargs,
    )


def test_applies_weighted_region_displacements_and_holds_protected_vertex():
    original = [(0, 0, 0), (1, 0, 0), (2, 0, 0)]
    snapshot = copy.deepcopy(original)
    result = _apply(vertices=original)
    assert result["status"] == "needs_review"
    assert result["derived_vertices"][0] == pytest.approx([0.02, 0, 0])
    assert result["derived_vertices"][1] == pytest.approx([1.01, 0.01, 0])
    assert result["derived_vertices"][2] == [2, 0, 0]
    assert result["summary"]["moved_vertex_count"] == 2
    assert result["summary"]["needs_review_vertex_count"] == 1
    assert original == snapshot


def test_all_normalized_vertices_produce_unapproved_candidate():
    influences = {
        "mesh_binding": BINDING,
        "normalized_influences": [
            {"sample_id": str(i), "status": "normalized", "weights": {"torso": 1.0}}
            for i in range(3)
        ],
    }
    result = _apply(influences=influences)
    assert result["status"] == "candidate"
    assert result["summary"]["moved_vertex_count"] == 3
    assert "candidate_requires_blender_geometry_checks_and_human_approval" in result["limitations"]


def test_zero_displacement_is_reported_without_moving_vertices():
    result = _apply(displacements={"torso": (0, 0, 0), "arm": (0, 0, 0)})
    assert result["derived_vertices"][0] == [0, 0, 0]
    assert result["summary"]["moved_vertex_count"] == 0
    assert result["status"] == "needs_review"


@pytest.mark.parametrize("displacement", [(0.06, 0, 0), (float("nan"), 0, 0), (float("inf"), 0, 0)])
def test_invalid_or_over_limit_region_displacement_is_rejected(displacement):
    with pytest.raises(ValueError, match="finite|exceeds"):
        _apply(displacements={"torso": displacement, "arm": (0, 0, 0)})


def test_mesh_hash_mismatch_is_rejected():
    with pytest.raises(ValueError, match="asset hash"):
        apply_bounded_region_displacements(
            [(0, 0, 0)] * 3,
            {**BINDING, "asset_sha256": "c" * 64},
            INFLUENCES,
            {"torso": (0.01, 0, 0)},
            expected_asset_sha256=ASSET,
            expected_topology_sha256=TOPOLOGY,
            max_displacement=0.05,
        )


def test_wrong_influence_binding_or_vertex_order_is_rejected():
    with pytest.raises(ValueError, match="influence binding"):
        _apply(influences={**INFLUENCES, "mesh_binding": {**BINDING, "vertex_count": 4}})
    bad = {**INFLUENCES, "normalized_influences": list(INFLUENCES["normalized_influences"])}
    bad["normalized_influences"][0] = {**bad["normalized_influences"][0], "sample_id": "1"}
    with pytest.raises(ValueError, match="order/ID"):
        _apply(influences=bad)


def test_invalid_weights_and_missing_region_delta_are_rejected():
    bad = {**INFLUENCES, "normalized_influences": list(INFLUENCES["normalized_influences"])}
    bad["normalized_influences"][0] = {
        "sample_id": "0", "status": "normalized", "weights": {"torso": 0.4}
    }
    with pytest.raises(ValueError, match="sum to one"):
        _apply(influences=bad)
    with pytest.raises(ValueError, match="missing displacement"):
        _apply(displacements={"torso": (0.01, 0, 0)})


def test_vertex_count_and_max_displacement_contract_are_enforced():
    with pytest.raises(ValueError, match="coordinate count"):
        _apply(vertices=[(0, 0, 0)])
    for limit in (0, -1, True, float("nan")):
        with pytest.raises(ValueError, match="max_displacement"):
            _apply(max_displacement=limit)
