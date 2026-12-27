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
    vertex maps region IDs to strengths in [0, 1]. For each region, a multi-source
    Dijkstra pass finds the nearest seed; cubic smoothstep falloff reaches zero at
    the requested geodesic radius. Protected vertices are not traversed and remain
    needs_review. The result is metadata only and never edits a mesh.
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
        distances = [math.inf] * vertex_count
        strengths = [0.0] * vertex_count
        queue = []
        for index, strength in sources:
            if strength > strengths[index]:
                distances[index] = 0.0
                strengths[index] = strength
                heapq.heappush(queue, (0.0, index, strength))
        while queue:
            distance, current, source_strength = heapq.heappop(queue)
            if distance > distances[current] + 1e-12 or source_strength < strengths[current] - 1e-12:
                continue
            for neighbor, edge_length in graph[current]:
                if neighbor in protected:
                    continue
                candidate_distance = distance + edge_length
                if candidate_distance > radius:
                    continue
                if candidate_distance < distances[neighbor] - 1e-12:
                    distances[neighbor] = candidate_distance
                    strengths[neighbor] = source_strength
                    heapq.heappush(queue, (candidate_distance, neighbor, source_strength))
                elif math.isclose(candidate_distance, distances[neighbor], rel_tol=1e-12, abs_tol=1e-12):
                    if source_strength > strengths[neighbor]:
                        strengths[neighbor] = source_strength
                        heapq.heappush(queue, (candidate_distance, neighbor, source_strength))
        for index, distance in enumerate(distances):
            if index in protected or not math.isfinite(distance) or distance > radius:
                continue
            t = min(1.0, max(0.0, distance / radius))
            smooth = 1.0 - (3.0 * t * t - 2.0 * t * t * t)
            value = strengths[index] * smooth
            if value > 1e-12:
                raw_by_vertex[index][region_id] = value

    samples = {str(index): raw_by_vertex[index] for index in range(vertex_count)}
    normalized = normalize_region_blend_weights(
        region_ids,
        region_adjacency,
        samples,
        protected_sample_ids=[str(index) for index in sorted(protected)],
    )
    review_count = sum(sample["status"] == "needs_review" for sample in normalized["samples"])
    return {
        "schema_version": "1.0",
        "method": "weighted_mesh_geodesic_smoothstep_region_falloff_v1",
        "status": "needs_review" if review_count else "candidate",
        "vertex_count": vertex_count,
        "falloff_radius": radius,
        "normalized_influences": normalized["samples"],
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
            "nearest_seed_geodesic_falloff_not_anatomical_inference",
            "protected_vertices_block_propagation_and_require_review",
            "outside_radius_vertices_require_review",
            "no_mesh_or_attribute_edits",
            "candidate_requires_geometry_validation_and_human_approval",
        ],
    }
