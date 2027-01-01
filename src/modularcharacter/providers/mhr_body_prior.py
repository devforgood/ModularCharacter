"""Optional MHR-backed body-prior fitting.

The adapter deliberately requires an explicit MHR-to-project transform. MHR's
coordinate convention must be established with a known-pose fixture before use;
this module never guesses axis orientation or scale.
"""
from __future__ import annotations

import hashlib
from importlib.metadata import PackageNotFoundError, version
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from modularcharacter.core.jsonfile import write_json
from modularcharacter.core.body_prior import (
    BodyPriorFitRequest,
    BodyPriorFitResult,
    BodyPriorMeshArtifact,
    BodyPriorModelInfo,
)

MHR_IDENTITY_DIMENSIONS = 45
MHR_BODY_IDENTITY_DIMENSIONS = 20
MHR_POSE_DIMENSIONS = 204
MHR_EXPRESSION_DIMENSIONS = 72
MHR_VERTEX_UNIT_TO_METER = 0.01
FIT_SAMPLE_LIMIT = 2048


def _even_sample_indices(count: int, limit: int) -> tuple[int, ...]:
    if count <= 0 or limit <= 0:
        raise ValueError("sample count and limit must be positive")
    if count <= limit:
        return tuple(range(count))
    if limit == 1:
        return (0,)
    return tuple(round(index * (count - 1) / (limit - 1)) for index in range(limit))


def _matrix4(value: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    if len(value) != 4 or any(len(row) != 4 for row in value):
        raise ValueError("mhr_to_project must be a 4x4 matrix")
    matrix = tuple(tuple(float(component) for component in row) for row in value)
    if any(not math.isfinite(component) for row in matrix for component in row):
        raise ValueError("mhr_to_project must contain finite values")
    if any(abs(matrix[3][i] - expected) > 1e-8
           for i, expected in enumerate((0.0, 0.0, 0.0, 1.0))):
        raise ValueError("mhr_to_project must be an affine homogeneous transform")
    rotation = tuple(tuple(matrix[row][col] for col in range(3)) for row in range(3))
    for row in range(3):
        for col in range(3):
            dot = sum(rotation[row][axis] * rotation[col][axis] for axis in range(3))
            if abs(dot - (1.0 if row == col else 0.0)) > 1e-4:
                raise ValueError("mhr_to_project rotation must be orthonormal")
    determinant = (
        rotation[0][0] * (rotation[1][1] * rotation[2][2] - rotation[1][2] * rotation[2][1])
        - rotation[0][1] * (rotation[1][0] * rotation[2][2] - rotation[1][2] * rotation[2][0])
        + rotation[0][2] * (rotation[1][0] * rotation[2][1] - rotation[1][1] * rotation[2][0])
    )
    if abs(determinant - 1.0) > 1e-4:
        raise ValueError("mhr_to_project must preserve orientation (determinant +1)")
    return matrix


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _asset_digest(folder: Path) -> str:
    # Hash only the converted LOD1 inputs loaded by MHR.from_files.
    files = [folder / "rig.npz", folder / "lod1.npz"]
    missing = [path for path in files if not path.is_file()]
    if missing:
        raise FileNotFoundError("missing MHR LOD1 assets: " + ", ".join(map(str, missing)))
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.name.encode("utf-8"))
        digest.update(bytes.fromhex(_sha256_file(path)))
    return digest.hexdigest()


def _topology_digest(faces: Any) -> str:
    digest = hashlib.sha256()
    for face in faces:
        values = tuple(int(index) for index in face)
        digest.update(len(values).to_bytes(4, "little"))
        for index in values:
            digest.update(index.to_bytes(8, "little", signed=False))
    return digest.hexdigest()


def _write_ascii_ply(path: Path, vertices: Sequence[Sequence[float]],
                     faces: Sequence[Sequence[int]]) -> None:
    with path.open("x", encoding="ascii", newline="\n") as stream:
        stream.write("ply\nformat ascii 1.0\n")
        stream.write(f"element vertex {len(vertices)}\n")
        stream.write("property float x\nproperty float y\nproperty float z\n")
        stream.write(f"element face {len(faces)}\n")
        stream.write("property list uchar int vertex_indices\nend_header\n")
        for point in vertices:
            stream.write(f"{point[0]:.9g} {point[1]:.9g} {point[2]:.9g}\n")
        for face in faces:
            stream.write(f"{len(face)} " + " ".join(str(int(i)) for i in face) + "\n")


class MHRBodyPriorProvider:
    """CPU-first MHR fitter; geometry is emitted as a separate candidate artifact.

    Only the 20 body identity coefficients are optimized in this first adapter.
    Pose, head identity, hand identity and expression remain neutral. A caller
    must provide an independently verified MHR-to-project rotation and translation.
    The transform translation is expressed in MHR centimetres; observed source
    samples are converted to metres with request.unit_scale.
    """

    def __init__(self, assets_dir: str | Path, output_dir: str | Path,
                 mhr_to_project: Sequence[Sequence[float]], *, device: str = "cpu",
                 iterations: int = 120, learning_rate: float = 0.025) -> None:
        if device != "cpu":
            raise ValueError("the initial MHR adapter supports CPU only")
        if isinstance(iterations, bool) or not isinstance(iterations, int) or iterations < 1:
            raise ValueError("iterations must be a positive integer")
        if not math.isfinite(learning_rate) or learning_rate <= 0:
            raise ValueError("learning_rate must be finite and positive")
        self.assets_dir = Path(assets_dir).expanduser().resolve()
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.transform = _matrix4(mhr_to_project)
        self.iterations = iterations
        self.learning_rate = float(learning_rate)

        try:
            import torch
            from mhr import MHR
        except ImportError as exc:
            raise RuntimeError(
                "MHR adapter dependencies are missing; install the body-prior-mhr extra "
                "in a separate Python 3.12+ environment"
            ) from exc
        self._torch = torch
        self._model = MHR.from_files(
            folder=str(self.assets_dir), device=torch.device("cpu"), lod=1,
            wants_pose_correctives=True,
        )
        self._model.eval()
        self._faces = self._model.faces.detach().cpu().numpy().tolist()
        if not self._faces or any(len(face) != 3 for face in self._faces):
            raise ValueError("MHR LOD1 topology must contain non-empty triangle faces")
        self._model_sha256 = _asset_digest(self.assets_dir)
        try:
            mhr_version = version("mhr")
        except PackageNotFoundError:
            mhr_version = "unknown"
        self._info = BodyPriorModelInfo(
            provider_id="modularcharacter.mhr",
            model_id="facebookresearch/MHR",
            model_version=mhr_version,
            artifact_sha256=self._model_sha256,
            license_status="review_required",
            license_name="Apache-2.0 (verify bundled model asset notices before distribution)",
            license_url="https://github.com/facebookresearch/MHR/blob/main/LICENSE",
            code_url="https://github.com/facebookresearch/MHR",
            runtime_requirements=("Python>=3.12", "PyTorch", "MHR converted LOD1 assets"),
            supported_devices=("cpu",),
        )

    @property
    def model_info(self) -> BodyPriorModelInfo:
        return self._info

    def _vertices_project_meters(self, identity: Any, pose: Any, expression: Any) -> Any:
        torch = self._torch
        vertices, _ = self._model(identity, pose, expression)
        # MHR geometry is centimetres. Apply the explicit proper rigid transform,
        # then convert to metres; the transform itself is unitless.
        rotation = torch.tensor([row[:3] for row in self.transform[:3]],
                                dtype=vertices.dtype, device=vertices.device)
        translation = torch.tensor([row[3] for row in self.transform[:3]],
                                   dtype=vertices.dtype, device=vertices.device)
        return (vertices @ rotation.T + translation) * MHR_VERTEX_UNIT_TO_METER

    def fit(self, request: BodyPriorFitRequest) -> BodyPriorFitResult:
        torch = self._torch
        if request.device != "cpu":
            return BodyPriorFitResult(
                model=self._info, status="unavailable",
                coordinate_system=request.coordinate_system,
                source_sha256=request.source_sha256,
                template_profile_sha256=request.template_profile_sha256,
                confidence=None, message="this adapter currently supports CPU only",
            )
        if not request.observed_surface_points:
            return BodyPriorFitResult(
                model=self._info, status="needs_review",
                coordinate_system=request.coordinate_system,
                source_sha256=request.source_sha256,
                template_profile_sha256=request.template_profile_sha256,
                confidence=0.0, review_reasons=(
                    "no reliable observed surface samples were supplied",
                ),
            )

        # Request observations are in the project coordinate system; unit_scale
        # converts their source-unit coordinates into metres.
        target = torch.tensor(request.observed_surface_points, dtype=torch.float32)
        target = target * float(request.unit_scale)
        if target.shape[0] > FIT_SAMPLE_LIMIT:
            # Deterministic uniform subsampling bounds CPU memory and runtime.
            indices = torch.tensor(
                _even_sample_indices(target.shape[0], FIT_SAMPLE_LIMIT), dtype=torch.long
            )
            target = target[indices]
        # Only the 20 body identity coefficients are trainable. Head and hand
        # identity coefficients remain exactly zero in this first adapter.
        body_identity = torch.zeros(
            (1, MHR_BODY_IDENTITY_DIMENSIONS), dtype=torch.float32, requires_grad=True
        )
        fixed_identity = torch.zeros(
            (1, MHR_IDENTITY_DIMENSIONS - MHR_BODY_IDENTITY_DIMENSIONS),
            dtype=torch.float32,
        )
        pose = torch.zeros((1, MHR_POSE_DIMENSIONS), dtype=torch.float32)
        expression = torch.zeros((1, MHR_EXPRESSION_DIMENSIONS), dtype=torch.float32)
        optimizer = torch.optim.Adam([body_identity], lr=self.learning_rate)
        best_loss = math.inf
        best_identity = None

        for _ in range(self.iterations):
            optimizer.zero_grad(set_to_none=True)
            identity = torch.cat((body_identity, fixed_identity), dim=1)
            candidate_full = self._vertices_project_meters(identity, pose, expression)[0]
            candidate_indices = torch.tensor(
                _even_sample_indices(candidate_full.shape[0], FIT_SAMPLE_LIMIT),
                dtype=torch.long,
            )
            candidate = candidate_full[candidate_indices]
            # Symmetric nearest-neighbour distance on deterministic samples. This
            # bounds the pairwise matrix to at most 2048 x 2048 on CPU.
            distances = torch.cdist(target.unsqueeze(0), candidate.unsqueeze(0))[0]
            point_to_vertex = distances.min(dim=1).values
            vertex_to_point = distances.min(dim=0).values
            delta = 0.015
            robust_target = torch.where(
                point_to_vertex < delta, 0.5 * point_to_vertex.square() / delta,
                point_to_vertex - 0.5 * delta,
            ).mean()
            robust_candidate = torch.where(
                vertex_to_point < delta, 0.5 * vertex_to_point.square() / delta,
                vertex_to_point - 0.5 * delta,
            ).mean()
            regularizer = body_identity.square().mean() * 0.002
            loss = robust_target + 0.25 * robust_candidate + regularizer
            value = float(loss.detach())
            if value < best_loss:
                # Snapshot the exact parameters that produced this loss. The
                # optimizer step below changes body_identity for the next round.
                best_loss = value
                best_identity = body_identity.detach().clone()
            loss.backward()
            optimizer.step()
            with torch.no_grad():
                body_identity.clamp_(-3.0, 3.0)

        if best_identity is None or not math.isfinite(best_loss):
            return BodyPriorFitResult(
                model=self._info, status="failed",
                coordinate_system=request.coordinate_system,
                source_sha256=request.source_sha256,
                template_profile_sha256=request.template_profile_sha256,
                confidence=None, message="MHR optimization did not produce a finite candidate",
            )

        with torch.no_grad():
            final_identity = torch.cat((best_identity, fixed_identity), dim=1)
            final_vertices = self._vertices_project_meters(
                final_identity, pose, expression
            )[0]
        vertices = final_vertices.cpu().tolist()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        output_path = self.output_dir / (
            f"body-prior-{request.source_sha256[:12]}-"
            f"{request.template_profile_sha256[:8]}.ply"
        )
        result_path = output_path.with_name(output_path.stem + "-fit-result.json")
        if output_path.exists() or result_path.exists():
            raise FileExistsError(
                f"candidate or fit-result sidecar already exists; use a fresh output directory: "
                f"{output_path.parent}"
            )
        _write_ascii_ply(output_path, vertices, self._faces)
        file_hash = _sha256_file(output_path)
        topology_hash = _topology_digest(self._faces)
        relative_uri = output_path.relative_to(self.output_dir).as_posix()
        # Confidence is intentionally conservative and derived from the observed
        # point-to-surface residual, not from an uncalibrated learned probability.
        with torch.no_grad():
            final_indices = torch.tensor(
                _even_sample_indices(final_vertices.shape[0], FIT_SAMPLE_LIMIT),
                dtype=torch.long,
            )
            final_sample = final_vertices[final_indices]
            final_distances = torch.cdist(
                target.unsqueeze(0), final_sample.unsqueeze(0)
            )[0].min(dim=1).values
            residual_rms = float(torch.sqrt(torch.mean(final_distances.square())))
        confidence = max(0.0, min(1.0, math.exp(-residual_rms / 0.03)))
        fit_result = BodyPriorFitResult(
            model=self._info, status="needs_review",
            coordinate_system=request.coordinate_system,
            source_sha256=request.source_sha256,
            template_profile_sha256=request.template_profile_sha256,
            confidence=confidence,
            parameters={
                **{f"body_identity_{i}": float(best_identity[0, i])
                   for i in range(MHR_BODY_IDENTITY_DIMENSIONS)},
                **{f"fixed_head_hand_identity_{i}": 0.0 for i in range(
                    MHR_IDENTITY_DIMENSIONS - MHR_BODY_IDENTITY_DIMENSIONS)},
                "body_fit_loss": best_loss,
                "iterations": self.iterations,
            },
            residual_rms=residual_rms,
            review_reasons=(
                "MHR candidate requires approval and source-region preservation checks",
                "MHR-to-project transform must be validated with a known-pose fixture",
                "head, hand and pose parameters remain neutral in this adapter version",
            ),
            mesh_artifact=BodyPriorMeshArtifact(
                artifact_uri=relative_uri, artifact_sha256=file_hash,
                topology_sha256=topology_hash,
                coordinate_system=request.coordinate_system, unit="meter",
                vertex_count=len(vertices), triangle_count=len(self._faces), format="ply",
            ),
        )
        sidecar = {
            "schema_version": "1.0",
            "status": fit_result.status,
            "coordinate_system": fit_result.coordinate_system,
            "source_sha256": fit_result.source_sha256,
            "template_profile_sha256": fit_result.template_profile_sha256,
            "confidence": fit_result.confidence,
            "parameters": dict(fit_result.parameters),
            "residual_rms": fit_result.residual_rms,
            "review_reasons": list(fit_result.review_reasons),
            "model": {
                "provider_id": self._info.provider_id,
                "model_id": self._info.model_id,
                "model_version": self._info.model_version,
                "artifact_sha256": self._info.artifact_sha256,
                "license_status": self._info.license_status,
                "license_name": self._info.license_name,
                "license_url": self._info.license_url,
                "code_url": self._info.code_url,
            },
            "mesh_artifact": {
                "artifact_uri": fit_result.mesh_artifact.artifact_uri,
                "artifact_sha256": fit_result.mesh_artifact.artifact_sha256,
                "topology_sha256": fit_result.mesh_artifact.topology_sha256,
                "coordinate_system": fit_result.mesh_artifact.coordinate_system,
                "unit": fit_result.mesh_artifact.unit,
                "vertex_count": fit_result.mesh_artifact.vertex_count,
                "triangle_count": fit_result.mesh_artifact.triangle_count,
                "format": fit_result.mesh_artifact.format,
            },
        }
        write_json(result_path, sidecar)
        self.last_result_path = result_path
        return fit_result
