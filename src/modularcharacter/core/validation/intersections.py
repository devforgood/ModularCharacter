"""Where two parts cut into each other, and how far. Describes; decides nothing.

`validate` counts the pairs of triangles of two parts that cross. A count says
little to the person who has to judge it: 500 pairs can be a hem grazing a hip
or a body standing through a coat. This module turns what Blender measured on
the crossing triangles into figures a person can read: how much of each part is
involved, at which bones, and how far the crossing faces reach from the other
part's surface. Any crossing still needs review, whatever these figures are.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import median
from typing import Any

BONES_LISTED = 5


def _side(faces: Sequence[int], areas: Sequence[float], bones: Sequence[str | None],
          distances: Mapping[int, float], extent: float | None) -> dict[str, Any]:
    total = sum(areas)
    area = sum(areas[face] for face in faces)
    reach = [distances[face] for face in faces if face in distances]
    at = Counter(bones[face] for face in faces)
    farthest = max(reach, default=None)
    return {
        "faces": len(faces),
        "area": round(area, 6),
        "area_share": round(area / total, 6) if total > 0 else None,
        # How far the corners of the crossing faces lie from the other part's
        # surface. No crossing can be deeper than its faces reach, so the largest
        # is an upper bound of the depth, not the depth.
        "max_distance": round(farthest, 6) if farthest is not None else None,
        "median_distance": round(median(reach), 6) if reach else None,
        "max_distance_ratio": (round(farthest / extent, 6)
                               if farthest is not None and extent else None),
        "bones": [{"bone": bone, "faces": count} for bone, count in sorted(
            at.items(), key=lambda item: (-item[1], str(item[0])))[:BONES_LISTED]],
    }


def summarize_crossing(
    pairs: Sequence[Sequence[int]], *,
    areas: tuple[Sequence[float], Sequence[float]],
    bones: tuple[Sequence[str | None], Sequence[str | None]],
    distances: tuple[Mapping[int, float], Mapping[int, float]],
    extent: float | None,
) -> dict[str, Any]:
    """Figures on the crossing of two parts.

    `pairs` holds, for each crossing, the triangle of the first part and the
    triangle of the second. `areas` and `bones` give every triangle's area and
    the bone it is weighted to most; `distances` the greatest distance of a
    crossing triangle's corners from the other part's surface; `extent` the
    height of the two parts together, to relate distances to.
    """
    result: dict[str, Any] = {"face_pairs": len(pairs)}
    if not pairs:
        return result
    for key, index in (("in_a", 0), ("in_b", 1)):
        faces = sorted({int(pair[index]) for pair in pairs})
        result[key] = _side(faces, areas[index], bones[index], distances[index], extent)
    result["extent"] = round(extent, 6) if extent else None
    return result


# From this share of a part's surface on, a part that lies on another corner on corner is
# called a copy of it. Below, the figures are recorded and nothing is said: sound parts
# can touch in a few faces. Not calibrated; a copy or a cut-out part has all or most.
COPY_SHARE = 0.5


def describe_copy(pair: Mapping[str, Any]) -> str | None:
    """A sentence on two parts that are the same surface twice, or None when they are not:
    one mesh from two files, or a mesh and a part that was cut out of it."""
    same = pair.get("same_surface")
    if not same:
        return None
    sides = sorted(((pair["a"], pair["b"], same["in_a"]), (pair["b"], pair["a"], same["in_b"])),
                   key=lambda side: -side[2]["area_share"])
    part, other, most = sides[0]
    if most["area_share"] < COPY_SHARE:
        return None
    if sides[1][2]["area_share"] >= COPY_SHARE:
        return (f"{part} and {other} are the same surface twice: {most['area_share']:.1%} and "
                f"{sides[1][2]['area_share']:.1%} of their area lie on each other corner on "
                "corner. Plan one of them.")
    return (f"{part} is in {other} already: {most['area_share']:.1%} of its area lies on that "
            "part corner on corner, as when it was cut out of it. Plan one of them, or the "
            "rest of the other without it.")


def describe_crossing(pair: Mapping[str, Any]) -> str:
    """One sentence on a measured crossing, with as much as was measured."""
    text = f"{pair['a']} and {pair['b']} intersect in {pair['face_pairs']} face pairs"
    sides = [(pair[name], pair[key]) for name, key in (("a", "in_a"), ("b", "in_b"))
             if isinstance(pair.get(key), Mapping)]
    if len(sides) < 2:
        return text + "."
    parts = []
    for name, side in sides:
        share = side.get("area_share")
        where = ", ".join(f"{entry['bone'] or 'no bone'} ({entry['faces']})"
                          for entry in side.get("bones", [])[:3])
        reach = side.get("max_distance")
        ratio = side.get("max_distance_ratio")
        parts.append(
            f"{side['faces']} faces of {name}"
            + (f", {share:.1%} of its area" if share is not None else "")
            + (f", most at {where}" if where else "")
            + (f", reaching at most {reach:.4g} from the other part" if reach is not None else "")
            + (f" ({ratio:.2%} of their height)" if ratio is not None else ""))
    return text + ": " + "; ".join(parts) + "."
