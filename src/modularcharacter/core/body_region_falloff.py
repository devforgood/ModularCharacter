"""Generate smooth region falloff from explicit mesh-surface seed labels.

This pure-Python module uses weighted mesh-edge geodesic distance. It does not
infer anatomical seeds, mesh topology, region adjacency, or protected seams.
Protected vertices are barriers and are always routed to review.
"""
from __future__ import annotations

import heapq
import math
from collections.abc import Mapping, Sequence

from modularcharacter.core.body_region_blending import normalize_region_blend_weights

FALLOFF_METHOD = "weighted_mesh_geodesic_smoothstep_region_falloff_v1"


def _positive_finite(label: str, value: object) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be finite and positive")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be finite and positive") from exc
    if not math.isfinite(result) or result <= 0.0:
        raise ValueError(f"{label} must be finite and positive")
    return result


def _distances_within(
    graph: Sequence[Sequence[tuple[int, float]]],
    sources: Sequence[int],
    radius: float,
    barriers: set[int],
) -> dict[int, float]:
    """Distance along the edges to the nearest source, for every vertex inside the radius."""
    distances = {index: 0.0 for index in sources}
    queue = [(0.0, index) for index in sources]
    heapq.heapify(queue)
    while queue:
        distance, current = heapq.heappop(queue)
        if distance > distances[current]:
            continue
        for neighbor, edge_length in graph[current]:
            candidate = distance + edge_length
            if (neighbor in barriers or candidate > radius
                    or candidate >= distances.get(neighbor, math.inf)):
                continue
            distances[neighbor] = candidate
            heapq.heappush(queue, (candidate, neighbor))
    return distances


def _smooth_falloff(distance: float, radius: float) -> float:
    """1 at the seed, 0 at the radius, level at both ends."""
    t = min(1.0, distance / radius)
    return 1.0 - t * t * (3.0 - 2.0 * t)


def generate_geodesic_region_falloff(
    vertex_count: int,
    mesh_edges: Sequence[Sequence[float]],
    region_ids: Sequence[str],
    region_adjacency: Mapping[str, Sequence[str]],
    seed_vertex_influences: Mapping[int, Mapping[str, float]],
    *,
    falloff_radius: float,
    protected_vertex_indices: Sequence[int] = (),
) -> dict:
    """Create normalized per-vertex region weights using smooth geodesic falloff.

    Each mesh edge is a triple of vertex_a, vertex_b and length. Each seed
    vertex maps region IDs to strengths in (0, 1]. A region's influence on a vertex is
    the largest seed strength times falloff any of its seeds gives there; cubic
    smoothstep falloff reaches zero at the requested geodesic radius. Protected
    vertices are not traversed and remain needs_review.

    The weights of a vertex sum to one, so they say which regions share it and no longer
    how far it is from a seed. influence_strength keeps that: the sum of the influences,
    at most 1. Moving a vertex by its weights alone would end in a step at the radius.
    The result is metadata only and never edits a mesh.
    """
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count <= 0:
        raise ValueError("vertex_count must be a positive integer")
    radius = _positive_finite("falloff_radius", falloff_radius)
    if isinstance(mesh_edges, (str, bytes)) or not isinstance(mesh_edges, Sequence):
        raise ValueError("mesh_edges must be a sequence")
    if not isinstance(seed_vertex_influences, Mapping) or not seed_vertex_influences:
        raise ValueError("seed_vertex_influences must be a non-empty mapping")
    if isinstance(protected_vertex_indices, (str, bytes)) or not isinstance(protected_vertex_indices, Sequence):
        raise ValueError("protected_vertex_indices must be a sequence")
    for index in protected_vertex_indices:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= vertex_count:
            raise ValueError("protected vertex indices must be in range")
    protected = set(protected_vertex_indices)
    if len(protected) != len(protected_vertex_indices):
        raise ValueError("protected vertex indices must be unique")

    graph: list[list[tuple[int, float]]] = [[] for _ in range(vertex_count)]
    seen_edges = set()
    for edge in mesh_edges:
        if isinstance(edge, (str, bytes)) or not isinstance(edge, Sequence) or len(edge) != 3:
            raise ValueError("each mesh edge must contain two vertex indices and a length")
        first, second, raw_length = edge
        if (isinstance(first, bool) or not isinstance(first, int)
                or isinstance(second, bool) or not isinstance(second, int)):
            raise ValueError("mesh edge vertex indices must be integers")
        if first < 0 or second < 0 or first >= vertex_count or second >= vertex_count:
            raise ValueError("mesh edge vertex index is outside the mesh")
        if first == second:
            raise ValueError("mesh edges cannot connect a vertex to itself")
        length = _positive_finite("mesh edge length", raw_length)
        key = (min(first, second), max(first, second))
        if key in seen_edges:
            raise ValueError("duplicate mesh edge")
        seen_edges.add(key)
        graph[first].append((second, length))
        graph[second].append((first, length))

    seeds: dict[int, dict[str, float]] = {}
    for raw_index, raw_regions in seed_vertex_influences.items():
        if isinstance(raw_index, bool) or not isinstance(raw_index, int):
            raise ValueError("seed vertex indices must be integers")
        if raw_index < 0 or raw_index >= vertex_count:
            raise ValueError("seed vertex index is outside the mesh")
        if raw_index in protected:
            raise ValueError("protected vertices cannot be falloff seeds")
        if not isinstance(raw_regions, Mapping) or not raw_regions:
            raise ValueError("each seed vertex must map to non-empty region strengths")
        parsed = {}
        for region_id, raw_strength in raw_regions.items():
            if not isinstance(region_id, str) or not region_id.strip():
                raise ValueError("seed region IDs must be non-empty strings")
            if isinstance(raw_strength, bool):
                raise ValueError("seed strengths must be finite values in (0, 1]")
            try:
                strength = float(raw_strength)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("seed strengths must be finite values in (0, 1]") from exc
            if not math.isfinite(strength) or strength <= 0.0 or strength > 1.0:
                raise ValueError("seed strengths must be finite values in (0, 1]")
            parsed[region_id] = strength
        seeds[raw_index] = parsed

    known_regions = set(region_ids)
    if any(region_id not in known_regions for values in seeds.values() for region_id in values):
        raise ValueError("seed references an unknown region")

    raw_by_vertex: list[dict[str, float]] = [dict() for _ in range(vertex_count)]
    for region_id in region_ids:
        sources = [(index, values[region_id]) for index, values in seeds.items() if region_id in values]
        if not sources:
            continue
        # Of seeds with one strength the nearest gives the most, so one pass for each
        # strength is enough. Taking the strength of the nearest seed alone would jump where
        # the nearest seed changes.
        for strength in sorted({strength for _, strength in sources}):
            nearest = _distances_within(
                graph, [index for index, value in sources if value == strength], radius, protected)
            for index, distance in nearest.items():
                value = strength * _smooth_falloff(distance, radius)
                if value > max(1e-12, raw_by_vertex[index].get(region_id, 0.0)):
                    raw_by_vertex[index][region_id] = value

    samples = {str(index): raw_by_vertex[index] for index in range(vertex_count)}
    normalized = normalize_region_blend_weights(
        region_ids,
        region_adjacency,
        samples,
        protected_sample_ids=[str(index) for index in sorted(protected)],
    )
    # Normalization sorts by sample ID as text ("10" before "2"); vertex order is wanted here.
    ordered = [
        {**sample, "influence_strength": (
            min(1.0, sum(raw_by_vertex[int(sample["sample_id"])].values()))
            if sample["status"] == "normalized" else 0.0)}
        for sample in sorted(normalized["samples"], key=lambda sample: int(sample["sample_id"]))
    ]
    review_count = sum(sample["status"] == "needs_review" for sample in ordered)
    return {
        "schema_version": "1.0",
        "method": FALLOFF_METHOD,
        "status": "needs_review" if review_count else "candidate",
        "vertex_count": vertex_count,
        "falloff_radius": radius,
        "normalized_influences": ordered,
        "summary": {
            "vertex_count": vertex_count,
            "normalized_vertex_count": vertex_count - review_count,
            "needs_review_vertex_count": review_count,
            "seed_vertex_count": len(seeds),
            "protected_vertex_count": len(protected),
        },
        "limitations": [
            "seed_regions_and_strengths_are_caller_supplied",
            "edge_lengths_and_topology_are_caller_supplied",
            "geodesic_falloff_not_anatomical_inference",
            "protected_vertices_block_propagation_and_require_review",
            "outside_radius_vertices_require_review",
            "no_mesh_or_attribute_edits",
            "candidate_requires_geometry_validation_and_human_approval",
        ],
    }
