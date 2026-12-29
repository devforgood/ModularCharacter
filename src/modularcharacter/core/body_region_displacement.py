"""Apply bounded caller-approved region displacement vectors to explicit vertices.

This pure-Python stage creates derived coordinates only. It does not edit a mesh,
infer hidden surfaces, smooth across topology, or validate face foldovers.
Every output is an unapproved candidate requiring geometry checks and review.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def _vector3(label: str, value: Sequence[float]) -> tuple[float, float, float]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence) or len(value) != 3:
        raise ValueError(f"{label} must contain exactly three coordinates")
    if any(isinstance(component, bool) for component in value):
        raise ValueError(f"{label} coordinates must be numeric, not boolean")
    try:
        result = tuple(float(component) for component in value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} coordinates must be numeric") from exc
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{label} coordinates must be finite")
    return result  # type: ignore[return-value]


def apply_bounded_region_displacements(
    vertices: Sequence[Sequence[float]],
    mesh_binding: Mapping,
    normalized_influences: Mapping,
    region_displacements: Mapping[str, Sequence[float]],
    *,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
    max_displacement: float,
) -> dict:
    """Create derived vertex coordinates from normalized region influences.

    normalized_influences is the result of bind_mesh_region_weights or bind_region_falloff.
    A sample's influence_strength, from 0 to 1, scales its displacement; a sample without
    one moves in full.
    region_displacements maps anatomical region IDs to source-space delta vectors.
    Protected/unassigned samples already marked needs_review remain unchanged.
    Any malformed identity, weight or over-limit displacement fails closed.
    """
    if not isinstance(mesh_binding, Mapping):
        raise ValueError("mesh_binding must be a mapping")
    if mesh_binding.get("asset_sha256") != expected_asset_sha256:
        raise ValueError("mesh asset hash does not match the expected source")
    if mesh_binding.get("topology_sha256") != expected_topology_sha256:
        raise ValueError("mesh topology hash does not match the expected topology")
    vertex_count = mesh_binding.get("vertex_count")
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count <= 0:
        raise ValueError("mesh_binding.vertex_count must be a positive integer")
    if isinstance(max_displacement, bool):
        raise ValueError("max_displacement must be finite and positive")
    try:
        limit = float(max_displacement)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("max_displacement must be finite and positive") from exc
    if not math.isfinite(limit) or limit <= 0.0:
        raise ValueError("max_displacement must be finite and positive")
    if isinstance(vertices, (str, bytes)) or not isinstance(vertices, Sequence):
        raise ValueError("vertices must be a sequence")
    if len(vertices) != vertex_count:
        raise ValueError("vertex coordinate count does not match mesh binding")
    if not isinstance(normalized_influences, Mapping):
        raise ValueError("normalized_influences must be a mapping")
    if normalized_influences.get("mesh_binding") != dict(mesh_binding):
        raise ValueError("influence binding does not match the input mesh")
    samples = normalized_influences.get("normalized_influences")
    if not isinstance(samples, Sequence) or isinstance(samples, (str, bytes)):
        raise ValueError("normalized influences must be a sequence")
    if len(samples) != vertex_count:
        raise ValueError("normalized influence count does not match mesh binding")
    if not isinstance(region_displacements, Mapping) or not region_displacements:
        raise ValueError("region_displacements must be a non-empty mapping")

    deltas = {}
    for region_id, raw_delta in region_displacements.items():
        if not isinstance(region_id, str) or not region_id.strip():
            raise ValueError("region displacement IDs must be non-empty strings")
        delta = _vector3(f"region displacement {region_id}", raw_delta)
        magnitude = math.sqrt(sum(component * component for component in delta))
        if magnitude > limit:
            raise ValueError(f"region displacement exceeds max_displacement: {region_id}")
        deltas[region_id] = delta

    derived = []
    moved = 0
    held = 0
    maximum_applied = 0.0
    for index, (raw_position, sample) in enumerate(zip(vertices, samples, strict=True)):
        position = _vector3(f"vertex {index}", raw_position)
        if not isinstance(sample, Mapping) or sample.get("sample_id") != str(index):
            raise ValueError(f"normalized influence sample order/ID mismatch at vertex {index}")
        sample_status = sample.get("status")
        if sample_status == "needs_review":
            derived.append(list(position))
            held += 1
            continue
        if sample_status != "normalized":
            raise ValueError(f"unsupported influence status at vertex {index}")
        weights = sample.get("weights")
        if not isinstance(weights, Mapping) or not weights:
            raise ValueError(f"normalized vertex {index} requires region weights")
        parsed = {}
        for region_id, raw_weight in weights.items():
            if region_id not in deltas:
                raise ValueError(f"missing displacement for region {region_id}")
            if isinstance(raw_weight, bool):
                raise ValueError(f"invalid normalized weight at vertex {index}")
            try:
                weight = float(raw_weight)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"invalid normalized weight at vertex {index}") from exc
            if not math.isfinite(weight) or weight < 0.0:
                raise ValueError(f"invalid normalized weight at vertex {index}")
            parsed[region_id] = weight
        total = sum(parsed.values())
        if not math.isclose(total, 1.0, rel_tol=1e-7, abs_tol=1e-7):
            raise ValueError(f"normalized weights must sum to one at vertex {index}")
        raw_strength = sample.get("influence_strength", 1.0)
        if (isinstance(raw_strength, bool) or not isinstance(raw_strength, (int, float))
                or not 0.0 <= raw_strength <= 1.0):
            raise ValueError(f"influence strength must be between 0 and 1 at vertex {index}")
        displacement = tuple(
            raw_strength * sum(weight * deltas[region_id][axis] for region_id, weight in parsed.items())
            for axis in range(3)
        )
        magnitude = math.sqrt(sum(component * component for component in displacement))
        if magnitude > limit + 1e-12:
            raise ValueError(f"blended displacement exceeds max_displacement at vertex {index}")
        output = tuple(position[axis] + displacement[axis] for axis in range(3))
        derived.append(list(output))
        if magnitude > 1e-12:
            moved += 1
        maximum_applied = max(maximum_applied, magnitude)

    result_status = "needs_review" if held else ("candidate" if moved else "no_change")
    return {
        "schema_version": "1.0",
        "method": "bounded_region_displacement_field_v1",
        "status": result_status,
        "mesh_binding": dict(mesh_binding),
        "derived_vertices": derived,
        "summary": {
            "vertex_count": vertex_count,
            "moved_vertex_count": moved,
            "needs_review_vertex_count": held,
            "max_displacement_limit": limit,
            "max_applied_displacement": maximum_applied,
        },
        "limitations": [
            "derived_coordinates_only_no_source_mesh_mutation",
            "region_displacements_are_caller_supplied",
            "no_missing_surface_generation",
            "no_topology_aware_smoothing_or_foldover_detection",
            "no_self_intersection_or_seam_validation",
            "candidate_requires_blender_geometry_checks_and_human_approval",
        ],
    }
