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



def test_rigid_fit_recovers_arbitrary_axis_rotation_and_preserves_scale() -> None:
    axis_length = math.sqrt(14.0)
    ux, uy, uz = 1.0 / axis_length, 2.0 / axis_length, 3.0 / axis_length
    angle = 0.73
    cosine, sine = math.cos(angle), math.sin(angle)
    one_minus = 1.0 - cosine
    rotation = [
        [cosine + ux * ux * one_minus,
         ux * uy * one_minus - uz * sine,
         ux * uz * one_minus + uy * sine],
        [uy * ux * one_minus + uz * sine,
         cosine + uy * uy * one_minus,
         uy * uz * one_minus - ux * sine],
        [uz * ux * one_minus - uy * sine,
         uz * uy * one_minus + ux * sine,
         cosine + uz * uz * one_minus],
    ]
    translation = (2.5, -4.0, 1.25)
    template = {
        "a": (0.0, 0.0, 0.0),
        "b": (1.7, 0.2, -0.1),
        "c": (-0.3, 1.2, 0.4),
        "d": (0.1, -0.5, 1.8),
        "e": (1.1, 0.7, 1.3),
    }
    # Invert the known rigid transform to create source-space landmarks.
    source = {}
    for name, point in template.items():
        shifted = tuple(point[i] - translation[i] for i in range(3))
        source[name] = tuple(
            sum(rotation[j][i] * shifted[j] for j in range(3))
            for i in range(3)
        )

    result = register_template_landmarks(_landmarks(template), _landmarks(source))
    matrix = result["transform_source_to_template"]
    assert result["rms_error"] == pytest.approx(0.0, abs=1e-9)
    assert result["scale_applied"] == 1.0
    for name, point in source.items():
        fitted = tuple(
            sum(matrix[row][column] * point[column] for column in range(3))
            + matrix[row][3]
            for row in range(3)
        )
        assert fitted == pytest.approx(template[name], abs=1e-9)
    # A rigid rotation must remain orthonormal with determinant +1 (no reflection).
    for row in range(3):
        for column in range(3):
            dot = sum(matrix[row][k] * matrix[column][k] for k in range(3))
            assert dot == pytest.approx(1.0 if row == column else 0.0, abs=1e-9)

def test_reflection_is_not_applied_as_a_mirror_transform() -> None:
    mirrored = {
        name: (-point[0], point[1], point[2])
        for name, point in TEMPLATE.items()
    }
    result = register_template_landmarks(
        _landmarks(TEMPLATE), _landmarks(mirrored)
    )
    matrix = result["transform_source_to_template"]
    rotation = [row[:3] for row in matrix[:3]]
    determinant = (
        rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
        - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
        + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
    )
    assert determinant == pytest.approx(1.0, abs=1e-9)
    assert result["rms_error"] > 0.1


def test_scale_difference_is_reported_not_fitted() -> None:
    scaled_source = {
        name: tuple(component * 1.5 for component in point)
        for name, point in TEMPLATE.items()
    }
    result = register_template_landmarks(
        _landmarks(TEMPLATE), _landmarks(scaled_source)
    )
    assert result["scale_applied"] == 1.0
    assert result["rms_error"] > 0.1


@pytest.mark.parametrize("invalid", ["not landmarks", b"landmarks", 3, None])
def test_landmark_collections_must_be_sequences(invalid):
    with pytest.raises(ValueError, match="landmarks must be a sequence"):
        register_template_landmarks(invalid, _landmarks(TEMPLATE))


@pytest.mark.parametrize("invalid", [None, "bad", 3, object()])
def test_landmark_entries_must_be_mappings(invalid):
    with pytest.raises(ValueError, match="landmarks must contain mappings"):
        register_template_landmarks([invalid], [invalid])


@pytest.mark.parametrize("kwargs, message", [
    ({"min_confidence": True}, "min_confidence"),
    ({"min_confidence": float("nan")}, "min_confidence"),
    ({"min_confidence": "bad"}, "min_confidence"),
    ({"max_rms_error": True}, "max_rms_error"),
    ({"max_rms_error": float("inf")}, "max_rms_error"),
    ({"max_rms_error": "bad"}, "max_rms_error"),
])
def test_registration_rejects_invalid_numeric_thresholds(kwargs, message):
    with pytest.raises(ValueError, match=message):
        register_template_landmarks(
            _landmarks(TEMPLATE), _landmarks(TEMPLATE), **kwargs
        )


@pytest.mark.parametrize("position", [
    "0,0,0", (True, 0, 0), ("bad", 0, 0), (0, 0), None,
])
def test_registration_rejects_malformed_landmark_positions(position):
    source = _landmarks(TEMPLATE)
    source[0]["position"] = position
    with pytest.raises(ValueError):
        register_template_landmarks(_landmarks(TEMPLATE), source)


def test_registration_rejects_boolean_landmark_confidence():
    source = _landmarks(TEMPLATE)
    source[0]["confidence"] = True
    with pytest.raises(ValueError, match="invalid confidence"):
        register_template_landmarks(_landmarks(TEMPLATE), source)


def test_landmarks_left_out_of_the_fit_keep_their_whole_residual() -> None:
    fixed = {"a": (0, 0, 0), "b": (1, 0, 0), "c": (0, 1, 0)}
    template = [{"landmark_id": name, "position": place, "confidence": 1.0}
                for name, place in {**fixed, "off": (1, 1, 0)}.items()]
    source = [{"landmark_id": name, "position": place, "confidence": 1.0}
              for name, place in {**fixed, "off": (1, 1, 0.5)}.items()]
    result = register_template_landmarks(template, source, fit_landmark_ids=list(fixed))
    assert (result["landmark_count"], result["fit_landmark_count"]) == (4, 3)
    assert result["rms_error"] == pytest.approx(0.0, abs=1e-9)
    [off] = [item for item in result["residuals"] if item["landmark_id"] == "off"]
    assert off["residual_vector"] == pytest.approx([0.0, 0.0, -0.5])
    for wrong, message in ((["a", "b"], "at least three"), (["a", "b", "x"], "unknown"),
                           ("abc", "sequence of strings")):
        with pytest.raises(ValueError, match=message):
            register_template_landmarks(template, source, fit_landmark_ids=wrong)
