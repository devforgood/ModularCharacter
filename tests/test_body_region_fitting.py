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


@pytest.mark.parametrize("invalid", [None, [], "bad", 3])
def test_region_landmark_mapping_must_be_non_empty_mapping(invalid):
    with pytest.raises(ValueError, match="region_landmark_ids"):
        summarize_region_deformation(_registration({
            "a": (0, 0, 0), "b": (0, 0, 0), "c": (0, 0, 0)
        }), invalid)


@pytest.mark.parametrize("invalid", [True, float("nan"), float("inf"), "bad", None])
def test_region_limits_reject_invalid_numeric_values(invalid):
    with pytest.raises(ValueError, match="max_mean_displacement"):
        summarize_region_deformation(
            _registration({"a": (0, 0, 0), "b": (0, 0, 0), "c": (0, 0, 0)}),
            {"torso": ["a", "b", "c"]},
            max_mean_displacement=invalid,
        )


def test_min_landmarks_rejects_boolean_and_non_integer():
    for invalid in (True, 2.5, "3"):
        with pytest.raises(ValueError, match="min_landmarks"):
            summarize_region_deformation(
                _registration({"a": (0, 0, 0), "b": (0, 0, 0), "c": (0, 0, 0)}),
                {"torso": ["a", "b", "c"]},
                min_landmarks=invalid,
            )


@pytest.mark.parametrize("invalid", [None, 1, "bad"])
def test_residual_entries_must_be_mappings(invalid):
    with pytest.raises(ValueError, match="residuals must contain mappings"):
        summarize_region_deformation(
            {"residuals": [invalid]}, {"torso": ["a", "b", "c"]}
        )


@pytest.mark.parametrize("invalid", ["0,0,0", (True, 0, 0), ("bad", 0, 0), None])
def test_residual_vectors_reject_malformed_values(invalid):
    with pytest.raises(ValueError):
        summarize_region_deformation(
            {"residuals": [
                {"landmark_id": "a", "residual_vector": invalid, "weight": 1.0}
            ]},
            {"torso": ["a", "b", "c"]},
        )


def test_registration_and_region_inputs_must_have_expected_container_types():
    with pytest.raises(ValueError, match="registration must be a mapping"):
        summarize_region_deformation(None, {"torso": ["a", "b", "c"]})
    with pytest.raises(ValueError, match="landmark IDs must be a sequence"):
        summarize_region_deformation(
            _registration({"a": (0, 0, 0), "b": (0, 0, 0), "c": (0, 0, 0)}),
            {"torso": "abc"},
        )
