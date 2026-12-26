"""Fail-closed normalization of explicitly supplied region blend influences.

This module does not infer geometry, distances, adjacency, or vertex ownership.
It only validates and normalizes caller-provided influences for a later,
independently reviewed geometry adapter.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def normalize_region_blend_weights(
    region_ids: Sequence[str],
    adjacency: Mapping[str, Sequence[str]],
    samples: Mapping[str, Mapping[str, float]],
    *,
    protected_sample_ids: Sequence[str] = (),
) -> dict:
    """Normalize explicit per-sample influences without crossing unsafe boundaries."""
    if isinstance(region_ids, (str, bytes)) or not isinstance(region_ids, Sequence):
        raise ValueError("region_ids must be a sequence of non-empty strings")
    known = set(region_ids)
    if not known or any(not isinstance(item, str) or not item.strip() for item in region_ids):
        raise ValueError("region_ids must contain non-empty strings")
    if len(known) != len(region_ids):
        raise ValueError("region_ids must be unique")
    if not isinstance(adjacency, Mapping) or not isinstance(samples, Mapping):
        raise ValueError("adjacency and samples must be mappings")

    normalized_adjacency: dict[str, set[str]] = {}
    for region_id in region_ids:
        neighbors = adjacency.get(region_id)
        if neighbors is None or isinstance(neighbors, (str, bytes)) or not isinstance(neighbors, Sequence):
            raise ValueError(f"adjacency for {region_id} must be a sequence")
        neighbor_set = set(neighbors)
        if region_id in neighbor_set:
            raise ValueError(f"self adjacency is invalid: {region_id}")
        unknown = neighbor_set - known
        if unknown:
            raise ValueError(f"unknown adjacent regions for {region_id}: {sorted(unknown)}")
        normalized_adjacency[region_id] = neighbor_set

    for region_id, neighbors in normalized_adjacency.items():
        for neighbor in neighbors:
            if region_id not in normalized_adjacency[neighbor]:
                raise ValueError(f"adjacency must be symmetric: {region_id}, {neighbor}")

    if any(not isinstance(sample_id, str) or not sample_id.strip() for sample_id in samples):
        raise ValueError("sample IDs must be non-empty strings")
    protected = set(protected_sample_ids)
    unknown_protected = protected - set(samples)
    if unknown_protected:
        raise ValueError(f"protected samples are unknown: {sorted(unknown_protected)}")

    results = []
    for sample_id, influences in sorted(samples.items()):
        if not isinstance(influences, Mapping):
            raise ValueError(f"influences for {sample_id} must be a mapping")
        unknown_regions = set(influences) - known
        if unknown_regions:
            raise ValueError(f"sample {sample_id} references unknown regions: {sorted(unknown_regions)}")

        positive: dict[str, float] = {}
        for region_id, raw_weight in influences.items():
            try:
                weight = float(raw_weight)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"sample {sample_id} has invalid weight for {region_id}") from exc
            if not math.isfinite(weight) or weight < 0.0:
                raise ValueError(f"sample {sample_id} has invalid weight for {region_id}")
            if weight > 0.0:
                positive[region_id] = weight

        reasons = []
        if sample_id in protected:
            reasons.append("protected_boundary")
        if not positive:
            reasons.append("no_positive_region_evidence")

        if not reasons and len(positive) > 1:
            remaining = set(positive)
            reached = set()
            stack = [next(iter(remaining))]
            while stack:
                current = stack.pop()
                if current in reached:
                    continue
                reached.add(current)
                stack.extend((normalized_adjacency[current] & remaining) - reached)
            if reached != remaining:
                reasons.append("disconnected_region_influences")

        if reasons:
            results.append({
                "sample_id": sample_id, "status": "needs_review",
                "weights": {}, "weight_sum": 0.0, "review_reasons": reasons,
            })
            continue

        # Scale before summing so several finite, very large inputs cannot overflow.
        scale = max(positive.values())
        scaled = {key: value / scale for key, value in positive.items()}
        total = sum(scaled.values())
        weights = {key: value / total for key, value in sorted(scaled.items())}
        results.append({
            "sample_id": sample_id, "status": "normalized",
            "weights": weights, "weight_sum": sum(weights.values()),
            "review_reasons": [],
        })

    if not results:
        raise ValueError("at least one sample is required")
    return {
        "schema_version": "1.0",
        "method": "explicit_region_influence_normalization_v1",
        "samples": results,
        "limitations": [
            "caller_supplies_all_region_influences",
            "adjacency_is_not_inferred_from_mesh_geometry",
            "no_spatial_smoothing_or_distance_falloff",
            "protected_boundaries_are_not_blended",
            "no_mesh_or_attribute_edits",
            "requires_human_approval_before_geometry_application",
        ],
    }
