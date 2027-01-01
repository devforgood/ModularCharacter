from __future__ import annotations

import pytest

from modularcharacter.core.body_prior_correspondence import (
    BodyPriorLoopCorrespondenceError,
    resample_and_correspond_body_prior_loops,
)


def test_resamples_different_vertex_counts_and_finds_cyclic_alignment():
    loop_a = [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)]
    loop_b = [(2, 2, 0.1), (0, 2, 0.1), (0, 0, 0.1), (2, 0, 0.1)]

    report = resample_and_correspond_body_prior_loops(loop_a, loop_b)

    assert report["sample_count"] == 4
    assert report["loop_a_vertex_count"] == 4
    assert report["loop_b_vertex_count"] == 4
    assert report["rms_gap"] == pytest.approx(0.1)
    assert report["max_gap"] == pytest.approx(0.1)
    assert report["status"] == "needs_review"
    assert report["approval_ready"] is False


def test_resamples_loops_with_different_vertex_counts():
    loop_a = [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0)]
    loop_b = [
        (0, 0, 0.05), (1, 0, 0.05), (2, 0, 0.05),
        (2, 2, 0.05), (0, 2, 0.05),
    ]

    report = resample_and_correspond_body_prior_loops(loop_a, loop_b)

    assert report["sample_count"] == 5
    assert len(report["loop_a_samples"]) == 5
    assert len(report["loop_b_samples"]) == 5
    assert len(report["loop_a_edge_locations"]) == 5
    assert len(report["loop_b_edge_locations"]) == 5
    assert report["rms_gap"] == pytest.approx(0.05)


def test_rejects_zero_length_edges():
    with pytest.raises(BodyPriorLoopCorrespondenceError, match="zero-length"):
        resample_and_correspond_body_prior_loops(
            [(0, 0, 0), (0, 0, 0), (1, 0, 0)],
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
        )


def test_rejects_non_finite_points():
    with pytest.raises(BodyPriorLoopCorrespondenceError, match="finite"):
        resample_and_correspond_body_prior_loops(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
            [(0, 0, 0), (1, 0, 0), (float("nan"), 1, 0)],
        )


def test_explicit_sample_count_is_bounded():
    with pytest.raises(BodyPriorLoopCorrespondenceError, match="sample_count"):
        resample_and_correspond_body_prior_loops(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
            [(0, 0, 0), (1, 0, 0), (0, 1, 0)],
            sample_count=2,
        )
