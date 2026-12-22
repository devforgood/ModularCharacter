"""Drawing a smoother boundary than the mesh's edges allow, by cutting faces.

A boundary between two labels follows edges, so on an irregular mesh it zigzags
however well the faces are labelled. Here the boundary's vertices are smoothed
as a curve in space, and the mesh is cut where that curve crosses it: edges are
split and the faces they belong to are divided. No vertex is moved, so the
surface stays what it was; only the faces along the boundary change.

This module plans the cut on plain data and predicts its result. Applying it to
a Blender mesh, and checking what that did to the mesh's attributes, is done in
scripts/blender_segment.py.
"""
from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.inspection.topology import weld_by_position
from modularcharacter.core.segmentation.boundary import (
    boundary_chains, boundary_metrics, irregularity_change,
)
from modularcharacter.core.segmentation.features import Point, distance
from modularcharacter.core.segmentation.graph import FaceGraph, build_face_graph
from modularcharacter.core.segmentation.labels import SEMANTIC_LABELS, label_counts
from modularcharacter.core.segmentation.refinement import label_regions


@dataclass(frozen=True)
class ReconstructionParameters:
    iterations: int = 10                 # of Taubin smoothing, each a shrink and an inflate step
    shrink: float = 0.5
    inflate: float = -0.53
    # In units of the mean length of the boundary's edges:
    max_displacement: float = 1.0        # how far the boundary may move at a vertex
    snap: float = 0.1                    # a boundary that moves less stays on its vertex
    # A face edge joining two boundary vertices further apart than this along the
    # boundary belongs to something thin, which is left as it is.
    max_tooth_edges: int = 4
    max_area_change_ratio: float = 0.02  # of the mesh's area, per label
    min_face_area_ratio: float = 1e-4    # of the mean face area; smaller is a sliver
    min_improvement: float = 0.05        # of the irregularity; less is not worth a cut

    def problems(self) -> list[str]:
        found = []
        if self.iterations < 1:
            found.append("iterations must be at least 1")
        if not 0.0 < self.shrink < 1.0 or not -1.0 < self.inflate < 0.0:
            found.append("shrink must be between 0 and 1 and inflate between -1 and 0")
        if self.max_displacement <= 0 or not 0.0 <= self.snap < self.max_displacement:
            found.append("max_displacement must be positive and snap below it")
        if self.max_tooth_edges < 2:
            found.append("max_tooth_edges must be at least 2")
        if not 0.0 <= self.max_area_change_ratio <= 1.0:
            found.append("max_area_change_ratio must be between 0 and 1")
        return found

    def as_dict(self) -> dict:
        return asdict(self)


def _edges_of(vertices: Sequence[int]) -> list[tuple[int, int]]:
    count = len(vertices)
    return [(vertices[i], vertices[(i + 1) % count]) for i in range(count)]


def _key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _nearest_on_segment(point: Point, start: Point, end: Point) -> tuple[float, ...]:
    along = [e - s for s, e in zip(start, end, strict=True)]
    length = sum(v * v for v in along)
    if length <= 0.0:
        return tuple(start)
    t = sum((p - s) * v for p, s, v in zip(point, start, along, strict=True)) / length
    t = max(0.0, min(1.0, t))
    return tuple(s + t * v for s, v in zip(start, along, strict=True))


def _walk(around: dict[int, list[int]], start: int, limit: int) -> dict[int, int]:
    """Vertices within `limit` boundary edges of `start`, with their distance."""
    found = {start: 0}
    queue = deque([start])
    while queue:
        here = queue.popleft()
        if found[here] < limit:
            for other in around[here]:
                if other not in found:
                    found[other] = found[here] + 1
                    queue.append(other)
    return found


def signed_offsets(graph: FaceGraph, labels: Sequence[str], first: str, second: str,
                   parameters: ReconstructionParameters) -> tuple[dict[int, float], dict]:
    """For the boundary between two labels: how far, and to which side, the smoothed
    boundary lies from each vertex near it.

    Positive means the vertex ends on the side of `first`. Vertices are welded
    ones. A boundary vertex that is frozen, or moves less than the snap distance,
    gets 0: the boundary stays on it.
    """
    edges = [link.edge for link in graph.links
             if {labels[link.first], labels[link.second]} == {first, second}]
    edges = sorted(set(edges))
    stats = {"boundary_vertex_count": 0, "frozen_vertex_count": 0, "moved_vertex_count": 0,
             "max_displacement": 0.0, "mean_edge_length": 0.0}
    if not edges:
        return {}, stats
    around: dict[int, list[int]] = {}
    for a, b in edges:
        around.setdefault(a, []).append(b)
        around.setdefault(b, []).append(a)
    unit = sum(distance(graph.place[a], graph.place[b]) for a, b in edges) / len(edges)
    stats.update(boundary_vertex_count=len(around), mean_edge_length=round(unit, 6))

    # Where the boundary must stay: where a third label or the mesh's edge is met,
    # where it ends or branches, and on anything thin.
    frozen = {vertex for vertex, others in around.items() if len(others) != 2}
    for vertex in around:
        if any(labels[face] not in (first, second) for face in graph.vertex_faces[vertex]):
            frozen.add(vertex)
    on_boundary = set(edges)
    seen_edges: set[tuple[int, int]] = set()
    for vertex in around:
        for face in graph.vertex_faces[vertex]:
            for a, b in _edges_of(graph.face_vertices[face]):
                edge = _key(a, b)
                if edge in seen_edges or edge in on_boundary:
                    continue
                seen_edges.add(edge)
                if a in around and b in around \
                        and b not in _walk(around, a, parameters.max_tooth_edges):
                    frozen.update((a, b))

    chains, loops = boundary_chains(edges)
    smoothed = {vertex: tuple(graph.place[vertex]) for vertex in around}
    limit = parameters.max_displacement * unit
    for _ in range(parameters.iterations):
        for factor in (parameters.shrink, parameters.inflate):
            moved = {}
            for vertex, others in around.items():
                if vertex in frozen:
                    continue
                here = smoothed[vertex]
                middle = [(a + b) / 2.0 for a, b in zip(smoothed[others[0]], smoothed[others[1]],
                                                        strict=True)]
                moved[vertex] = tuple(h + factor * (m - h)
                                      for h, m in zip(here, middle, strict=True))
            smoothed.update(moved)
    for vertex in around:   # never further from where it was than allowed
        offset = distance(smoothed[vertex], graph.place[vertex])
        if offset > limit:
            origin = graph.place[vertex]
            smoothed[vertex] = tuple(o + (s - o) * limit / offset
                                     for o, s in zip(origin, smoothed[vertex], strict=True))

    def to_curve(point: Point, near: Sequence[int]) -> tuple[float, tuple[float, ...]]:
        best = (math.inf, tuple(point))
        for vertex in near:
            for other in around[vertex]:
                spot = _nearest_on_segment(point, smoothed[vertex], smoothed[other])
                gap = distance(point, spot)
                if gap < best[0]:
                    best = (gap, spot)
        return best

    offsets: dict[int, float] = {}
    for vertex in sorted(around):
        if vertex in frozen:
            offsets[vertex] = 0.0
            continue
        origin = graph.place[vertex]
        gap, spot = to_curve(origin, [vertex, *around[vertex]])
        if gap < parameters.snap * unit:
            offsets[vertex] = 0.0
            continue
        # Which way the boundary went: towards the faces of `first`, or away.
        inward = [0.0, 0.0, 0.0]
        for face in graph.vertex_faces[vertex]:
            sign = 1.0 if labels[face] == first else -1.0
            for axis in range(3):
                inward[axis] += sign * graph.areas[face] * (graph.centers[face][axis]
                                                            - origin[axis])
        towards = sum((s - o) * i for s, o, i in zip(spot, origin, inward, strict=True))
        if towards == 0.0:
            offsets[vertex] = 0.0
            continue
        # The boundary moved into `first`, so this vertex is now on the other side.
        offsets[vertex] = -gap if towards > 0.0 else gap
        stats["moved_vertex_count"] += 1
        stats["max_displacement"] = max(stats["max_displacement"], gap)
    stats["frozen_vertex_count"] = len(frozen)
    stats["max_displacement"] = round(stats["max_displacement"], 6)
    stats["chain_count"], stats["loop_count"] = len(chains), len(loops)

    # Vertices beside the boundary keep their side, at their distance from the curve.
    for vertex in sorted(around):
        for face in graph.vertex_faces[vertex]:
            for other in graph.face_vertices[face]:
                if other in offsets:
                    continue
                sides = {labels[f] for f in graph.vertex_faces[other]}
                if sides == {first} or sides == {second}:
                    near = [v for f in graph.vertex_faces[other]
                            for v in graph.face_vertices[f] if v in around]
                    gap = max(to_curve(graph.place[other], near)[0], parameters.snap * unit)
                    offsets[other] = gap if sides == {first} else -gap
    return offsets, stats


def plan_cut(
    positions: Sequence[Point],
    polygons: Sequence[Sequence[int]],
    labels: Sequence[str],
    weld_tolerance: float,
    parameters: ReconstructionParameters | None = None,
) -> dict:
    """Plan where to cut a mesh so that its label boundaries run smoother.

    Returns
      status        `planned`, `unchanged` (nothing would be gained) or `rejected`
      reasons       why it was rejected
      edge_splits   [vertex a, vertex b, t]: a new vertex at a + t (b - a); the
                    k-th has index len(positions) + k
      polygons, labels, source_faces
                    the mesh after the cut: every polygon, its label and the
                    polygon it came from
      face_splits   [source face, new vertex or vertex, the same]: the chord that
                    divides a face
      boundary, label_counts, pairs
                    measurements before and after
    The vertices of `positions` are neither moved nor merged.
    """
    parameters = parameters or ReconstructionParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    welded = weld_by_position(positions, weld_tolerance)
    graph = build_face_graph(positions, polygons, welded)
    before = boundary_metrics(graph, labels)
    plan = {
        "status": "unchanged", "reasons": [], "parameters": parameters.as_dict(),
        "edge_splits": [], "face_splits": [], "polygons": [list(p) for p in polygons],
        "labels": list(labels), "source_faces": list(range(len(polygons))),
        "pairs": [], "boundary": {"before": before, "after": before, "irregularity_change": 0.0},
        "label_counts": {"before": label_counts(labels, graph.areas),
                         "after": label_counts(labels, graph.areas)},
        "faces_cut": 0, "faces_relabelled": 0, "vertices_added": 0,
        "max_displacement": 0.0,
    }
    present = [name for name in SEMANTIC_LABELS if name in set(labels)]
    side: dict[int, tuple[str, float]] = {}    # welded vertex -> (label of the + side pair, s)
    pair_of: dict[int, tuple[str, str]] = {}
    for position, first in enumerate(present):
        for second in present[position + 1:]:
            offsets, stats = signed_offsets(graph, labels, first, second, parameters)
            if not stats["boundary_vertex_count"]:
                continue
            plan["pairs"].append({"labels": [first, second], **stats})
            plan["max_displacement"] = max(plan["max_displacement"], stats["max_displacement"])
            for vertex, value in offsets.items():
                if vertex in pair_of:      # near two boundaries: leave it where it is
                    side[vertex] = ("", 0.0)
                    continue
                pair_of[vertex] = (first, second)
                side[vertex] = (first, value)

    def sign_of(vertex: int, pair: tuple[str, str]) -> float:
        """The signed offset of a welded vertex with respect to a pair; 0 if it has none."""
        return side[vertex][1] if pair_of.get(vertex) == pair else 0.0

    new_vertex: dict[tuple[int, int], int] = {}
    new_polygons: list[list[int]] = []
    new_labels: list[str] = []
    sources: list[int] = []
    for face, polygon in enumerate(polygons):
        pairs_here = {pair_of[welded[v]] for v in polygon if welded[v] in pair_of}
        pair = next(iter(pairs_here)) if len(pairs_here) == 1 else None
        if pair is None or labels[face] not in pair:
            new_polygons.append(list(polygon))
            new_labels.append(labels[face])
            sources.append(face)
            continue
        # Walk round the face, putting a vertex wherever the curve crosses an edge.
        ring: list[tuple[int, float]] = []
        for a, b in _edges_of(list(polygon)):
            sa, sb = sign_of(welded[a], pair), sign_of(welded[b], pair)
            ring.append((a, sa))
            if sa * sb < 0.0:
                edge = _key(a, b)
                if edge not in new_vertex:
                    low, high = edge
                    s_low, s_high = sign_of(welded[low], pair), sign_of(welded[high], pair)
                    t = abs(s_low) / (abs(s_low) + abs(s_high))
                    new_vertex[edge] = len(positions) + len(plan["edge_splits"])
                    plan["edge_splits"].append([low, high, round(t, 9)])
                ring.append((new_vertex[edge], 0.0))
        signs = [value for _, value in ring if value != 0.0]
        crossing = [index for index, (_, value) in enumerate(ring) if value == 0.0
                    and _differs(ring, index)]
        pieces = [ring]
        if len(crossing) == 2 and min((crossing[1] - crossing[0]) % len(ring),
                                      (crossing[0] - crossing[1]) % len(ring)) > 1:
            i, j = crossing
            pieces = [ring[i:j + 1], ring[j:] + ring[:i + 1]]
            plan["face_splits"].append([face, ring[i][0], ring[j][0]])
            plan["faces_cut"] += 1
        for piece in pieces:
            values = [value for _, value in piece if value != 0.0]
            if not values or (len(pieces) == 1 and min(signs) < 0.0 < max(signs)):
                label = labels[face]     # nothing to go by, or a face the curve crosses twice
            else:
                label = pair[0] if sum(values) > 0.0 else pair[1]
            if label != labels[face] and len(pieces) == 1:
                plan["faces_relabelled"] += 1
            new_polygons.append([vertex for vertex, _ in piece])
            new_labels.append(label)
            sources.append(face)

    if not plan["edge_splits"] and new_labels == list(labels):
        return plan
    new_positions = [tuple(p) for p in positions]
    for low, high, t in plan["edge_splits"]:
        new_positions.append(tuple(a + t * (b - a) for a, b in
                                   zip(positions[low], positions[high], strict=True)))
    cut_graph = build_face_graph(new_positions, new_polygons,
                                 weld_by_position(new_positions, weld_tolerance))
    after = boundary_metrics(cut_graph, new_labels)
    counts_after = label_counts(new_labels, cut_graph.areas)
    plan.update(polygons=new_polygons, labels=new_labels, source_faces=sources,
                vertices_added=len(plan["edge_splits"]),
                boundary={"before": before, "after": after,
                          "irregularity_change": irregularity_change(before, after)},
                max_displacement=round(plan["max_displacement"], 6))
    plan["label_counts"]["after"] = counts_after

    reasons = []
    for name in SEMANTIC_LABELS:
        change = abs(counts_after[name]["area_ratio"]
                     - plan["label_counts"]["before"][name]["area_ratio"])
        if change > parameters.max_area_change_ratio:
            reasons.append("label_area_changed_too_much")
            break
    index = {name: number for number, name in enumerate((*SEMANTIC_LABELS, "unknown"))}
    regions_before = _region_counts(graph, [index[label] for label in labels])
    regions_after = _region_counts(cut_graph, [index[label] for label in new_labels])
    if regions_before != regions_after:
        reasons.append("regions_split_or_merged")
    mean_area = sum(graph.areas) / max(1, len(graph.areas))
    slivers = sum(1 for face, source in enumerate(sources)
                  if cut_graph.areas[face] < parameters.min_face_area_ratio * mean_area
                  and graph.areas[source] >= parameters.min_face_area_ratio * mean_area)
    plan["sliver_face_count"] = slivers
    if slivers:
        reasons.append("sliver_faces")
    if cut_graph.non_manifold_edge_count > graph.non_manifold_edge_count:
        reasons.append("non_manifold_edges_added")
    change = plan["boundary"]["irregularity_change"]
    if reasons:
        plan.update(status="rejected", reasons=reasons)
    elif change is None or change > -parameters.min_improvement:
        plan["status"] = "unchanged"
    else:
        plan["status"] = "planned"
    return plan


def _differs(ring: Sequence[tuple[int, float]], index: int) -> bool:
    """Is this zero vertex between a positive and a negative stretch of the ring?"""
    count = len(ring)
    before = next((ring[(index - step) % count][1] for step in range(1, count)
                   if ring[(index - step) % count][1] != 0.0), 0.0)
    after = next((ring[(index + step) % count][1] for step in range(1, count)
                  if ring[(index + step) % count][1] != 0.0), 0.0)
    return before * after < 0.0


def _region_counts(graph: FaceGraph, assignment: Sequence[int]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for region in label_regions(graph, assignment):
        counts[assignment[region[0]]] = counts.get(assignment[region[0]], 0) + 1
    return counts
