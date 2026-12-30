"""What a change of a mesh's shape did to where the mesh crosses itself.

Characters often cross themselves as their author made them: a pocket sunk into a
coat, hair in the scalp. That is told from what the change added, by the same pairs of
triangles before and after it.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from math import dist
from typing import Any

BONES_LISTED = 5

Pair = tuple[int, int]
Point = Sequence[float]


def moved_as_one(before: Sequence[Point], after: Sequence[Point], corners: Collection[int],
                 tolerance: float) -> bool:
    """Whether these vertices kept their distances from each other. The triangles they
    are corners of then lie to each other as they did, and when only one of the two
    shapes is said to have them cross, they touch and rounding decided it."""
    indices = sorted(set(corners))
    return all(abs(dist(before[first], before[second]) - dist(after[first], after[second]))
               <= tolerance
               for place, first in enumerate(indices) for second in indices[place + 1:])


def compare_self_crossings(
    before: Collection[Pair], after: Collection[Pair], *,
    triangles: Sequence[Sequence[int]], points_before: Sequence[Point],
    points_after: Sequence[Point], areas: Sequence[float], bones: Sequence[str | None],
    tolerance: float,
) -> tuple[dict[str, Any], list[int]]:
    """Figures on the crossings of a mesh with itself, and the triangles of those added.

    `before` and `after` hold the pairs of triangles that cross in either shape, `areas`
    the triangles' areas afterwards and `bones` the bone each is weighted to most.
    """
    earlier = set(before)
    new = [pair for pair in after if pair not in earlier]
    added = [pair for pair in new if not moved_as_one(
        points_before, points_after, (*triangles[pair[0]], *triangles[pair[1]]), tolerance)]
    faces = sorted({face for pair in added for face in pair})
    whole = sum(areas)
    at = Counter(tuple(sorted((bones[first] or "", bones[second] or "")))
                 for first, second in added)
    return {
        "pairs_before": len(earlier),
        "pairs_after": len(after),
        "added_pairs": len(added),
        # Crossing in one shape only, though the triangles did not move to each other.
        "touching_pairs": len(new) - len(added),
        "added_faces": len(faces),
        "added_area_share": round(sum(areas[face] for face in faces) / whole, 6) if whole else 0.0,
        "added_at": [{"bones": [name or None for name in names], "pairs": count}
                     for names, count in sorted(at.items(), key=lambda item: (-item[1], item[0]))
                     [:BONES_LISTED]],
    }, faces


def describe_self_crossings(name: str, found: Mapping[str, Any]) -> str:
    """One sentence on what was added to a mesh's crossings with itself."""
    where = ", ".join(
        " with ".join(dict.fromkeys(bone or "no bone" for bone in entry["bones"]))
        + f" ({entry['pairs']})" for entry in found["added_at"][:3])
    return (f"{name} crosses itself where it did not before: {found['added_pairs']} pairs of "
            f"{found['added_faces']} triangles, {found['added_area_share']:.1%} of its area"
            + (f", most at {where}" if where else "")
            + f"; {found['pairs_before']} pairs crossed before.")
