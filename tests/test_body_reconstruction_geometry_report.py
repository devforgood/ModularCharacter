"""Tests for geometry validation aggregation in reconstruction reports."""
from __future__ import annotations

import pytest

from modularcharacter.core.body_reconstruction import (
    assess_region,
    build_assessment_report,
    summarize_geometry_checks,
)


EVIDENCE = [{"kind": "surface_correspondence", "source": "template-fit-v1"}]


def _region():
    return assess_region(
        "left_forearm", 1.0, 1.0, confidence=0.99, evidence=EVIDENCE
    )


def test_geometry_checks_are_combined_and_reasons_deduplicated():
    result = summarize_geometry_checks(
        geometry={"status": "candidate", "review_reasons": []},
        topology={"status": "needs_review", "review_reasons": ["isolated_vertices"]},
        vertex_links={"status": "needs_review", "review_reasons": ["isolated_vertices", "invalid_vertex_links"]},
    )
    assert result == {
        "status": "needs_review",
        "checks": {
            "geometry": {"status": "candidate", "review_reasons": []},
            "topology": {"status": "needs_review", "review_reasons": ["isolated_vertices"]},
            "vertex_links": {"status": "needs_review", "review_reasons": ["invalid_vertex_links", "isolated_vertices"]},
        },
        "review_reasons": ["invalid_vertex_links", "isolated_vertices"],
    }


def test_failed_check_has_precedence_over_review():
    result = summarize_geometry_checks(
        geometry={"status": "needs_review", "review_reasons": ["face_flip"]},
        topology={"status": "failed", "review_reasons": ["invalid_input"]},
    )
    assert result["status"] == "failed"


def test_empty_and_malformed_check_results_are_rejected():
    with pytest.raises(ValueError, match="at least one"):
        summarize_geometry_checks()
    with pytest.raises(ValueError, match="unsupported status"):
        summarize_geometry_checks(geometry={"status": "approved"})
    with pytest.raises(ValueError, match="review_reasons"):
        summarize_geometry_checks(geometry={"status": "candidate", "review_reasons": "bad"})


def test_report_embeds_geometry_checks_and_escalates_region_review():
    region = _region()
    validation = summarize_geometry_checks(
        geometry={"status": "candidate", "review_reasons": []},
        topology={"status": "needs_review", "review_reasons": ["isolated_vertices"]},
    )
    report = build_assessment_report(
        {"asset_id": "asset-0001", "sha256": "0" * 64},
        {"kind": "body_template", "id": "human-v1", "sha256": "1" * 64},
        [region], geometry_validations={"left_forearm": validation},
    )
    assert report["schema_version"] == "1.1"
    assert report["regions"][0]["geometry_validation"] == validation
    assert report["summary"]["review_required"] is True
    assert report["summary"]["review_reasons"] == ["isolated_vertices"]


def test_unknown_region_validation_is_rejected():
    with pytest.raises(ValueError, match="unknown region_id"):
        build_assessment_report({}, {}, [_region()], geometry_validations={"head": {}})
