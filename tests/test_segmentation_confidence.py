"""Tests for the confidence score of a segmentation. None of them needs Blender."""
from __future__ import annotations

import pytest

from modularcharacter.core.segmentation.confidence import (
    ConfidenceParameters, band_of, mean_margin, ramp, score_segmentation,
)

SMOOTH = {"irregularity": 20.0, "branch_point_count": 0,
          "edges_by_label_pair": {"body|clothing": 40}}
VIEWS = {"conflicting_area_ratio": 0.0, "unobserved_area_ratio": 0.0}


def score(**overrides) -> dict:
    options = {"unknown_area_ratio": 0.0, "inferred_area_ratio": 0.0,
               "changed_area_ratio": 0.0, "boundary": SMOOTH, "non_manifold_edge_count": 0}
    options.update(overrides)
    return score_segmentation(**options)


def test_ramp_runs_straight_between_its_ends() -> None:
    assert ramp(0.0, 0.02, 0.4) == 1.0 and ramp(0.02, 0.02, 0.4) == 1.0
    assert ramp(0.4, 0.02, 0.4) == 0.0 and ramp(0.9, 0.02, 0.4) == 0.0
    assert ramp(0.21, 0.02, 0.4) == pytest.approx(0.5)


def test_bands_are_the_ones_the_issue_names() -> None:
    assert [band_of(value) for value in (1.0, 0.90, 0.8999, 0.75, 0.7499, 0.50, 0.4999, 0.0)] == [
        "auto_approval_candidate", "auto_approval_candidate",
        "approval_after_verification", "approval_after_verification",
        "retry_or_review", "retry_or_review", "no_auto_approval", "no_auto_approval"]


def test_a_clean_result_scores_in_full_and_says_what_did_not_apply() -> None:
    found = score()
    assert found["score"] == 1.0 and found["meets_threshold"]
    assert found["band"] == "auto_approval_candidate"
    assert found["factors"] == {
        "known_area": 1.0, "evidence_coverage": 1.0, "refinement_stability": 1.0,
        "boundary_shape": 1.0, "topology": 1.0, "view_agreement": None,
        "view_coverage": None, "probability_margin": None, "attribute_preservation": None}


def test_the_score_is_the_product_so_weak_factors_count_together() -> None:
    one = score(unknown_area_ratio=0.05)
    two = score(unknown_area_ratio=0.05, inferred_area_ratio=0.125)
    assert one["score"] == pytest.approx(0.5) and one["weakest_factor"] == "known_area"
    assert two["score"] == pytest.approx(0.25)
    assert two["band"] == "no_auto_approval" and not two["meets_threshold"]


@pytest.mark.parametrize(("overrides", "factor", "value"), [
    ({"changed_area_ratio": 0.21}, "refinement_stability", 0.5),
    ({"boundary": {**SMOOTH, "irregularity": 60.0}}, "boundary_shape", 0.5),
    ({"boundary": {**SMOOTH, "irregularity": 90.0}}, "boundary_shape", 0.0),
    ({"boundary": {**SMOOTH, "branch_point_count": 2}}, "boundary_shape", 0.5),
    ({"non_manifold_edge_count": 3}, "topology", 0.5),
    ({"evidence": {**VIEWS, "conflicting_area_ratio": 0.05}}, "view_agreement", 0.5),
    ({"evidence": {**VIEWS, "unobserved_area_ratio": 0.38}}, "view_coverage", 0.62),
    ({"margin": 0.7}, "probability_margin", 0.7),
    ({"preservation": (True, False)}, "attribute_preservation", 0.0),
    ({"preservation": (True, True)}, "attribute_preservation", 1.0),
])
def test_each_factor(overrides: dict, factor: str, value: float) -> None:
    found = score(**overrides)
    assert found["factors"][factor] == pytest.approx(value)
    assert found["score"] == pytest.approx(value)


def test_three_labels_may_meet_in_a_branching_line() -> None:
    boundary = {**SMOOTH, "branch_point_count": 2,
                "edges_by_label_pair": {"body|clothing": 40, "accessory|clothing": 6}}
    assert score(boundary=boundary)["factors"]["boundary_shape"] == 1.0


def test_a_mesh_of_one_label_has_no_boundary_to_judge() -> None:
    found = score(boundary={"irregularity": None, "branch_point_count": 0,
                            "edges_by_label_pair": {}})
    assert found["factors"]["boundary_shape"] is None and found["score"] == 1.0


def test_a_lost_attribute_leaves_no_confidence_at_all() -> None:
    found = score(preservation=(False,))
    assert found["score"] == 0.0 and found["weakest_factor"] == "attribute_preservation"


def test_the_threshold_is_the_callers() -> None:
    assert not score(changed_area_ratio=0.07)["meets_threshold"]
    assert score(changed_area_ratio=0.07,
                 parameters=ConfidenceParameters(threshold=0.75))["meets_threshold"]
    for wrong in ({"threshold": 1.5}, {"irregularity_zero": 10.0}, {"unknown_area_zero": 0.0},
                  {"branching_factor": 2.0}):
        with pytest.raises(ValueError):
            score(parameters=ConfidenceParameters(**wrong))


def test_mean_margin_weighs_faces_by_area_and_skips_faces_without_evidence() -> None:
    chances = [{"clothing": 0.9, "body": 0.1}, None, {"body": 0.6}, {}]
    assert mean_margin(chances, [1.0, 5.0, 3.0, 2.0]) == pytest.approx((0.8 + 3 * 0.6) / 4)
    assert mean_margin(None, [1.0]) is None
    assert mean_margin([None, None], [1.0, 1.0]) is None
