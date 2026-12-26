"""Pure-Python tests for conservative body-region assessment."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_reconstruction import (
    assess_candidate_region,
    assess_region,
    build_assessment_report,
)


EVIDENCE = [{"kind": "surface_correspondence", "source": "template-fit-v1"}]


def assess(**overrides):
    values = {
        "region_id": "left_forearm",
        "expected_area": 1.0,
        "observed_area": 1.0,
        "confidence": 0.99,
        "evidence": EVIDENCE,
    }
    values.update(overrides)
    return assess_region(**values)


def test_complete_region_meets_configured_coverage_threshold() -> None:
    result = assess(observed_area=0.96, min_coverage=0.95)
    assert result["status"] == "complete"
    assert result["coverage_ratio"] == pytest.approx(0.96)
    assert result["unexplained_missing_area"] == pytest.approx(0.04)


def test_partial_region_is_not_silently_accepted() -> None:
    result = assess(observed_area=0.6)
    assert result["status"] == "partial"
    assert result["review_reasons"] == ["body_region_incomplete"]


def test_fully_clothing_occluded_region_is_not_called_intentionally_internal() -> None:
    result = assess(observed_area=0.0, clothing_occluded_area=1.0,
                    evidence=[{"kind": "garment_occlusion", "source": "raycast-v1"}])
    assert result["status"] == "clothing_occluded"
    assert result["unexplained_missing_area"] == 0.0


def test_unexplained_absence_is_missing_geometry() -> None:
    result = assess(observed_area=0.0,
                    evidence=[{"kind": "topology", "source": "mesh-analysis-v1"}])
    assert result["status"] == "missing_geometry"


def test_intentionally_internal_surface_is_separate_from_missing_geometry() -> None:
    result = assess(observed_area=0.0, intentionally_internal_area=1.0,
                    evidence=[{"kind": "internal_surface", "source": "profile-v1"}])
    assert result["status"] == "intentionally_internal"
    assert result["review_reasons"] == []


@pytest.mark.parametrize("confidence,evidence", [
    (None, EVIDENCE),
    (0.2, EVIDENCE),
    (0.99, []),
])
def test_weak_or_absent_evidence_fails_closed(confidence, evidence) -> None:
    result = assess(confidence=confidence, evidence=evidence)
    assert result["status"] == "insufficient_evidence"
    assert result["coverage_ratio"] == pytest.approx(1.0)
    assert result["review_reasons"] == ["region_classification_not_supported"]


@pytest.mark.parametrize("overrides", [
    {"expected_area": 0.0},
    {"expected_area": -1.0},
    {"observed_area": -0.1},
    {"observed_area": 0.8, "clothing_occluded_area": 0.3},
    {"confidence": 1.1},
    {"min_coverage": -0.1},
])
def test_invalid_measurements_are_rejected(overrides) -> None:
    with pytest.raises(ValueError):
        assess(**overrides)


def test_report_summarizes_regions_and_requires_review_for_uncertain_regions() -> None:
    complete = assess(region_id="head")
    missing = assess(region_id="left_hand", observed_area=0.0)
    report = build_assessment_report(
        {"asset_id": "asset-0001", "sha256": "0" * 64},
        {"kind": "body_template", "id": "human-v1", "sha256": "1" * 64},
        [complete, missing],
    )
    assert report["summary"] == {
        "region_count": 2,
        "review_required": True,
        "review_reasons": ["unexplained_body_surface_missing"],
    }


def test_report_rejects_duplicate_region_ids_and_empty_regions() -> None:
    with pytest.raises(ValueError, match="at least one"):
        build_assessment_report({}, {}, [])
    region = assess()
    with pytest.raises(ValueError, match="unique"):
        build_assessment_report({}, {}, [region, region])


def test_candidate_assessment_is_bound_to_candidate_mesh_and_expected_region():
    source_region = assess(region_id="left_hand", observed_area=0.55)
    candidate = assess_candidate_region(
        source_region, "a" * 64, observed_area=0.98,
        confidence=0.97, evidence=[{"kind": "surface_correspondence", "source": "candidate-fit-v2"}],
    )
    report = build_assessment_report(
        {"asset_id": "asset-0001", "sha256": "0" * 64},
        {"kind": "body_template", "id": "human-v1", "sha256": "1" * 64},
        [source_region], candidate_assessments={"left_hand": candidate},
    )
    assert report["regions"][0]["candidate_assessment"]["status"] == "complete"
    assert report["summary"]["review_required"] is False


def test_candidate_assessment_rejects_stale_mesh_hash_and_incomplete_coverage():
    source_region = assess(region_id="left_hand", observed_area=0.55)
    stale = assess_candidate_region(
        source_region, "a" * 64, observed_area=0.98,
        confidence=0.97, evidence=EVIDENCE,
    )
    with pytest.raises(ValueError, match="current candidate mesh"):
        build_assessment_report(
            {"asset_id": "asset-0001", "sha256": "0" * 64},
            {"kind": "body_template", "id": "human-v1", "sha256": "1" * 64},
            [source_region], candidate_assessments={"left_hand": {**stale, "candidate_mesh_sha256": "b" * 64}},
        )
    incomplete = assess_candidate_region(
        source_region, "a" * 64, observed_area=0.7,
        confidence=0.97, evidence=EVIDENCE,
    )
    report = build_assessment_report(
        {"asset_id": "asset-0001", "sha256": "0" * 64},
        {"kind": "body_template", "id": "human-v1", "sha256": "1" * 64},
        [source_region], candidate_assessments={"left_hand": incomplete},
    )
    assert report["regions"][0]["candidate_assessment"]["status"] == "partial"
    assert report["summary"]["review_required"] is True
