"""Work out a bounded, smooth region displacement from registered landmarks.

Joins the steps before it: a rigid registration on the complete regions alone leaves the
residuals of the others, these give each region one displacement, the landmarks' vertices are the seeds it fades out from, and the bounded
displacement step applies it. Only regions assessed as incomplete move; every other region
is an anchor that stays. The result is an unapproved candidate and no mesh is edited.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from modularcharacter.core.body_mesh_adapter import bind_region_falloff
from modularcharacter.core.body_reconstruction import REGION_STATUSES
from modularcharacter.core.body_region_displacement import apply_bounded_region_displacements
from modularcharacter.core.body_region_falloff import generate_geodesic_region_falloff
from modularcharacter.core.body_region_fitting import summarize_region_deformation
from modularcharacter.core.body_registration import register_template_landmarks

# The regions the fitting contract allows to be fitted.
FITTED_STATUSES = frozenset({"partial", "missing_geometry"})


def _to_source_space(transform: Sequence[Sequence[float]], vector: Sequence[float]) -> list[float]:
    """Turn a direction in template space back by the rotation of source to template."""
    return [sum(transform[row][axis] * vector[row] for row in range(3)) for axis in range(3)]


def _rms(vectors: Sequence[Sequence[float]]) -> float:
    return math.sqrt(sum(value * value for vector in vectors for value in vector) / len(vectors))


def solve_region_displacements(
    vertices: Sequence[Sequence[float]],
    mesh_edges: Sequence[Sequence[float]],
    mesh_manifest: Mapping,
    template_landmarks: Sequence[Mapping],
    source_landmarks: Sequence[Mapping],
    *,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
    region_statuses: Mapping[str, str],
    region_adjacency: Mapping[str, Sequence[str]],
    region_landmark_ids: Mapping[str, Sequence[str]],
    landmark_vertex_indices: Mapping[str, int],
    falloff_radius: float,
    max_displacement: float,
    max_residual_spread: float,
    max_rms_error: float,
    protected_vertex_indices: Sequence[int] = (),
) -> dict:
    """Propose derived vertex positions that bring incomplete regions nearer the template.

    vertices and edge lengths are in the space of the source landmarks.
    landmark_vertex_indices names the source vertex each landmark lies on. Source and
    template are laid over each other by the landmarks of complete regions; fewer than three
    of them are refused, and nothing moves when they are more than max_rms_error off. A
    region is held in place, with reasons, unless its
    assessment is partial or missing_geometry, its landmarks agree within
    max_residual_spread, and their mean displacement is within max_displacement.
    """
    if not isinstance(region_statuses, Mapping) or not isinstance(region_landmark_ids, Mapping):
        raise ValueError("region_statuses and region_landmark_ids must be mappings")
    if set(region_statuses) != set(region_landmark_ids):
        raise ValueError("region_statuses and region_landmark_ids must name the same regions")
    for region_id, status in region_statuses.items():
        if status not in REGION_STATUSES:
            raise ValueError(f"unknown assessment status for region {region_id}")
    if not isinstance(landmark_vertex_indices, Mapping):
        raise ValueError("landmark_vertex_indices must be a mapping")

    # A landmark that a region to be fitted shares is no fixed point.
    shared = {landmark_id for region_id, status in region_statuses.items()
              if status != "complete" for landmark_id in region_landmark_ids[region_id]}
    registration = register_template_landmarks(
        template_landmarks, source_landmarks, max_rms_error=max_rms_error,
        fit_landmark_ids=[
            landmark_id for region_id, status in region_statuses.items() if status == "complete"
            for landmark_id in region_landmark_ids[region_id] if landmark_id not in shared])

    # Just under the limit, so that turning a vector at the limit cannot round it over.
    summary = summarize_region_deformation(
        registration, region_landmark_ids,
        max_mean_displacement=max_displacement * (1.0 - 1e-9),
        max_residual_spread=max_residual_spread)
    transform = registration["transform_source_to_template"]
    residuals = {item["landmark_id"]: item["residual_vector"] for item in registration["residuals"]}

    displacements: dict[str, list[float]] = {}
    seeds: dict[int, dict[str, float]] = {}
    regions = []
    for region in summary["regions"]:
        region_id = region["region_id"]
        reasons = list(region["review_reasons"])
        if region_statuses[region_id] not in FITTED_STATUSES:
            reasons.insert(0, "assessment_does_not_ask_for_fitting")
        if registration["status"] != "registered":
            reasons.insert(0, "registration_needs_review")
        displacements[region_id] = (
            [0.0, 0.0, 0.0] if reasons
            else _to_source_space(transform, region["mean_displacement"]))
        for landmark_id in region_landmark_ids[region_id]:
            if landmark_id not in landmark_vertex_indices:
                raise ValueError(f"landmark {landmark_id} has no source vertex")
            seeds.setdefault(landmark_vertex_indices[landmark_id], {})[region_id] = 1.0
        regions.append({
            "region_id": region_id,
            "assessment_status": region_statuses[region_id],
            "status": "held" if reasons else "fitted",
            "held_reasons": reasons,
            "landmark_count": region["landmark_count"],
            "source_space_displacement": displacements[region_id],
        })

    falloff = bind_region_falloff(
        mesh_manifest,
        generate_geodesic_region_falloff(
            len(vertices), mesh_edges, sorted(region_landmark_ids), region_adjacency, seeds,
            falloff_radius=falloff_radius, protected_vertex_indices=protected_vertex_indices),
        expected_asset_sha256=expected_asset_sha256,
        expected_topology_sha256=expected_topology_sha256)
    applied = apply_bounded_region_displacements(
        vertices, falloff["mesh_binding"], falloff, displacements,
        expected_asset_sha256=expected_asset_sha256,
        expected_topology_sha256=expected_topology_sha256,
        max_displacement=max_displacement)

    # A rotation keeps lengths, so what is left can be measured in source space.
    derived = applied["derived_vertices"]
    for region in regions:
        before, after = [], []
        for landmark_id in region_landmark_ids[region["region_id"]]:
            index = landmark_vertex_indices[landmark_id]
            wanted = _to_source_space(transform, residuals[landmark_id])
            before.append(wanted)
            after.append([wanted[axis] - (derived[index][axis] - vertices[index][axis])
                          for axis in range(3)])
        region["landmark_rms_before"] = _rms(before) if before else None
        region["landmark_rms_after"] = _rms(after) if after else None
        region["review_reasons"] = (
            ["landmarks_not_nearer_to_template"]
            if region["status"] == "fitted" and any(region["source_space_displacement"])
            and region["landmark_rms_after"] >= region["landmark_rms_before"] else [])

    needs_review = applied["status"] == "needs_review" or any(
        region["review_reasons"]
        or (region["status"] == "held" and region["assessment_status"] in FITTED_STATUSES)
        for region in regions)
    return {
        **applied,
        "method": "landmark_region_displacement_solve_v1",
        "status": "needs_review" if needs_review else applied["status"],
        "regions": regions,
        "vertex_influences": falloff["normalized_influences"],
        "registration": registration,
        "parameters": {
            "falloff_radius": falloff["falloff_radius"],
            "max_displacement": applied["summary"]["max_displacement_limit"],
            "max_residual_spread": float(max_residual_spread),
            "max_rms_error": float(max_rms_error),
        },
        "limitations": [
            *(item for item in applied["limitations"]
              if item != "region_displacements_are_caller_supplied"),
            "one_displacement_for_each_region_no_rotation_or_scale",
            "landmarks_regions_and_limits_are_caller_supplied",
            "limits_not_production_calibrated",
        ],
    }
