"""The line between differently labelled faces, and how ragged it is.

Irregularity is defined here once so that a labelling can be compared before and
after refinement: it is the mean turning angle, in degrees, at the vertices of
the boundary where exactly two boundary edges meet. A boundary that runs
straight along the mesh scores 0; one that zigzags along a row of equilateral
triangles scores 120. A circle of n edges scores 360 / n.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import median

from modularcharacter.core.segmentation.features import distance
from modularcharacter.core.segmentation.graph import FaceGraph

SHORT_EDGE_RATIO = 0.1   # of the median boundary edge length


def boundary_edges(graph: FaceGraph, labels: Sequence[object]) -> dict[tuple[int, int], str]:
    """Edges between faces of different labels, each with the two labels it parts."""
    found: dict[tuple[int, int], str] = {}
    for link in graph.links:
        first, second = labels[link.first], labels[link.second]
        if first != second:
            found.setdefault(link.edge, "|".join(sorted((str(first), str(second)))))
    return found


def boundary_chains(edges: Sequence[tuple[int, int]]) -> tuple[list[list[int]], list[list[int]]]:
    """Split boundary edges into open chains and closed loops of vertices.

    A chain ends where the boundary ends or branches. A loop is listed without
    repeating its first vertex.
    """
    around: dict[int, list[int]] = {}
    for a, b in edges:
        around.setdefault(a, []).append(b)
        around.setdefault(b, []).append(a)
    unused = {(a, b) if a < b else (b, a) for a, b in edges}

    def walk(start: int, following: int) -> list[int]:
        chain = [start, following]
        unused.discard((start, following) if start < following else (following, start))
        while len(around[chain[-1]]) == 2 and chain[-1] != start:
            previous, here = chain[-2], chain[-1]
            onward = around[here][0] if around[here][0] != previous else around[here][1]
            edge = (here, onward) if here < onward else (onward, here)
            if edge not in unused:
                break
            unused.discard(edge)
            chain.append(onward)
        return chain

    chains, loops = [], []
    for vertex in sorted(around):
        if len(around[vertex]) != 2:
            for following in sorted(around[vertex]):
                edge = (vertex, following) if vertex < following else (following, vertex)
                if edge in unused:
                    chains.append(walk(vertex, following))
    for vertex in sorted(around):
        for following in sorted(around[vertex]):
            edge = (vertex, following) if vertex < following else (following, vertex)
            if edge in unused:
                loop = walk(vertex, following)
                loops.append(loop[:-1] if loop[-1] == loop[0] else loop)
    return chains, loops


def _turning(before, here, after) -> float | None:
    first = [b - a for a, b in zip(before, here, strict=True)]
    second = [b - a for a, b in zip(here, after, strict=True)]
    lengths = math.sqrt(sum(v * v for v in first)) * math.sqrt(sum(v * v for v in second))
    if lengths <= 0.0:
        return None
    cosine = sum(a * b for a, b in zip(first, second, strict=True)) / lengths
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def boundary_metrics(graph: FaceGraph, labels: Sequence[object]) -> dict:
    """Size, shape and irregularity of the boundary a labelling draws on a mesh."""
    edges = boundary_edges(graph, labels)
    chains, loops = boundary_chains(list(edges))
    degree: dict[int, int] = {}
    for a, b in edges:
        degree[a] = degree.get(a, 0) + 1
        degree[b] = degree.get(b, 0) + 1
    lengths = [distance(graph.place[a], graph.place[b]) for a, b in edges]
    turns: list[float] = []
    for chain in chains:
        for position in range(1, len(chain) - 1):
            turns.append(_turning(*(graph.place[v] for v in chain[position - 1:position + 2])))
    for loop in loops:
        if len(loop) >= 3:
            for position in range(len(loop)):
                turns.append(_turning(graph.place[loop[position - 1]], graph.place[loop[position]],
                                      graph.place[loop[(position + 1) % len(loop)]]))
    measured = [turn for turn in turns if turn is not None]
    typical = median(lengths) if lengths else 0.0
    pairs: dict[str, int] = {}
    for pair in edges.values():
        pairs[pair] = pairs.get(pair, 0) + 1
    return {
        "edge_count": len(edges),
        "length": round(sum(lengths), 6),
        "loop_count": len(loops),
        "open_chain_count": len(chains),
        "branch_point_count": sum(1 for count in degree.values() if count > 2),
        "end_point_count": sum(1 for count in degree.values() if count == 1),
        "short_edge_count": sum(1 for length in lengths if length < SHORT_EDGE_RATIO * typical),
        "edges_by_label_pair": dict(sorted(pairs.items())),
        "irregularity": round(sum(measured) / len(measured), 4) if measured else None,
        "max_turning_degrees": round(max(measured), 4) if measured else None,
    }


def irregularity_change(before: dict, after: dict) -> float | None:
    """Relative change of irregularity; -0.5 is half as ragged. None when not measurable."""
    first, second = before.get("irregularity"), after.get("irregularity")
    if first is None or second is None or first <= 0.0:
        return None
    return round((second - first) / first, 4)
