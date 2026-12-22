"""A confidence score for a segmentation, and what may be done with it.

The score is the product of factors between 0 and 1, one per kind of evidence,
so that it is never better than its weakest factor and several weak ones count
together. A factor that does not apply to a run (no views, nothing cut) is left
out and reported as None.

Every number here was chosen on one generated mesh and is uncalibrated. The
score never approves what a review reason has stopped: it can only stop more.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

# From the highest: the least score of the band and what the band allows.
BANDS = ((0.90, "auto_approval_candidate"),
         (0.75, "approval_after_verification"),
         (0.50, "retry_or_review"),
         (0.0, "no_auto_approval"))


@dataclass(frozen=True)
class ConfidenceParameters:
    """Where each factor is 1 and where it reaches 0. Uncalibrated."""
    threshold: float = 0.90                  # below this a person must look
    unknown_area_zero: float = 0.10          # share of the surface left unknown
    inferred_area_zero: float = 0.25         # share labelled without evidence
    changed_area_full: float = 0.02          # share refinement relabelled: no doubt up to here
    changed_area_zero: float = 0.40
    conflicting_area_zero: float = 0.10      # share on which views contradict each other
    irregularity_full: float = 30.0          # degrees per boundary vertex
    irregularity_zero: float = 90.0          # a staircase of square faces
    branching_factor: float = 0.5            # two labels meeting in a branching line
    non_manifold_factor: float = 0.5

    def problems(self) -> list[str]:
        found = []
        if not 0.0 <= self.threshold <= 1.0:
            found.append("The confidence threshold must be between 0 and 1.")
        for low, high in (("changed_area_full", "changed_area_zero"),
                          ("irregularity_full", "irregularity_zero")):
            if getattr(self, low) >= getattr(self, high):
                found.append(f"{low} must be below {high}.")
        for name in ("unknown_area_zero", "inferred_area_zero", "conflicting_area_zero"):
            if getattr(self, name) <= 0.0:
                found.append(f"{name} must be above 0.")
        for name in ("branching_factor", "non_manifold_factor"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                found.append(f"{name} must be between 0 and 1.")
        return found

    def as_dict(self) -> dict:
        return asdict(self)


def ramp(value: float, full: float, zero: float) -> float:
    """1 up to `full`, 0 from `zero`, a straight line between."""
    if value <= full:
        return 1.0
    if value >= zero:
        return 0.0
    return (zero - value) / (zero - full)


def mean_margin(probabilities: Sequence[Mapping[str, float] | None] | None,
                areas: Sequence[float]) -> float | None:
    """By area, how far the best label of a face leads the next, over the faces
    that have probabilities. None when no face has."""
    if probabilities is None:
        return None
    total = weighted = 0.0
    for chances, area in zip(probabilities, areas, strict=True):
        if not chances:
            continue
        ranked = sorted(chances.values(), reverse=True)
        weighted += area * (ranked[0] - (ranked[1] if len(ranked) > 1 else 0.0))
        total += area
    return weighted / total if total else None


def band_of(score: float) -> str:
    return next(name for least, name in BANDS if score >= least)


def score_segmentation(*, unknown_area_ratio: float, inferred_area_ratio: float,
                       changed_area_ratio: float, boundary: Mapping[str, Any],
                       non_manifold_edge_count: int, evidence: Mapping[str, Any] | None = None,
                       margin: float | None = None, preservation: Sequence[bool] = (),
                       parameters: ConfidenceParameters | None = None) -> dict[str, Any]:
    """Score one segmentation.

    `boundary` is the measurement of the final boundary, `evidence` the summary
    of the fusion of views when there were views, `margin` the result of
    `mean_margin`, and `preservation` one entry per derived file that was
    checked against the source: whether every check passed.
    """
    parameters = parameters or ConfidenceParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    irregularity = boundary.get("irregularity")
    shape = None
    if irregularity is not None:
        shape = ramp(irregularity, parameters.irregularity_full, parameters.irregularity_zero)
        if boundary.get("branch_point_count") and len(boundary.get("edges_by_label_pair", {})) == 1:
            shape *= parameters.branching_factor
    factors = {
        "known_area": ramp(unknown_area_ratio, 0.0, parameters.unknown_area_zero),
        "evidence_coverage": ramp(inferred_area_ratio, 0.0, parameters.inferred_area_zero),
        "refinement_stability": ramp(changed_area_ratio, parameters.changed_area_full,
                                     parameters.changed_area_zero),
        "boundary_shape": shape,
        "topology": parameters.non_manifold_factor if non_manifold_edge_count else 1.0,
        "view_agreement": None if evidence is None else ramp(
            evidence["conflicting_area_ratio"], 0.0, parameters.conflicting_area_zero),
        "view_coverage": None if evidence is None else max(
            0.0, 1.0 - evidence["unobserved_area_ratio"]),
        "probability_margin": None if margin is None else min(1.0, max(0.0, margin)),
        "attribute_preservation": None if not preservation else float(all(preservation)),
    }
    score = 1.0
    for value in factors.values():
        if value is not None:
            score *= value
    score = round(score, 4)
    return {
        "score": score, "band": band_of(score),
        "meets_threshold": score >= parameters.threshold,
        "factors": {name: None if value is None else round(value, 4)
                    for name, value in factors.items()},
        "weakest_factor": min((name for name, value in factors.items() if value is not None),
                              key=lambda name: factors[name]),
        "parameters": parameters.as_dict(),
    }
