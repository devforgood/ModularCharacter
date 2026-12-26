"""Deterministic tests for conservative body-template landmark registration."""
from __future__ import annotations

import math

import pytest

from modularcharacter.core.body_registration import register_template_landmarks


def _landmarks(points):
    return [
        {"landmark_id": name, "position": list(point), "confidence": 1.0}
        for name, point in points.items()
    ]


TEMPLATE = {
    "a": (0.0, 0.0, 0.0),
    "b": (1.0, 0.0, 0.0),
    "c": (0.0, 1.0, 0.0),
    "d": (0.0, 0.0, 1.0),
}


def test_rigid_fit_recovers_rotation_and_translation_without_scaling() -> None:
    # Source is template rotated -90 degrees around Z and translated by (4, -2, 3).
    source = {
        "a": (4.0, -2.0, 3.0),
        "b": (4.0, -3.0, 3.0),
        "c": (5.0, -2.0, 3.0),
        "d": (4.0, -2.0, 4.0),
    }
    result = register_template_landmarks(_landmarks(TEMPLATE), _landmarks(source))
    assert result["status"] == "registered"
    assert result["method"] == "weighted_rigid_landmark_fit_v1"
    assert result["scale_applied"] == 1.0
    assert result["rms_error"] == pytest.approx(0.0, abs=1e-9)
    matrix = result["transform_source_to_template"]
    assert matrix[0][3] == pytest.approx(-2.0, abs=1e-9)
    assert matrix[1][3] == pytest.approx(-4.0, abs=1e-9)
    assert matrix[2][3] == pytest.approx(-3.0, abs=1e-9)


def test_fit_reports_residual_and_routes_over_limit_to_review() -> None:
    source = {**TEMPLATE, "d": (0.0, 0.0, 1.2)}
    result = register_template_landmarks(
        _landmarks(TEMPLATE), _landmarks(source), max_rms_error=0.01
    )
    assert result["status"] == "needs_review"
    assert result["rms_error"] > 0.01
    assert len(result["residuals"]) == 4


def test_low_confidence_landmark_is_rejected() -> None:
    source = _landmarks(TEMPLATE)
    source[0]["confidence"] = 0.1
    with pytest.raises(ValueError, match="min_confidence"):
        register_template_landmarks(_landmarks(TEMPLATE), source)


@pytest.mark.parametrize("source,template,message", [
    (_landmarks({"a": (0, 0, 0), "b": (1, 0, 0)}),
     _landmarks({"a": (0, 0, 0), "b": (1, 0, 0)}), "at least three"),
    (_landmarks({"a": (0, 0, 0), "b": (1, 0, 0), "c": (2, 0, 0)}),
     _landmarks({"a": (0, 0, 0), "b": (1, 0, 0), "c": (2, 0, 0)}), "collinear"),
    (_landmarks({"a": (0, 0, 0), "b": (1, 0, 0), "c": (0, 1, 0)}),
     _landmarks({"a": (0, 0, 0), "b": (1, 0, 0), "x": (0, 1, 0)}), "IDs"),
])
def test_degenerate_or_unpaired_landmarks_fail_closed(source, template, message) -> None:
    with pytest.raises(ValueError, match=message):
        register_template_landmarks(template, source)


def test_duplicate_ids_and_non_finite_coordinates_are_rejected() -> None:
    duplicate = _landmarks(TEMPLATE) + [_landmarks(TEMPLATE)[0]]
    with pytest.raises(ValueError, match="duplicate"):
        register_template_landmarks(duplicate, _landmarks(TEMPLATE))
    invalid = _landmarks(TEMPLATE)
    invalid[0]["position"][0] = math.inf
    with pytest.raises(ValueError, match="finite"):
        register_template_landmarks(_landmarks(TEMPLATE), invalid)
