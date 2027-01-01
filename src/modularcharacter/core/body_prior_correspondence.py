"""Arc-length resampling and deterministic correspondence for boundary polylines."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any


class BodyPriorLoopCorrespondenceError(ValueError):
    """Boundary loops cannot be safely resampled or paired."""


def _points(values: Sequence[Sequence[float]], name: str) -> list[tuple[float, float, float]]:
    if isinstance(values, (str, bytes)) or len(values) < 3:
        raise BodyPriorLoopCorrespondenceError(f"{name} must contain at least three points")
    points = []
    for point in values:
        if isinstance(point, (str, bytes)) or len(point) != 3:
            raise BodyPriorLoopCorrespondenceError(f"{name} points must be 3D")
        converted = tuple(float(value) for value in point)
        if not all(math.isfinite(value) for value in converted):
            raise BodyPriorLoopCorrespondenceError(f"{name} points must be finite")
        points.append(converted)
    return points


def _sample_loop(
    points: list[tuple[float, float, float]], count: int
) -> tuple[list[list[float]], list[dict[str, float | int]], float]:
    lengths = [
        math.dist(points[index], points[(index + 1) % len(points)])
        for index in range(len(points))
    ]
    perimeter = sum(lengths)
    if perimeter <= 1e-12 or any(length <= 1e-12 for length in lengths):
        raise BodyPriorLoopCorrespondenceError("loop contains a zero-length edge")
    samples: list[list[float]] = []
    locations: list[dict[str, float | int]] = []
    edge_index = 0
    edge_start = 0.0
    for sample_index in range(count):
        distance = perimeter * sample_index / count
        while edge_index < len(lengths) - 1 and distance >= edge_start + lengths[edge_index]:
            edge_start += lengths[edge_index]
            edge_index += 1
        fraction = (distance - edge_start) / lengths[edge_index]
        left = points[edge_index]
        right = points[(edge_index + 1) % len(points)]
        samples.append([
            left[axis] + (right[axis] - left[axis]) * fraction
            for axis in range(3)
        ])
        locations.append({"edge_index": edge_index, "edge_fraction": fraction})
    return samples, locations, perimeter


def resample_and_correspond_body_prior_loops(
    loop_a: Sequence[Sequence[float]],
    loop_b: Sequence[Sequence[float]],
    *,
    sample_count: int | None = None,
) -> dict[str, Any]:
    """Resample closed loops uniformly and choose the lowest-RMS cyclic pairing.

    Both directions and every cyclic offset of loop B are evaluated. The result
    contains edge/fraction references into the original loops; no mesh vertices
    or faces are changed and no correspondence is automatically approved.
    """
    points_a = _points(loop_a, "loop_a")
    points_b = _points(loop_b, "loop_b")
    count = max(len(points_a), len(points_b)) if sample_count is None else sample_count
    if type(count) is not int or count < 3 or count > 100_000:
        raise BodyPriorLoopCorrespondenceError("sample_count must be an integer from 3 to 100000")

    samples_a, locations_a, perimeter_a = _sample_loop(points_a, count)
    samples_b, locations_b, perimeter_b = _sample_loop(points_b, count)

    best: tuple[float, bool, int, list[int], list[float]] | None = None
    for reversed_b in (False, True):
        indices = list(range(count))
        if reversed_b:
            indices.reverse()
        for offset in range(count):
            paired_indices = indices[offset:] + indices[:offset]
            distances = [
                math.dist(samples_a[index], samples_b[paired_indices[index]])
                for index in range(count)
            ]
            rms = math.sqrt(sum(distance * distance for distance in distances) / count)
            candidate = (rms, reversed_b, offset, paired_indices, distances)
            if best is None or candidate[:3] < best[:3]:
                best = candidate

    assert best is not None
    rms, reversed_b, offset, paired_indices, distances = best
    paired_b = [samples_b[index] for index in paired_indices]
    paired_locations_b = [locations_b[index] for index in paired_indices]
    mean_gap = sum(distances) / count
    variance = sum((distance - mean_gap) ** 2 for distance in distances) / count
    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "closed_loop_arc_length_resampling_cyclic_rms_v1",
        "sample_count": count,
        "loop_a_vertex_count": len(points_a),
        "loop_b_vertex_count": len(points_b),
        "loop_a_perimeter": perimeter_a,
        "loop_b_perimeter": perimeter_b,
        "loop_a_samples": samples_a,
        "loop_b_samples": paired_b,
        "loop_a_edge_locations": locations_a,
        "loop_b_edge_locations": paired_locations_b,
        "loop_b_reversed": reversed_b,
        "loop_b_cyclic_offset": offset,
        "correspondence_distances": distances,
        "rms_gap": rms,
        "max_gap": max(distances),
        "mean_gap": mean_gap,
        "gap_standard_deviation": math.sqrt(variance),
        "review_reasons": [
            "correspondence is geometric and does not infer anatomical region identity",
            "edge/fraction locations require explicit mesh-edge splitting before seam construction",
            "no mesh is modified, stitched, deformed, or approved",
        ],
    }
