"""Conservative, Blender-independent assessment of body-region completeness.

This module classifies supplied measurements; it does not discover anatomy,
register templates, or reconstruct geometry. Those operations belong to adapters.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


REGION_STATUSES = (
    "complete", "partial", "missing_geometry", "clothing_occluded",
    "intentionally_internal", "insufficient_evidence",
)


# What a report's own thresholds may not go below where it releases an export.
MIN_COVERAGE = 0.95
MIN_CONFIDENCE = 0.75
GEOMETRY_CHECKS = ("geometry", "topology", "vertex_links")


def _finite_non_negative(name: str, value: float) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0.0:
        raise ValueError(f"{name} must be a finite, non-negative number")
    return number


def assess_region(
    region_id: str, expected_area: float, observed_area: float, *,
    clothing_occluded_area: float = 0.0,
    intentionally_internal_area: float = 0.0,
    confidence: float | None, evidence: Sequence[Mapping[str, str]],
    min_coverage: float = MIN_COVERAGE, min_confidence: float = MIN_CONFIDENCE,
) -> dict:
    """Classify one region from explicit, non-overlapping area evidence.

    Area values partition the expected surface into observed, clothing-occluded,
    intentionally-internal and unexplained-missing portions. Low confidence
    always fails closed to insufficient_evidence.
    """
    if not isinstance(region_id, str) or not region_id.strip():
        raise ValueError("region_id must be a non-empty string")
    expected = _finite_non_negative("expected_area", expected_area)
    observed = _finite_non_negative("observed_area", observed_area)
    occluded = _finite_non_negative("clothing_occluded_area", clothing_occluded_area)
    internal = _finite_non_negative("intentionally_internal_area", intentionally_internal_area)
    if expected <= 0.0:
        raise ValueError("expected_area must be greater than zero")
    for name, value in (("min_coverage", min_coverage), ("min_confidence", min_confidence)):
        if not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"{name} must be between 0 and 1")
    if confidence is not None and (not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0):
        raise ValueError("confidence must be null or between 0 and 1")

    accounted = observed + occluded + internal
    tolerance = max(expected * 1e-6, 1e-9)
    if accounted > expected + tolerance:
        raise ValueError("region area evidence overlaps or exceeds expected_area")
    missing = max(0.0, expected - accounted)
    coverage = min(1.0, observed / expected)
    evidence_items = [dict(item) for item in evidence]
    if any(not item.get("kind") or not item.get("source") for item in evidence_items):
        raise ValueError("each evidence item requires non-empty kind and source")

    if confidence is None or confidence < min_confidence or not evidence_items:
        status = "insufficient_evidence"
    elif coverage >= min_coverage and occluded <= tolerance and internal <= tolerance:
        status = "complete"
    elif observed > tolerance:
        status = "partial"
    elif occluded / expected >= min_coverage and missing <= tolerance and internal <= tolerance:
        status = "clothing_occluded"
    elif internal / expected >= min_coverage and missing <= tolerance and occluded <= tolerance:
        status = "intentionally_internal"
    elif missing / expected >= min_coverage and occluded <= tolerance and internal <= tolerance:
        status = "missing_geometry"
    else:
        status = "insufficient_evidence"

    reasons = {
        "complete": [],
        "partial": ["body_region_incomplete"],
        "missing_geometry": ["unexplained_body_surface_missing"],
        "clothing_occluded": ["body_surface_occluded_by_clothing"],
        "intentionally_internal": [],
        "insufficient_evidence": ["region_classification_not_supported"],
    }[status]
    return {
        "region_id": region_id, "status": status,
        "expected_area": expected, "observed_area": observed,
        "clothing_occluded_area": occluded,
        "intentionally_internal_area": internal,
        "unexplained_missing_area": missing,
        "coverage_ratio": coverage, "confidence": confidence,
        "evidence": evidence_items, "review_reasons": reasons,
    }


def assess_candidate_region(
    region: Mapping, candidate_mesh_sha256: str, *, observed_area: float,
    clothing_occluded_area: float = 0.0, intentionally_internal_area: float = 0.0,
    confidence: float | None, evidence: Sequence[Mapping[str, str]],
    min_coverage: float = MIN_COVERAGE, min_confidence: float = MIN_CONFIDENCE,
) -> dict:
    """Assess anatomical coverage on the exact derived candidate mesh.

    The caller must measure candidate surface correspondence against the same
    expected region profile; this function validates and classifies that evidence.
    It does not infer measurements from mesh files.
    """
    if not isinstance(region, Mapping):
        raise ValueError("source region must be a mapping")
    region_id = region.get("region_id")
    if (not isinstance(candidate_mesh_sha256, str) or len(candidate_mesh_sha256) != 64
            or any(char not in "0123456789abcdef" for char in candidate_mesh_sha256)):
        raise ValueError("candidate_mesh_sha256 must be a lowercase SHA-256 digest")
    result = assess_region(
        region_id, region.get("expected_area"), observed_area,
        clothing_occluded_area=clothing_occluded_area,
        intentionally_internal_area=intentionally_internal_area,
        confidence=confidence, evidence=evidence,
        min_coverage=min_coverage, min_confidence=min_confidence,
    )
    result.pop("region_id")
    result["candidate_mesh_sha256"] = candidate_mesh_sha256
    result["min_coverage"] = min_coverage
    result["min_confidence"] = min_confidence
    return result


def validate_candidate_assessment(
    region: Mapping, assessment: Mapping, candidate_mesh_sha256: str,
) -> dict:
    """Recompute a candidate assessment and reject stale or inconsistent evidence.

    The assessment names the thresholds it was made with. They may be stricter than
    MIN_COVERAGE and MIN_CONFIDENCE and not looser: evidence does not set its own bar."""
    if not isinstance(assessment, Mapping):
        raise ValueError("candidate_assessment must be an object")
    if assessment.get("candidate_mesh_sha256") != candidate_mesh_sha256:
        raise ValueError("candidate_assessment is not bound to the current candidate mesh")
    if assessment.get("expected_area") != region.get("expected_area"):
        raise ValueError("candidate_assessment expected_area differs from the source region")
    try:
        for name, least in (("min_coverage", MIN_COVERAGE), ("min_confidence", MIN_CONFIDENCE)):
            if not assessment[name] >= least:
                raise ValueError(f"{name} is below the required {least}")
        result = assess_candidate_region(
            region, candidate_mesh_sha256,
            observed_area=assessment["observed_area"],
            clothing_occluded_area=assessment["clothing_occluded_area"],
            intentionally_internal_area=assessment["intentionally_internal_area"],
            confidence=assessment["confidence"], evidence=assessment["evidence"],
            min_coverage=assessment["min_coverage"],
            min_confidence=assessment["min_confidence"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"candidate_assessment is invalid: {error}") from error
    if dict(assessment) != result:
        raise ValueError("candidate_assessment derived fields do not match its measurements")
    return result


def summarize_geometry_checks(
    *, geometry: Mapping | None = None,
    topology: Mapping | None = None,
    vertex_links: Mapping | None = None,
) -> dict:
    """Combine independent Core mesh checks into one review-gated summary."""
    supplied = {
        "geometry": geometry,
        "topology": topology,
        "vertex_links": vertex_links,
    }
    checks = {}
    reasons = set()
    statuses = []
    for name, result in supplied.items():
        if result is None:
            continue
        if not isinstance(result, Mapping):
            raise ValueError(f"{name} check must be a mapping")
        status = result.get("status")
        if status not in {"candidate", "needs_review", "failed"}:
            raise ValueError(f"{name} check has an unsupported status")
        check_reasons = result.get("review_reasons", [])
        if (not isinstance(check_reasons, Sequence)
                or isinstance(check_reasons, (str, bytes))
                or any(not isinstance(reason, str) or not reason for reason in check_reasons)):
            raise ValueError(f"{name} review_reasons must be a sequence of non-empty strings")
        checks[name] = {"status": status, "review_reasons": sorted(set(check_reasons))}
        reasons.update(check_reasons)
        statuses.append(status)
    if not checks:
        raise ValueError("at least one geometry check is required")
    status = "failed" if "failed" in statuses else (
        "needs_review" if "needs_review" in statuses else "candidate"
    )
    return {"status": status, "checks": checks, "review_reasons": sorted(reasons)}


def validate_geometry_validation(validation: Mapping) -> dict:
    """Recompute a combined geometry result from its checks; reject one that lacks a
    check or says something else than its checks do."""
    if not isinstance(validation, Mapping) or not isinstance(validation.get("checks"), Mapping):
        raise ValueError("geometry_validation must hold its checks")
    checks = validation["checks"]
    if set(checks) != set(GEOMETRY_CHECKS):
        raise ValueError("geometry_validation needs exactly the checks "
                         + ", ".join(GEOMETRY_CHECKS))
    result = summarize_geometry_checks(**checks)
    if dict(validation) != result:
        raise ValueError("geometry_validation does not match its checks")
    if (result["status"] == "candidate") == bool(result["review_reasons"]):
        raise ValueError("geometry_validation must give reasons exactly when it did not pass")
    return result


def build_assessment_report(
    source: Mapping[str, str], reference: Mapping[str, str],
    regions: Sequence[Mapping], *,
    geometry_validations: Mapping[str, Mapping] | None = None,
    candidate_assessments: Mapping[str, Mapping] | None = None,
) -> dict:
    """Build a report with optional geometry checks and candidate-mesh evidence."""
    if not regions:
        raise ValueError("at least one assessed region is required")
    checked_regions = [dict(region) for region in regions]
    if len({region["region_id"] for region in checked_regions}) != len(checked_regions):
        raise ValueError("region_id values must be unique")
    if geometry_validations is not None:
        known_ids = {region["region_id"] for region in checked_regions}
        if set(geometry_validations) - known_ids:
            raise ValueError("geometry validation references an unknown region_id")
        for region in checked_regions:
            validation = geometry_validations.get(region["region_id"])
            if validation is not None:
                region["geometry_validation"] = dict(validation)
                reasons = list(region.get("review_reasons", []))
                reasons.extend(validation.get("review_reasons", []))
                region["review_reasons"] = sorted(set(reasons))
    if candidate_assessments is not None:
        known_ids = {region["region_id"] for region in checked_regions}
        if set(candidate_assessments) - known_ids:
            raise ValueError("candidate assessment references an unknown region_id")
        for region in checked_regions:
            assessment = candidate_assessments.get(region["region_id"])
            if assessment is not None:
                digest = assessment.get("candidate_mesh_sha256") if isinstance(assessment, Mapping) else None
                region["candidate_assessment"] = validate_candidate_assessment(
                    region, assessment, digest
                )
                reasons = list(region.get("review_reasons", []))
                reasons.extend(region["candidate_assessment"].get("review_reasons", []))
                region["review_reasons"] = sorted(set(reasons))
    review_regions = [
        region for region in checked_regions
        if (candidate_assessments is None
            and region["status"] not in {"complete", "intentionally_internal"})
        or region.get("geometry_validation", {}).get("status", "candidate") != "candidate"
        or (candidate_assessments is not None and (
            region.get("candidate_assessment", {}).get("status")
            not in {"complete", "intentionally_internal"}
        ))
    ]
    reasons = sorted({
        reason for region in review_regions
        for reason in region.get("review_reasons", [])
    })
    return {
        "schema_version": (
            "1.1" if geometry_validations is not None or candidate_assessments is not None
            else "1.0"
        ),
        "source": dict(source),
        "reference": dict(reference), "regions": checked_regions,
        "summary": {
            "region_count": len(checked_regions),
            "review_required": bool(review_regions),
            "review_reasons": reasons,
        },
    }
