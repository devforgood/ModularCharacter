"""Conservative region-level displacement diagnostics for body templates.

This module proposes region displacement summaries from rigid-fit residuals. It
never edits vertices or applies a deformation field; every proposal is diagnostic
and must be reviewed before a later geometry adapter can consume it.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


def summarize_region_deformation(
    registration: Mapping,
    region_landmark_ids: Mapping[str, Sequence[str]],
    *,
    min_landmarks: int = 3,
    max_mean_displacement: float = 0.05,
    max_residual_spread: float = 0.02,
) -> dict:
    """Summarize coherent residual displacement by anatomical region.

    Residual vectors use template-minus-fitted-source direction. A region is only
    a candidate when it has enough landmarks and both displacement magnitude and
    within-region spread are under caller-supplied limits. These limits are not
    production-calibrated and candidate does not mean approved.
    """
    if isinstance(min_landmarks, bool) or not isinstance(min_landmarks, int) or min_landmarks < 3:
        raise ValueError("min_landmarks must be an integer >= 3")
    for name, value in (
        ("max_mean_displacement", max_mean_displacement),
        ("max_residual_spread", max_residual_spread),
    ):
        if isinstance(value, bool):
            raise ValueError(f"{name} must be finite and non-negative")
        try:
            numeric_value = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{name} must be finite and non-negative") from exc
        if not math.isfinite(numeric_value) or numeric_value < 0.0:
            raise ValueError(f"{name} must be finite and non-negative")
        if name == "max_mean_displacement":
            max_mean_displacement = numeric_value
        else:
            max_residual_spread = numeric_value

    if not isinstance(registration, Mapping):
        raise ValueError("registration must be a mapping")
    if not isinstance(region_landmark_ids, Mapping) or not region_landmark_ids:
        raise ValueError("region_landmark_ids must be a non-empty mapping")
    residuals = registration.get("residuals")
    if not isinstance(residuals, Sequence) or isinstance(residuals, (str, bytes)):
        raise ValueError("registration.residuals must be a sequence")
    indexed = {}
    for item in residuals:
        if not isinstance(item, Mapping):
            raise ValueError("registration residuals must contain mappings")
        identifier = item.get("landmark_id")
        if not isinstance(identifier, str) or not identifier or identifier in indexed:
            raise ValueError("residual landmark IDs must be unique non-empty strings")
        vector = item.get("residual_vector")
        if (isinstance(vector, (str, bytes))
                or not isinstance(vector, Sequence) or len(vector) != 3):
            raise ValueError(f"residual {identifier} requires a 3D residual_vector")
        if any(isinstance(component, bool) for component in vector):
            raise ValueError(f"residual {identifier} coordinates must be numeric")
        try:
            vector = tuple(float(component) for component in vector)
            raw_weight = item.get("weight", 0.0)
            if isinstance(raw_weight, bool):
                raise ValueError("boolean weight")
            weight = float(raw_weight)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"residual {identifier} has invalid numeric data") from exc
        if not all(math.isfinite(component) for component in vector):
            raise ValueError(f"residual {identifier} contains non-finite values")
        if not math.isfinite(weight) or weight <= 0.0:
            raise ValueError(f"residual {identifier} has invalid weight")
        indexed[identifier] = (vector, weight)

    regions = []
    for region_id, identifiers in sorted(region_landmark_ids.items()):
        if not isinstance(region_id, str) or not region_id.strip():
            raise ValueError("region IDs must be non-empty strings")
        if (isinstance(identifiers, (str, bytes))
                or not isinstance(identifiers, Sequence)
                or any(not isinstance(identifier, str) or not identifier
                       for identifier in identifiers)):
            raise ValueError(f"region {region_id} landmark IDs must be a sequence of strings")
        unique_ids = list(dict.fromkeys(identifiers))
        if len(unique_ids) != len(identifiers):
            raise ValueError(f"region {region_id} contains duplicate landmark IDs")
        missing = sorted(set(unique_ids) - set(indexed))
        if missing:
            raise ValueError(f"region {region_id} references unknown landmarks: {missing}")
        samples = [(indexed[name][0], indexed[name][1]) for name in unique_ids]
        if len(samples) < min_landmarks:
            regions.append({
                "region_id": region_id, "status": "insufficient_evidence",
                "landmark_count": len(samples), "missing_landmarks": [],
                "mean_displacement": None, "mean_displacement_magnitude": None,
                "residual_spread": None, "confidence": None,
                "review_reasons": ["too_few_region_landmarks"],
            })
            continue

        total_weight = sum(weight for _, weight in samples)
        mean = tuple(
            sum(vector[axis] * weight for vector, weight in samples) / total_weight
            for axis in range(3)
        )
        spread = math.sqrt(sum(
            weight * sum((vector[axis] - mean[axis]) ** 2 for axis in range(3))
            for vector, weight in samples
        ) / total_weight)
        magnitude = math.sqrt(sum(component * component for component in mean))
        confidence = sum(weight for _, weight in samples) / len(samples)
        reasons = []
        if magnitude > max_mean_displacement:
            reasons.append("mean_displacement_over_limit")
        if spread > max_residual_spread:
            reasons.append("residual_spread_over_limit")
        status = "needs_review" if reasons else ("candidate" if magnitude > 1e-12 else "no_change")
        regions.append({
            "region_id": region_id, "status": status,
            "landmark_count": len(samples), "missing_landmarks": [],
            "mean_displacement": list(mean),
            "mean_displacement_magnitude": magnitude,
            "residual_spread": spread, "confidence": confidence,
            "review_reasons": reasons,
        })

    if not regions:
        raise ValueError("at least one region is required")
    return {
        "schema_version": "1.0",
        "method": "weighted_region_residual_summary_v1",
        "source_registration_method": registration.get("method"),
        "regions": regions,
        "limitations": [
            "diagnostics_only_no_mesh_deformation",
            "no_smooth_blending_between_regions",
            "thresholds_not_production_calibrated",
            "candidate_requires_human_approval",
        ],
    }
