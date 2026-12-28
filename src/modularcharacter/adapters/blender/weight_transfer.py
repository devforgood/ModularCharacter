"""Weights for points near a body, taken from the nearest place on its surface.

The numbers of docs/CONVERTIBLE.md section 6. Written with the pipeline's own surface
query and not with Blender's data transfer modifier: the distance, the face and the side
are needed for every point.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy

_CHUNK = 20_000
_ON_EDGE = 1e-4     # a corner's share under which a point lies on the opposite edge


def barycentric(points: numpy.ndarray, corners: numpy.ndarray) -> numpy.ndarray:
    """The share of each corner (n, 3) at points (n, 3) of triangles (n, 3, 3). Shares are
    never negative and sum to 1; in a triangle without area all goes to the nearest corner."""
    first, second = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    to = points - corners[:, 0]
    d00, d01, d11, d20, d21 = (numpy.einsum("ij,ij->i", a, b) for a, b in (
        (first, first), (first, second), (second, second), (to, first), (to, second)))
    area = d00 * d11 - d01 * d01
    flat = area <= 1e-12 * numpy.maximum(d00, d11) ** 2
    safe = numpy.where(flat, 1.0, area)
    second_share = (d11 * d20 - d01 * d21) / safe
    third_share = (d00 * d21 - d01 * d20) / safe
    shares = numpy.stack([1.0 - second_share - third_share, second_share, third_share], axis=1)
    if flat.any():
        nearest = numpy.linalg.norm(points[flat, None] - corners[flat], axis=2).argmin(axis=1)
        shares[flat] = numpy.eye(3)[nearest]
    shares = numpy.clip(shares, 0.0, None)
    return shares / shares.sum(axis=1, keepdims=True)


@dataclass
class Match:
    """For each point the nearest place on a surface."""

    faces: numpy.ndarray        # (n,) index of the triangle
    shares: numpy.ndarray       # (n, 3) of its corners
    distances: numpy.ndarray    # (n,)
    inside: numpy.ndarray       # (n,) behind the surface by the triangle's normal


def nearest_places(points: numpy.ndarray, solid) -> Match:
    """`solid` is a `crossing.Solid` with at least one triangle."""
    count = len(points)
    faces = numpy.empty(count, dtype=numpy.int64)
    places, normals = numpy.empty((count, 3)), numpy.empty((count, 3))
    for index, point in enumerate(points):
        place, normal, face, _ = solid.tree.find_nearest(point)
        if face is None:
            raise RuntimeError("The nearest point of the body could not be found.")
        faces[index], places[index], normals[index] = face, place, normal
    corners = solid.points[numpy.array(solid.triangles)[faces]]
    away = points - places
    return Match(faces, barycentric(places, corners), numpy.linalg.norm(away, axis=1),
                 numpy.einsum("ij,ij->i", away, normals) < 0.0)


@dataclass
class Weights:
    """Up to `max_influences` weights per vertex, the largest first, and what was cut."""

    bones: numpy.ndarray        # (n, k) column of the weight table
    values: numpy.ndarray       # (n, k) 0 where there is none
    counts: numpy.ndarray       # (n,) bones per vertex before the cut
    over: numpy.ndarray         # (n,) the largest weight lost to the number of bones
    small: numpy.ndarray        # (n,) the sum of the small weights dropped
    small_count: int


def blend(table: numpy.ndarray, triangles: Sequence[Sequence[int]], match: Match,
          max_influences: int, min_weight: float) -> Weights:
    """The weights of the matched triangles' corners, blended by where in the triangle the
    place lies, cut to the largest ones and made to sum to 1 again.

    `table` (vertices of the body, bones) has rows that sum to 1; a row of zeros, a body
    vertex on no deform bone, gives nothing."""
    corners = numpy.array(triangles)[match.faces]
    keep = min(max_influences, table.shape[1])
    count = len(corners)
    bones = numpy.zeros((count, keep), dtype=numpy.int64)
    values = numpy.zeros((count, keep))
    counts = numpy.zeros(count, dtype=numpy.int64)
    over, small = numpy.zeros(count), numpy.zeros(count)
    small_count = 0
    for start in range(0, count, _CHUNK):
        part = slice(start, start + _CHUNK)
        mixed = numpy.einsum("nc,ncb->nb", match.shares[part], table[corners[part]])
        # Equal weights keep the order of the bones, so that a run repeats exactly.
        order = numpy.argsort(-mixed, axis=1, kind="stable")
        ranked = numpy.take_along_axis(mixed, order, axis=1)
        counts[part] = (mixed > 0).sum(axis=1)
        if table.shape[1] > keep:
            over[part] = ranked[:, keep]
        kept = ranked[:, :keep].copy()
        tiny = (kept > 0) & (kept < min_weight)
        small[part] = numpy.where(tiny, kept, 0.0).sum(axis=1)
        small_count += int(tiny.sum())
        kept[tiny] = 0.0
        total = kept.sum(axis=1, keepdims=True)
        values[part] = kept / numpy.where(total > 0, total, 1.0)
        bones[part] = order[:, :keep]
    return Weights(bones, values, counts, over, small, small_count)


def on_rim(match: Match, triangles: Sequence[Sequence[int]], welded: numpy.ndarray,
           rim: Sequence[Sequence[int]]) -> numpy.ndarray:
    """Which matches lie on an open edge of the surface. `welded` gives vertices at one
    place one number, `rim` the open edges as pairs of vertices."""
    edges = {frozenset((int(welded[a]), int(welded[b]))) for a, b in rim}
    ends = {end for edge in edges for end in edge}
    corners = welded[numpy.array(triangles)[match.faces]]
    found = numpy.zeros(len(corners), dtype=bool)
    if not edges:
        return found
    has = match.shares > _ON_EDGE
    for index in numpy.flatnonzero(has.sum(axis=1) < 3):
        used = [int(corner) for corner, share in zip(corners[index], has[index], strict=True)
                if share]
        found[index] = used[0] in ends if len(used) == 1 else frozenset(used) in edges
    return found


def spread(distances: numpy.ndarray, inside: numpy.ndarray, marks: Sequence[float]) -> dict:
    """The distribution of distances, given as shares of the height."""
    count = len(distances)

    def share(chosen: numpy.ndarray) -> dict:
        number = int(chosen.sum())
        return {"count": number, "share": round(number / count, 6)}

    return {"vertex_count": count,
            "median": round(float(numpy.median(distances)), 6),
            "p90": round(float(numpy.quantile(distances, 0.90)), 6),
            "p99": round(float(numpy.quantile(distances, 0.99)), 6),
            "largest": round(float(distances.max()), 6),
            "beyond": [{"mark": mark, **share(distances > mark)} for mark in marks],
            "inside": share(inside)}


def rigid_pieces(table: numpy.ndarray, after: Weights, edges: numpy.ndarray,
                 welded: numpy.ndarray, change: float = 0.05) -> tuple[dict, numpy.ndarray]:
    """The connected pieces that followed one bone alone by `table` (the author's weights,
    rows summing to 1), and how many of them bend with the weights `after`: a bone's weight
    differs by more than `change` between two of their vertices. Also which vertices those
    that bend have."""
    parent = numpy.arange(int(welded.max()) + 1)

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for a, b in edges:
        one, other = root(int(welded[a])), root(int(welded[b]))
        if one != other:
            parent[max(one, other)] = min(one, other)
    piece = numpy.array([root(int(index)) for index in welded])
    alone = table.max(axis=1) >= 0.999
    main = table.argmax(axis=1)
    rows = numpy.argsort(piece, kind="stable")
    starts = numpy.flatnonzero(numpy.diff(piece[rows], prepend=-1))
    count = bending = 0
    bent = numpy.zeros(len(table), dtype=bool)
    for chosen in numpy.split(rows, starts[1:]):
        if len(chosen) < 3 or not alone[chosen].all() or len(set(main[chosen].tolist())) != 1:
            continue
        count += 1
        size = int(after.bones[chosen].max()) + 1
        dense = numpy.zeros((len(chosen), size))
        numpy.add.at(dense, (numpy.arange(len(chosen))[:, None], after.bones[chosen]),
                     after.values[chosen])
        if (dense.max(axis=0) - dense.min(axis=0)).max() > change:
            bending += 1
            bent[chosen] = True
    return {"count": count, "bending": bending, "bending_vertices": int(bent.sum())}, bent
