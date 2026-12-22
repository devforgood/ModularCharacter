"""Per-face measurements of a mesh given as plain positions and index lists."""
from __future__ import annotations

import math
from collections.abc import Sequence

Point = Sequence[float]
Vector = tuple[float, float, float]


def face_geometry(
    positions: Sequence[Point], polygons: Sequence[Sequence[int]]
) -> tuple[list[Vector], list[Vector], list[float]]:
    """Centre, unit normal and area of every polygon.

    The normal is Newell's, so a polygon that is not flat gets the normal of its
    best-fitting plane. A polygon without area gets a zero normal.
    """
    centers: list[Vector] = []
    normals: list[Vector] = []
    areas: list[float] = []
    for polygon in polygons:
        points = [positions[index] for index in polygon]
        count = len(points)
        nx = ny = nz = cx = cy = cz = 0.0
        for position, (ax, ay, az) in enumerate(points):
            bx, by, bz = points[(position + 1) % count]
            nx += (ay - by) * (az + bz)
            ny += (az - bz) * (ax + bx)
            nz += (ax - bx) * (ay + by)
            cx, cy, cz = cx + ax, cy + ay, cz + az
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        centers.append((cx / count, cy / count, cz / count) if count else (0.0, 0.0, 0.0))
        normals.append((nx / length, ny / length, nz / length) if length > 0.0
                       else (0.0, 0.0, 0.0))
        areas.append(length / 2.0)
    return centers, normals, areas


def angle_between(first: Vector, second: Vector) -> float:
    """Angle in degrees between two unit vectors; 0 when either is zero."""
    dot = first[0] * second[0] + first[1] * second[1] + first[2] * second[2]
    if not (any(first) and any(second)):
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


def distance(first: Point, second: Point) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(first, second, strict=True)))
