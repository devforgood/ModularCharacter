"""Tests for conservative region-level body deformation diagnostics."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_region_fitting import summarize_region_deformation


def _registration(vectors):
    return {
        "method": "weighted_rigid_landmark_fit_v1",
        "residuals": [
            {"landmark_id": name, "residual_vector": list(vector), "weight": 1.0}
            for name, vector in vectors.items()
        ],
    }


def test_coherent_region_residuals_produce_unapproved_candidate() -> None:
    result = summarize_region_deformation(
        _registration({
            "a": (0.01, 0.0, 0.0),
            "b": (0.011, 0.0, 0.0),
            "c": (0.009, 0.0, 0.0),
        }),
        {"torso": ["a", "b", "c"]},
        max_mean_displacement=0.05,
        max_residual_spread=0.01,
    )
    region = result["regions"][0]
    assert region["status"] == "candidate"
    assert region["mean_displacement"] == pytest.approx([0.01, 0.0, 0.0])
    assert region["residual_spread"] < 0.002
    assert "candidate_requires_human_approval" in result["limitations"]


def test_incoherent_region_residuals_are_held_for_review() -> None:
    result = summarize_region_deformation(
        _registration({
            "a": (0.0, 0.0, 0.0),
            "b": (0.04, 0.0, 0.0),
            "c": (-0.04, 0.0, 0.0),
        }),
        {"torso": ["a", "b", "c"]},
        max_mean_displacement=0.05,
        max_residual_spread=0.01,
    )
    assert result["regions"][0]["status"] == "needs_review"
    assert "residual_spread_over_limit" in result["regions"][0]["review_reasons"]


def test_large_mean_displacement_is_held_for_review() -> None:
    result = summarize_region_deformation(
        _registration({
            "a": (0.1, 0.0, 0.0),
            "b": (0.101, 0.0, 0.0),
            "c": (0.099, 0.0, 0.0),
        }),
        {"arm": ["a", "b", "c"]},
        max_mean_displacement=0.05,
    )
    assert result["regions"][0]["status"] == "needs_review"
    assert "mean_displacement_over_limit" in result["regions"][0]["review_reasons"]


def test_too_few_landmarks_are_insufficient_not_extrapolated() -> None:
    result = summarize_region_deformation(
        _registration({"a": (0.01, 0.0, 0.0), "b": (0.01, 0.0, 0.0)}),
        {"hand": ["a", "b"]},
    )
    assert result["regions"][0]["status"] == "insufficient_evidence"
    assert result["regions"][0]["mean_displacement"] is None


def test_unknown_or_duplicate_landmarks_fail_closed() -> None:
    with pytest.raises(ValueError, match="unknown"):
        summarize_region_deformation(_registration({"a": (0, 0, 0)}), {"arm": ["a", "b", "c"]})
    with pytest.raises(ValueError, match="duplicate"):
        summarize_region_deformation(
            _registration({"a": (0, 0, 0), "b": (0, 0, 0), "c": (0, 0, 0)}),
            {"arm": ["a", "a", "b", "c"]},
        )
