"""Tests for the optional, model-agnostic body-prior provider contract."""
from __future__ import annotations

import math
from types import MappingProxyType

import pytest

from modularcharacter.core.body_prior import (
    BodyPriorFitRequest,
    BodyPriorFitResult,
    BodyPriorModelInfo,
    BodyPriorMeshArtifact,
    BodyPriorProvider,
)

SHA = "a" * 64
TEMPLATE_SHA = "b" * 64


def model_info(**overrides):
    values = {
        "provider_id": "test.mock",
        "model_id": "mock-human",
        "model_version": "1.0",
        "artifact_sha256": SHA,
        "license_status": "review_required",
        "supported_devices": ("cpu",),
    }
    values.update(overrides)
    return BodyPriorModelInfo(**values)


def request(**overrides):
    values = {
        "source_sha256": SHA,
        "template_profile_sha256": TEMPLATE_SHA,
        "coordinate_system": "blender_z_up_neg_y_forward",
        "unit_scale": 1.0,
        "landmarks": {"pelvis": (0.0, 0.0, 0.0), "neck": (0.0, 0.0, 1.0)},
    }
    values.update(overrides)
    return BodyPriorFitRequest(**values)


def result(**overrides):
    values = {
        "model": model_info(),
        "status": "fitted",
        "coordinate_system": "blender_z_up_neg_y_forward",
        "source_sha256": SHA,
        "template_profile_sha256": TEMPLATE_SHA,
        "confidence": 0.92,
        "parameters": {"height_scale": 1.0},
        "joints": {"pelvis": (0.0, 0.0, 0.0)},
    }
    values.update(overrides)
    return BodyPriorFitResult(**values)


def test_model_metadata_requires_exact_artifact_hash():
    with pytest.raises(ValueError, match="SHA-256"):
        model_info(artifact_sha256="not-a-hash")


def test_model_metadata_does_not_assume_license_is_verified():
    assert model_info().license_status == "review_required"


def test_request_rejects_hash_mismatch_shape_and_invalid_unit_scale():
    with pytest.raises(ValueError, match="SHA-256"):
        request(source_sha256="bad")
    with pytest.raises(ValueError, match="unit_scale"):
        request(unit_scale=0.0)
    with pytest.raises(ValueError, match="exactly three"):
        request(landmarks={"pelvis": (0.0, 1.0)})


@pytest.mark.parametrize("position", [(math.nan, 0.0, 0.0), (math.inf, 0.0, 0.0)])
def test_request_rejects_non_finite_landmarks(position):
    with pytest.raises(ValueError, match="finite"):
        request(landmarks={"pelvis": position})


def test_request_defaults_to_cpu():
    assert request().device == "cpu"


def test_fitted_result_requires_confidence():
    with pytest.raises(ValueError, match="requires confidence"):
        result(confidence=None)


def test_needs_review_requires_reason():
    with pytest.raises(ValueError, match="review reason"):
        result(status="needs_review", review_reasons=())


def test_unavailable_and_failed_results_require_explanation():
    for status in ("unavailable", "failed"):
        with pytest.raises(ValueError, match="requires a message"):
            result(status=status, message=None)


def test_result_rejects_invalid_parameters_and_geometry_coordinates():
    with pytest.raises(ValueError, match="finite"):
        result(parameters={"scale": math.inf})
    with pytest.raises(ValueError, match="finite"):
        result(joints={"pelvis": (0.0, math.nan, 0.0)})


def test_provider_protocol_is_runtime_checkable():
    class MockProvider:
        model_info = model_info()

        def fit(self, fit_request):
            return result(source_sha256=fit_request.source_sha256,
                          template_profile_sha256=fit_request.template_profile_sha256)

    provider = MockProvider()
    assert isinstance(provider, BodyPriorProvider)
    assert provider.fit(request()).status == "fitted"



def test_request_mappings_are_immutable_and_defensively_copied():
    landmarks = {"pelvis": (0.0, 0.0, 0.0)}
    options = {"iterations": 10}
    fit_request = request(landmarks=landmarks, options=options)
    landmarks["pelvis"] = (99.0, 99.0, 99.0)
    options["iterations"] = 999
    assert fit_request.landmarks["pelvis"] == (0.0, 0.0, 0.0)
    assert fit_request.options["iterations"] == 10
    with pytest.raises(TypeError):
        fit_request.landmarks["pelvis"] = (1.0, 1.0, 1.0)
    with pytest.raises(TypeError):
        fit_request.options["iterations"] = 11


def test_result_mappings_are_immutable_and_defensively_copied():
    parameters = {"height_scale": 1.0}
    joints = {"pelvis": (0.0, 0.0, 0.0)}
    fitted = result(parameters=parameters, joints=joints)
    parameters["height_scale"] = 9.0
    joints["pelvis"] = (9.0, 9.0, 9.0)
    assert fitted.parameters["height_scale"] == 1.0
    assert fitted.joints["pelvis"] == (0.0, 0.0, 0.0)
    with pytest.raises(TypeError):
        fitted.parameters["height_scale"] = 2.0
    with pytest.raises(TypeError):
        fitted.joints["pelvis"] = (1.0, 1.0, 1.0)



def mesh_artifact(**overrides):
    values = {
        "artifact_uri": "candidates/body-prior-fit.ply",
        "artifact_sha256": "c" * 64,
        "topology_sha256": "d" * 64,
        "coordinate_system": "blender_z_up_neg_y_forward",
        "unit": "meter",
        "vertex_count": 12000,
        "triangle_count": 24000,
        "format": "ply",
    }
    values.update(overrides)
    return BodyPriorMeshArtifact(**values)


def test_mesh_artifact_requires_provenance_and_positive_geometry_counts():
    with pytest.raises(ValueError, match="SHA-256"):
        mesh_artifact(artifact_sha256="bad")
    with pytest.raises(ValueError, match="positive integer"):
        mesh_artifact(vertex_count=0)
    with pytest.raises(ValueError, match="positive integer"):
        mesh_artifact(triangle_count=-1)
    with pytest.raises(ValueError, match="unit"):
        mesh_artifact(unit="unknown")


def test_fit_result_can_reference_a_separate_mesh_candidate():
    candidate = mesh_artifact()
    fitted = result(mesh_artifact=candidate)
    assert fitted.mesh_artifact is candidate
    assert fitted.mesh_artifact.artifact_uri == "candidates/body-prior-fit.ply"


def test_fit_result_rejects_untyped_mesh_artifact():
    with pytest.raises(ValueError, match="BodyPriorMeshArtifact"):
        result(mesh_artifact={"artifact_uri": "candidate.ply"})



def test_request_accepts_read_only_mapping_inputs():
    landmarks = MappingProxyType({"pelvis": (0.0, 0.0, 0.0)})
    assert request(landmarks=landmarks).landmarks["pelvis"] == (0.0, 0.0, 0.0)


def test_result_rejects_non_mapping_parameter_and_joint_fields():
    with pytest.raises(ValueError, match="parameters must be a mapping"):
        result(parameters=[("height_scale", 1.0)])
    with pytest.raises(ValueError, match="joints must be a mapping"):
        result(joints=[("pelvis", (0.0, 0.0, 0.0))])



def test_request_accepts_reliable_surface_samples():
    samples = ((0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0))
    fit_request = request(observed_surface_points=samples)
    assert fit_request.observed_surface_points == samples


def test_request_rejects_too_few_or_non_finite_surface_samples():
    with pytest.raises(ValueError, match="at least three"):
        request(observed_surface_points=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)))
    with pytest.raises(ValueError, match="finite"):
        request(observed_surface_points=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                                         (math.nan, 1.0, 0.0)))



@pytest.mark.parametrize("artifact_uri", [
    "../outside.ply",
    "/absolute/candidate.ply",
    "C:/candidate.ply",
    "nested\\\\candidate.ply",
])
def test_mesh_artifact_rejects_unsafe_paths(artifact_uri):
    with pytest.raises(ValueError, match="safe relative POSIX path"):
        mesh_artifact(artifact_uri=artifact_uri)
