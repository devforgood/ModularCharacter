"""Compare `rasterize` of scripts/blender_segment.py with drawing one triangle at a time.

Usage: blender --background --python check_rasterize.py -- <result.json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import blender_segment  # noqa: E402

SIZE = 60
CENTER = numpy.array([0.5, 0.5, 0.0])


def one_by_one(layers) -> tuple[numpy.ndarray, numpy.ndarray]:
    """The nearest triangle at each pixel centre, the first of two as near."""
    ids = numpy.full((SIZE, SIZE), blender_segment.NOTHING)
    depth = numpy.full((SIZE, SIZE), -numpy.inf)
    px = numpy.arange(SIZE) + 0.5
    py = px[:, None]
    for positions, triangles, names in layers:
        # Rounded as `rasterize` does, or of two as near another one may win.
        offset = positions - CENTER
        placed = numpy.stack([(offset[:, 0] + 0.5) * SIZE, (offset[:, 1] + 0.5) * SIZE,
                              offset[:, 2]], axis=1)
        for corners, name in zip(triangles, names, strict=True):
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = placed[corners]
            area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
            if area == 0.0:
                continue
            first = ((bx - px) * (cy - py) - (by - py) * (cx - px)) / area
            second = ((cx - px) * (ay - py) - (cy - py) * (ax - px)) / area
            third = 1.0 - first - second
            here = first * az + second * bz + third * cz
            nearer = (first >= 0) & (second >= 0) & (third >= 0) & (here > depth)
            ids[nearer], depth[nearer] = name, here[nearer]
    return ids, depth


def main() -> None:
    random, results = numpy.random.default_rng(0), []
    for case in ("large", "small", "flat"):
        points = random.random((240, 3)) * 1.4 - 0.2            # some lie outside the picture
        if case == "small":
            points = points * 0.05 + numpy.repeat(random.random((80, 3)), 3, axis=0)
        if case == "flat":                                      # many at one depth
            points[:, 2] = numpy.round(points[:, 2] * 2) / 2
            points[:, 2] = numpy.repeat(points[::3, 2], 3)
        triangles = numpy.arange(240).reshape(-1, 3)
        triangles[5, 2] = triangles[5, 1]                       # without area
        layers = [(points, triangles, numpy.arange(80)),
                  (points, triangles[::-1], numpy.full(80, blender_segment.OTHER_OBJECT))]
        wanted = one_by_one(layers)
        for at_once in (50, blender_segment.AT_ONCE):
            blender_segment.AT_ONCE = at_once
            found = blender_segment.rasterize(
                layers, CENTER, *numpy.eye(3), 1.0, SIZE)
            results.append({"case": case, "drawn": int((wanted[0] >= 0).sum()),
                            "ids": bool((found[0] == wanted[0]).all()),
                            "depth": bool(numpy.allclose(found[1], wanted[1], atol=1e-9))})
    Path(sys.argv[-1]).write_text(json.dumps(results), encoding="utf-8")


main()
