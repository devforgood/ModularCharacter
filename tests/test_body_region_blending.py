"""Tests for explicit region influence normalization."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_region_blending import normalize_region_blend_weights


ADJACENCY = {
    "torso": ["upper_arm_l", "upper_arm_r"],
    "upper_arm_l": ["torso"],
    "upper_arm_r": ["torso"],
    "foot_l": [],
}


def test_adjacent_influences_are_normalized_without_inventing_regions() -> None:
    result = normalize_region_blend_weights(
        ["torso", "upper_arm_l", "upper_arm_r", "foot_l"],
        ADJACENCY,
        {"boundary_a": {"torso": 2.0, "upper_arm_l": 1.0}},
    )
    sample = result["samples"][0]
    assert sample["status"] == "normalized"
    assert sample["weights"] == pytest.approx({"torso": 2 / 3, "upper_arm_l": 1 / 3})
    assert sample["weight_sum"] == pytest.approx(1.0)
    assert "foot_l" not in sample["weights"]


def test_disconnected_region_influences_fail_closed() -> None:
    result = normalize_region_blend_weights(
        ["torso", "upper_arm_l", "foot_l"],
        {"torso": ["upper_arm_l"], "upper_arm_l": ["torso"], "foot_l": []},
        {"unsafe": {"torso": 1.0, "foot_l": 1.0}},
    )
    sample = result["samples"][0]
    assert sample["status"] == "needs_review"
    assert sample["weights"] == {}
    assert "disconnected_region_influences" in sample["review_reasons"]


def test_protected_joint_or_seam_sample_is_never_blended() -> None:
    result = normalize_region_blend_weights(
        ["torso", "upper_arm_l"],
        {"torso": ["upper_arm_l"], "upper_arm_l": ["torso"]},
        {"joint": {"torso": 0.5, "upper_arm_l": 0.5}},
        protected_sample_ids=["joint"],
    )
    assert result["samples"][0]["status"] == "needs_review"
    assert result["samples"][0]["weights"] == {}
    assert result["samples"][0]["review_reasons"] == ["protected_boundary"]


def test_zero_evidence_is_held_for_review() -> None:
    result = normalize_region_blend_weights(
        ["torso"], {"torso": []}, {"unknown": {"torso": 0.0}}
    )
    assert result["samples"][0]["status"] == "needs_review"
    assert "no_positive_region_evidence" in result["samples"][0]["review_reasons"]


def test_asymmetric_or_unknown_adjacency_is_rejected() -> None:
    with pytest.raises(ValueError, match="symmetric"):
        normalize_region_blend_weights(
            ["torso", "arm"],
            {"torso": ["arm"], "arm": []},
            {"x": {"torso": 1.0}},
        )
    with pytest.raises(ValueError, match="unknown adjacent"):
        normalize_region_blend_weights(
            ["torso"], {"torso": ["missing"]}, {"x": {"torso": 1.0}}
        )


def test_invalid_weights_are_rejected() -> None:
    with pytest.raises(ValueError, match="invalid weight"):
        normalize_region_blend_weights(
            ["torso"], {"torso": []}, {"x": {"torso": float("nan")}}
        )
    with pytest.raises(ValueError, match="invalid weight"):
        normalize_region_blend_weights(
            ["torso"], {"torso": []}, {"x": {"torso": "not-a-number"}}
        )


def test_large_finite_weights_do_not_overflow_normalization() -> None:
    result = normalize_region_blend_weights(
        ["torso", "arm"],
        {"torso": ["arm"], "arm": ["torso"]},
        {"x": {"torso": 1e308, "arm": 1e308}},
    )
    assert result["samples"][0]["weights"] == pytest.approx({"torso": 0.5, "arm": 0.5})
    assert result["samples"][0]["weight_sum"] == pytest.approx(1.0)


def test_invalid_sample_id_is_rejected_before_sorting() -> None:
    with pytest.raises(ValueError, match="sample IDs"):
        normalize_region_blend_weights(["torso"], {"torso": []}, {1: {"torso": 1.0}})
