"""Model-agnostic contracts for optional learned body-prior providers.

Core imports no model framework. Providers may be implemented by optional adapters;
their output is evidence for a reconstruction candidate, never an approval.
"""
from __future__ import annotations

import math
import re
from pathlib import PurePosixPath
from collections.abc import Mapping
from types import MappingProxyType
from dataclasses import dataclass, field
from typing import Literal, Protocol, runtime_checkable

CoordinateSystem = Literal["blender_z_up_neg_y_forward"]
ComputeDevice = Literal["cpu", "cuda"]
FitStatus = Literal["fitted", "needs_review", "unavailable", "failed"]
LicenseStatus = Literal["unknown", "review_required", "verified", "restricted"]
MeshUnit = Literal["meter", "centimeter"]
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _non_empty(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _sha256(name: str, value: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
    return value


def _confidence(value: float | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("confidence must be a finite number between 0 and 1")
    result = float(value)
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError("confidence must be a finite number between 0 and 1")
    return result


def _finite_vector(name: str, value: tuple[float, float, float]) -> tuple[float, float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError(f"{name} must contain exactly three coordinates")
    if any(isinstance(component, bool) or not isinstance(component, (int, float))
           or not math.isfinite(float(component)) for component in value):
        raise ValueError(f"{name} coordinates must be finite numbers")
    return tuple(float(component) for component in value)


@dataclass(frozen=True)
class BodyPriorModelInfo:
    """Identity and provenance for the exact model artifact used by a provider."""

    provider_id: str
    model_id: str
    model_version: str
    artifact_sha256: str
    license_status: LicenseStatus = "unknown"
    license_name: str | None = None
    license_url: str | None = None
    code_url: str | None = None
    training_data_terms_url: str | None = None
    runtime_requirements: tuple[str, ...] = ()
    supported_devices: tuple[ComputeDevice, ...] = ("cpu",)

    def __post_init__(self) -> None:
        for name in ("provider_id", "model_id", "model_version"):
            _non_empty(name, getattr(self, name))
        _sha256("artifact_sha256", self.artifact_sha256)
        if self.license_status not in ("unknown", "review_required", "verified", "restricted"):
            raise ValueError("unsupported license_status")
        for name in ("license_name", "license_url", "code_url", "training_data_terms_url"):
            value = getattr(self, name)
            if value is not None:
                _non_empty(name, value)
        if not self.supported_devices or any(
            device not in ("cpu", "cuda") for device in self.supported_devices
        ):
            raise ValueError("supported_devices must contain cpu and/or cuda")


@dataclass(frozen=True)
class BodyPriorFitRequest:
    """Hash-bound source context and observations supplied to a prior fitter."""

    source_sha256: str
    template_profile_sha256: str
    coordinate_system: CoordinateSystem
    unit_scale: float
    landmarks: Mapping[str, tuple[float, float, float]]
    observed_surface_points: tuple[tuple[float, float, float], ...] = ()
    device: ComputeDevice = "cpu"
    options: Mapping[str, str | int | float | bool] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _sha256("source_sha256", self.source_sha256)
        _sha256("template_profile_sha256", self.template_profile_sha256)
        if self.coordinate_system != "blender_z_up_neg_y_forward":
            raise ValueError("unsupported coordinate_system")
        if (isinstance(self.unit_scale, bool) or not isinstance(self.unit_scale, (int, float))
                or not math.isfinite(float(self.unit_scale)) or self.unit_scale <= 0):
            raise ValueError("unit_scale must be a finite number greater than zero")
        if self.device not in ("cpu", "cuda"):
            raise ValueError("device must be cpu or cuda")
        if not isinstance(self.landmarks, Mapping) or not self.landmarks:
            raise ValueError("landmarks must be a non-empty mapping")
        normalized_landmarks = {}
        for name, position in self.landmarks.items():
            _non_empty("landmark name", name)
            normalized_landmarks[name] = _finite_vector(f"landmark {name}", position)
        object.__setattr__(self, "landmarks", MappingProxyType(normalized_landmarks))
        if not isinstance(self.observed_surface_points, (tuple, list)):
            raise ValueError("observed_surface_points must be a sequence of 3D points")
        normalized_points = tuple(
            _finite_vector(f"observed_surface_points[{index}]", point)
            for index, point in enumerate(self.observed_surface_points)
        )
        if normalized_points and len(normalized_points) < 3:
            raise ValueError("observed_surface_points must contain at least three points")
        object.__setattr__(self, "observed_surface_points", normalized_points)
        if not isinstance(self.options, Mapping):
            raise ValueError("options must be a mapping")
        normalized_options = {}
        for name, value in self.options.items():
            _non_empty("option name", name)
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f"option {name} must be finite")
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError(f"option {name} must be a scalar value")
            normalized_options[name] = value
        object.__setattr__(self, "options", MappingProxyType(normalized_options))




@dataclass(frozen=True)
class BodyPriorMeshArtifact:
    """Immutable reference to an unapproved, separately stored reconstruction candidate."""

    artifact_uri: str
    artifact_sha256: str
    topology_sha256: str
    coordinate_system: CoordinateSystem
    unit: MeshUnit
    vertex_count: int
    triangle_count: int
    format: str = "ply"

    def __post_init__(self) -> None:
        _non_empty("artifact_uri", self.artifact_uri)
        artifact_path = PurePosixPath(self.artifact_uri)
        if (artifact_path.is_absolute() or not artifact_path.parts
                or any(part in (".", "..") for part in artifact_path.parts)
                or "\\" in self.artifact_uri or ":" in self.artifact_uri):
            raise ValueError("artifact_uri must be a safe relative POSIX path")
        _sha256("artifact_sha256", self.artifact_sha256)
        _sha256("topology_sha256", self.topology_sha256)
        if self.coordinate_system != "blender_z_up_neg_y_forward":
            raise ValueError("unsupported mesh coordinate_system")
        if self.unit not in ("meter", "centimeter"):
            raise ValueError("mesh unit must be meter or centimeter")
        for name in ("vertex_count", "triangle_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if not isinstance(self.format, str) or not self.format.strip():
            raise ValueError("mesh format must be a non-empty string")


@dataclass(frozen=True)
class BodyPriorFitResult:
    """Serializable model output; geometry is not approved by this result."""

    model: BodyPriorModelInfo
    status: FitStatus
    coordinate_system: CoordinateSystem
    source_sha256: str
    template_profile_sha256: str
    confidence: float | None
    parameters: Mapping[str, float] = field(default_factory=dict)
    joints: Mapping[str, tuple[float, float, float]] = field(default_factory=dict)
    landmarks: Mapping[str, tuple[float, float, float]] = field(default_factory=dict)
    residual_rms: float | None = None
    review_reasons: tuple[str, ...] = ()
    message: str | None = None
    mesh_artifact: BodyPriorMeshArtifact | None = None

    def __post_init__(self) -> None:
        if self.mesh_artifact is not None and not isinstance(self.mesh_artifact, BodyPriorMeshArtifact):
            raise ValueError("mesh_artifact must be a BodyPriorMeshArtifact")
        if self.status not in ("fitted", "needs_review", "unavailable", "failed"):
            raise ValueError("unsupported fit status")
        if self.coordinate_system != "blender_z_up_neg_y_forward":
            raise ValueError("unsupported coordinate_system")
        _sha256("source_sha256", self.source_sha256)
        _sha256("template_profile_sha256", self.template_profile_sha256)
        _confidence(self.confidence)
        if not isinstance(self.parameters, Mapping):
            raise ValueError("parameters must be a mapping")
        normalized_parameters = {}
        for name, value in self.parameters.items():
            _non_empty("parameter name", name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError(f"parameter {name} must be finite")
            normalized_parameters[name] = float(value)
        object.__setattr__(self, "parameters", MappingProxyType(normalized_parameters))
        for group_name in ("joints", "landmarks"):
            values = getattr(self, group_name)
            if not isinstance(values, Mapping):
                raise ValueError(f"{group_name} must be a mapping")
            normalized_values = {}
            for name, position in values.items():
                _non_empty(f"{group_name} name", name)
                normalized_values[name] = _finite_vector(f"{group_name} {name}", position)
            object.__setattr__(self, group_name, MappingProxyType(normalized_values))
        if self.residual_rms is not None and (
            isinstance(self.residual_rms, bool) or not isinstance(self.residual_rms, (int, float))
            or not math.isfinite(float(self.residual_rms)) or self.residual_rms < 0
        ):
            raise ValueError("residual_rms must be null or finite and non-negative")
        if any(not isinstance(reason, str) or not reason.strip() for reason in self.review_reasons):
            raise ValueError("review_reasons must contain non-empty strings")
        if self.status == "fitted" and self.confidence is None:
            raise ValueError("a fitted result requires confidence")
        if self.status == "needs_review" and not self.review_reasons:
            raise ValueError("needs_review requires at least one review reason")
        if self.status in ("unavailable", "failed") and not self.message:
            raise ValueError(f"{self.status} requires a message")


@runtime_checkable
class BodyPriorProvider(Protocol):
    """Optional adapter boundary. Implementations must not mutate source assets."""

    @property
    def model_info(self) -> BodyPriorModelInfo:
        """Return metadata for the exact loaded artifact."""
        ...

    def fit(self, request: BodyPriorFitRequest) -> BodyPriorFitResult:
        """Fit the prior to observations and return parameters plus uncertainty."""
        ...
