"""Choosing more directions to look from, for the faces the fixed views show badly.

The fixed views stand around an upright character. What faces up or down, or
lies behind something from every side, they show in few pixels or none, and a
face no view shows gets its label from its neighbours. More directions are
chosen one at a time from candidates spread evenly over the sphere: each time
the one that shows the most surface not seen so far, until a direction adds
less than a set share of the surface.

A direction only: every view keeps the same scale. What no direction shows,
such as the inside of a garment, stays unseen. Whether masks drawn in such
views are any good is another matter: a detector that finds things by words
has mostly seen people from the side.
"""
from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from typing import Any

CANDIDATE_COUNT = 48
MIN_GAIN = 0.005       # of the surface: a direction that adds less is not worth a view
_GOLDEN = math.pi * (3.0 - math.sqrt(5.0))


def fibonacci_directions(count: int = CANDIDATE_COUNT) -> list[tuple[float, float, float]]:
    """`count` unit vectors spread evenly over the sphere, the same every time."""
    if count < 1:
        raise ValueError("count must be at least 1")
    found = []
    for index in range(count):
        z = 1.0 - (2.0 * index + 1.0) / count
        radius = math.sqrt(max(0.0, 1.0 - z * z))
        found.append((round(radius * math.cos(index * _GOLDEN), 6),
                      round(radius * math.sin(index * _GOLDEN), 6), round(z, 6)))
    return found


def choose_views(seen: Collection[int], candidates: Mapping[str, Collection[int]],
                 areas: Sequence[float], max_views: int,
                 min_gain: float = MIN_GAIN) -> dict[str, Any]:
    """The candidates to add, in the order chosen.

    `seen` holds the faces the views so far show, `candidates` the faces each
    candidate direction would show, `areas` the area of every face. Returns
    `added` (name, and the share of the whole surface the view adds), the share
    seen before and after, and why the choosing stopped. Ties go to the name
    that sorts first, so the same input gives the same views.
    """
    if max_views < 0 or not 0.0 <= min_gain <= 1.0:
        raise ValueError("max_views must not be negative and min_gain lies between 0 and 1")
    total = float(sum(areas))
    have = set(seen)
    before = sum(areas[face] for face in have)
    left = {name: set(faces) for name, faces in candidates.items()}
    added: list[dict[str, Any]] = []
    stopped = None
    while left and len(added) < max_views and total > 0:
        gains = {name: sum(areas[face] for face in faces - have)
                 for name, faces in left.items()}
        best = min(gains, key=lambda name: (-gains[name], name))
        if gains[best] / total < min_gain or gains[best] <= 0:
            stopped = "gain_below_minimum"
            break
        have |= left.pop(best)
        added.append({"name": best, "gain": round(gains[best] / total, 6)})
    if stopped is None:
        stopped = "limit" if left and total > 0 else "nothing_to_choose_from"
    share = (lambda area: round(area / total, 6)) if total > 0 else (lambda area: None)
    return {"added": added, "seen_before": share(before),
            "seen_after": share(sum(areas[face] for face in have)),
            "min_gain": min_gain, "stopped": stopped}


def observed_share(views: Sequence[Mapping[str, Any]], areas: Sequence[float],
                   min_pixels: int, names: Collection[str] | None = None) -> float | None:
    """The share of the surface that at least one of the views shows in `min_pixels`
    pixels or more. `views` have `name` and `visible`, pairs of (face, pixels)."""
    total = float(sum(areas))
    if total <= 0:
        return None
    seen = {int(face) for view in views if names is None or view["name"] in names
            for face, pixels in view["visible"] if pixels >= min_pixels}
    return round(sum(areas[face] for face in seen) / total, 6)
