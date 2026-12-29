"""Tell a mesh that folds at a joint from one that tears, and describe the change.

How many times longer an edge became says little: very short edges in the fold
of a sound character change by factors of ten and more. `find_tears` decides by
how much length an edge gained or lost, measured against the skeleton, and by
how far from the turned joint it lies. The distributions are recorded beside the
result for a reviewer (docs/VALIDATION.md). Standard library only.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from statistics import median
from typing import Any

# A median edge this long, as a share of the skeleton's height, makes a mesh coarse: 0.020 to
# 0.025 on the real characters whose sound folds passed 0.03, 0.013 or less on the others.
COARSE_MESH = 0.015
_FAR_BONE = 6.0  # times the median distance from the middle of the skeleton
_GAP = 2.0
COLLAPSED = 1e9  # the factor recorded for an edge that has length on one side only
_TINY = 1e-9
PERCENTILES = (("p50", 0.50), ("p90", 0.90), ("p99", 0.99), ("p999", 0.999))


def change_factor(before: float, after: float) -> float:
    """How many times longer or shorter an edge became; 1 means unchanged."""
    if before > _TINY and after > _TINY:
        return max(after / before, before / after)
    return 1.0 if before <= _TINY and after <= _TINY else COLLAPSED


# Set on measurements of real characters (docs/REAL_CHARACTER_RESULTS.md). Lengths and
# distances are fractions of the skeleton's height.
DEFAULT_TEAR_LIMITS = {
    "max_length_change": 0.03,       # anywhere; sound characters stay at 0.025 or below
    "far_distance": 0.25,            # from here on no fold of the turned joint is expected
    "max_far_length_change": 0.0075,
    "max_far_fraction": 0.005,       # share of a mesh's edges that may stretch out there
}


def measured_bones(parents: Mapping[str, str | None], weighted: Collection[str],
                   heads: Mapping[str, Sequence[float]]) -> set[str]:
    """The bones a character's size is taken from: all but those far away from the body
    that have nothing to do with the mesh.

    Game rigs also hold points for shots, arrows and drones, some of them many times the
    character's height away. Counted in, they make every change of length look small. A
    bone is left out when it lies farther than `_FAR_BONE` times the usual distance from
    the middle of the skeleton and neither moves the mesh, nor ends or carries a bone
    that does. The legs above which a shirt hangs move no part of it and still count.
    """
    if not parents:
        return set()
    middle = [median(heads[name][axis] for name in parents) for axis in range(3)]
    away = {name: math.dist(heads[name], middle) for name in parents}
    usual = median(away.values())
    kept = {name for name in weighted if name in parents}
    kept |= {name for name, parent in parents.items() if parent in kept}
    for name in list(kept):
        parent = parents[name]
        while parent is not None and parent not in kept:
            kept.add(parent)
            parent = parents.get(parent)
    return kept | {name for name in parents if away[name] <= _FAR_BONE * usual}


def body_bones(parents: Mapping[str, str | None], heads: Mapping[str, Sequence[float]]
               ) -> set[str]:
    """`measured_bones` for a skeleton of which nobody says what moves the mesh.

    The usual distance is small on a rig with most of its bones in the face, and its feet
    are then far away by it. So a far bone is only left out behind a gap: when, going
    outwards, it is more than `_GAP` times as far as the one before it. Legs lead to the
    feet; nothing leads to a point for shots under the floor."""
    kept = measured_bones(parents, (), heads)
    if len(kept) == len(parents):
        return kept
    middle = [median(heads[name][axis] for name in parents) for axis in range(3)]
    away = {name: math.dist(heads[name], middle) for name in parents}
    reached = max(away[name] for name in kept)
    for name in sorted(set(parents) - kept, key=lambda name: (away[name], name)):
        if away[name] > _GAP * reached:
            break
        kept.add(name)
        reached = max(reached, away[name])
    return kept


def skeleton_size(heads: Sequence[Sequence[float]]) -> float:
    """Height of a skeleton from its joints, or its longest side if it has no height."""
    if not heads:
        return 0.0
    sides = [max(head[axis] for head in heads) - min(head[axis] for head in heads)
             for axis in range(3)]
    return sides[2] if sides[2] > _TINY else max(sides)


def find_tears(
    before: Sequence[float], after: Sequence[float], distances: Sequence[float], *,
    size: float, edge_count: int, stretch_limit: float,
    limits: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Whether edges changed in a way that folding at a joint does not explain.

    `before` and `after` are lengths of edges of one mesh and `distances` how far
    each lies from the nearest joint that was turned. Edges that changed by no more
    than a factor of `stretch_limit` do not count, and callers may leave them out;
    `edge_count` is the number of edges the whole mesh has.
    """
    settings = {**DEFAULT_TEAR_LIMITS, **(limits or {})}
    scale = size if size > _TINY else 1.0
    long_changes = far_changes = far_edges = 0
    largest = 0.0
    for old, new, distance in zip(before, after, distances, strict=True):
        if change_factor(old, new) <= stretch_limit:
            continue
        change = abs(new - old) / scale
        largest = max(largest, change)
        long_changes += change > settings["max_length_change"]
        if distance / scale > settings["far_distance"]:
            far_edges += 1
            far_changes += change > settings["max_far_length_change"]
    far_fraction = far_edges / edge_count if edge_count else 0.0
    return {
        "torn": bool(long_changes or far_changes
                     or far_fraction > settings["max_far_fraction"]),
        "largest_change": round(largest, 6),
        "long_changes": long_changes,
        "far_changes": far_changes,
        "far_edges": far_edges,
        "far_fraction": round(far_fraction, 6),
    }


def describe_tears(tears: Mapping[str, Any]) -> str:
    """What made `find_tears` call a mesh torn, in one sentence."""
    found = []
    if tears["long_changes"]:
        found.append(f"{tears['long_changes']} edges change length by too much, up to "
                     f"{tears['largest_change']:.1%} of the skeleton's height")
    if tears["far_edges"]:
        found.append(f"{tears['far_edges']} edges stretch far from the joints that turned")
    return " and ".join(found) + "." if found else "No tears."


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
    reference_size: float | None = None,
) -> dict[str, Any]:
    """Distribution of edge length changes between two shapes of one mesh.

    `midpoints` are the edges' positions in the first shape and give the box
    that holds every edge over the limit; `labels` name what each edge belongs
    to (the bone it is weighted to most) and give the count for each.
    When `reference_size` is supplied, original edge lengths are also reported
    as fractions of that reference (normally skeleton height), for all edges
    and the over-limit subset. These measurements never affect a verdict.
    """
    if len(before) != len(after):
        raise ValueError("Both shapes must have the same edges.")
    if reference_size is not None and (
        not math.isfinite(reference_size) or reference_size <= _TINY
    ):
        raise ValueError("reference_size must be finite and greater than zero.")
    if any(not math.isfinite(value) or value < 0 for value in (*before, *after)):
        raise ValueError("Edge lengths must be finite and non-negative.")
    if not math.isfinite(limit) or limit < 0:
        raise ValueError("limit must be finite and non-negative.")
    if top < 0:
        raise ValueError("top must be non-negative.")
    if midpoints is not None and len(midpoints) != len(before):
        raise ValueError("midpoints must have one entry per edge.")
    if labels is not None and len(labels) != len(before):
        raise ValueError("labels must have one entry per edge.")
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
    if reference_size is not None:
        normalized = [value / reference_size for value in before]
        over_lengths = [normalized[index] for index in over]
        summary["edge_length_distribution"] = {
            "unit": "fraction_of_reference_size",
            "reference_size": round(reference_size, 9),
            "all": {
                name: round(percentile(sorted(normalized), fraction), 9)
                for name, fraction in PERCENTILES
            },
            "over_limit": {
                name: round(percentile(sorted(over_lengths), fraction), 9)
                for name, fraction in PERCENTILES
            } if over_lengths else None,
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
    lengths = (summary.get("edge_length_distribution") or {}).get("all")
    if lengths and lengths["p50"] >= COARSE_MESH:
        text += (f" The mesh is coarse, its median edge {lengths['p50']:.1%} of the height: "
                 "a sound fold can change its edges as much as damage does, so look at "
                 "the picture.")
    return text
