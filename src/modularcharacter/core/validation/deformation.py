"""Describe how a mesh changed when its skeleton moved, beyond the single worst edge.

The checks that decide a result still use the worst edge, because one badly
torn edge is real damage. These numbers are recorded beside it so that a
reviewer can tell a few edges folding in an armpit from a mesh that is
distorted throughout (docs/VALIDATION.md). Standard library only.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

COLLAPSED = 1e9  # the factor recorded for an edge that has length on one side only
_TINY = 1e-9
PERCENTILES = (("p50", 0.50), ("p90", 0.90), ("p99", 0.99), ("p999", 0.999))


def change_factor(before: float, after: float) -> float:
    """How many times longer or shorter an edge became; 1 means unchanged."""
    if before > _TINY and after > _TINY:
        return max(after / before, before / after)
    return 1.0 if before <= _TINY and after <= _TINY else COLLAPSED


def percentile(ordered: Sequence[float], fraction: float) -> float:
    """The value below which `fraction` of an ascending list lies (nearest rank)."""
    if not ordered:
        return 1.0
    return ordered[min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))]


def summarize_edge_changes(
    before: Sequence[float],
    after: Sequence[float],
    *,
    limit: float,
    midpoints: Sequence[Sequence[float]] | None = None,
    labels: Sequence[str | None] | None = None,
    top: int = 5,
) -> dict[str, Any]:
    """Distribution of edge length changes between two shapes of one mesh.

    `midpoints` are the edges' positions in the first shape and give the box
    that holds every edge over the limit; `labels` name what each edge belongs
    to (the bone it is weighted to most) and give the count for each.
    """
    if len(before) != len(after):
        raise ValueError("Both shapes must have the same edges.")
    factors = [change_factor(old, new) for old, new in zip(before, after, strict=True)]
    over = [index for index, factor in enumerate(factors) if factor > limit]
    ordered = sorted(factors)
    summary: dict[str, Any] = {
        "edge_count": len(factors),
        "limit": limit,
        "max": round(ordered[-1], 6) if ordered else 1.0,
        "percentiles": {name: round(percentile(ordered, fraction), 6)
                        for name, fraction in PERCENTILES},
        "over_limit_count": len(over),
        "over_limit_fraction": round(len(over) / len(factors), 6) if factors else 0.0,
        "shortened_over_limit": sum(1 for index in over if after[index] < before[index]),
        "lengthened_over_limit": sum(1 for index in over if after[index] > before[index]),
        "collapsed_count": sum(1 for factor in factors if factor >= COLLAPSED),
        "over_limit_region": None,
        "over_limit_by_label": [],
    }
    if over and midpoints is not None:
        points = [midpoints[index] for index in over]
        summary["over_limit_region"] = {
            "min": [round(min(point[axis] for point in points), 6) for axis in range(3)],
            "max": [round(max(point[axis] for point in points), 6) for axis in range(3)],
        }
    if over and labels is not None:
        counts = Counter(labels[index] or "(none)" for index in over)
        summary["over_limit_by_label"] = [
            {"label": label, "count": count}
            for label, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:top]
        ]
    return summary


def area_and_volume(
    positions: Sequence[Sequence[float]], triangles: Sequence[Sequence[int]]
) -> tuple[float, float]:
    """Surface area and enclosed volume of a triangle mesh.

    The volume is the signed sum over the triangles and means what it says only
    for a closed mesh; for an open one it is still comparable between two
    shapes of the same mesh.
    """
    area = volume = 0.0
    for a, b, c in triangles:
        ax, ay, az = positions[a]
        bx, by, bz = positions[b]
        cx, cy, cz = positions[c]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        area += math.sqrt(nx * nx + ny * ny + nz * nz) / 2.0
        volume += (ax * nx + ay * ny + az * nz) / 6.0
    return area, abs(volume)


def ratio(after: float, before: float) -> float | None:
    """after / before, or None when there was nothing to compare with."""
    return round(after / before, 6) if before > _TINY else None


def describe_summary(summary: dict[str, Any]) -> str:
    """One sentence that puts the worst edge in proportion."""
    count, total = summary["over_limit_count"], summary["edge_count"]
    share = summary["over_limit_fraction"]
    percent = "less than 0.01%" if 0 < share < 0.0001 else f"{share:.2%}"
    text = (f"{count} of {total} edges ({percent}) {'is' if count == 1 else 'are'} over the "
            f"limit; 99% of edges change by a factor of {summary['percentiles']['p99']:.2f} "
            "or less.")
    if summary["over_limit_by_label"]:
        text += " Most are weighted to " + ", ".join(
            f"{entry['label']} ({entry['count']})"
            for entry in summary["over_limit_by_label"][:3]) + "."
    return text
