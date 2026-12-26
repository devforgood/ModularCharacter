from __future__ import annotations

import pytest

from modularcharacter.core.texture_contamination.evidence import (
    DetectionParameters, EvidenceObservation, analyze_evidence,
)


def observation(view: str, surface: str = "clothing", appearance: str = "skin", **kwargs):
    values = dict(
        view_id=view, source_face_id=12, material_id="shirt",
        u=0.25, v=0.75, surface_label=surface, appearance_label=appearance,
        confidence=0.9,
    )
    values.update(kwargs)
    return EvidenceObservation(**values)


def test_skin_on_clothing_requires_independent_view_agreement():
    report = analyze_evidence([observation("front"), observation("left")], 64, 64)
    assert report["summary"]["findings"] == 1
    assert report["findings"][0]["type"] == "skin_on_clothing"
    assert report["findings"][0]["status"] == "review_required"
    assert report["automatic_approval"] is False


def test_clothing_on_skin_is_reported_in_the_opposite_direction():
    report = analyze_evidence([
        observation("front", "skin", "clothing"),
        observation("right", "skin", "clothing")], 64, 64)
    assert report["findings"][0]["type"] == "clothing_on_skin"


def test_matching_semantics_are_not_contamination():
    report = analyze_evidence([
        observation("front", "clothing", "clothing"),
        observation("left", "clothing", "clothing")], 64, 64)
    assert report["findings"] == []
    assert report["status"] == "completed"


def test_invisible_observations_do_not_count_as_evidence():
    report = analyze_evidence([
        observation("front"), observation("back", visible=False)], 64, 64)
    assert report["findings"] == []
    assert report["summary"]["insufficient_view_texels"] == 1
    assert report["summary"]["invisible_observations_ignored"] == 1


def test_unknown_or_conflicting_semantics_fail_closed():
    report = analyze_evidence([
        observation("front"), observation("left", appearance_label="unknown")], 64, 64)
    assert report["findings"] == []
    assert report["summary"]["ambiguous_texels"] == 1
    assert report["status"] == "review_required"


def test_invalid_uv_mapping_fails_closed():
    report = analyze_evidence([
        observation("front"), observation("left", mapping_valid=False)], 64, 64)
    assert report["findings"] == []
    assert report["summary"]["ambiguous_texels"] == 1


@pytest.mark.parametrize("kwargs", [
    {"u": -0.1}, {"v": 1.1}, {"confidence": 1.1}, {"confidence": float("nan")},
])
def test_invalid_observation_values_are_rejected(kwargs):
    with pytest.raises(ValueError):
        analyze_evidence([observation("front", **kwargs)], 64, 64)


def test_uv_texel_groups_source_faces():
    report = analyze_evidence([
        observation("front"), observation("left", source_face_id=13)], 64, 64)
    assert report["summary"]["uv_texels_examined"] == 1
    assert report["findings"][0]["source_face_ids"] == [12, 13]


def test_invalid_dimensions_and_thresholds_are_rejected():
    with pytest.raises(ValueError):
        analyze_evidence([], 0, 64)
    with pytest.raises(ValueError):
        analyze_evidence([], 64, 64, DetectionParameters(min_confidence=1.1))
