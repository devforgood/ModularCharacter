"""Bind explicit region influences to a specific immutable mesh topology.

This Blender-independent adapter validates vertex-index coverage and source
identity, then delegates weight normalization. It never reads or mutates mesh
geometry and never infers region membership from spatial proximity.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from modularcharacter.core.body_region_blending import normalize_region_blend_weights
from modularcharacter.core.body_region_falloff import FALLOFF_METHOD


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _checked_binding(
    mesh_manifest: Mapping,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
) -> dict:
    """The identity of the mesh a manifest describes, once it is the expected one."""
    if not isinstance(mesh_manifest, Mapping):
        raise ValueError("mesh_manifest must be a mapping")

    asset_hash = mesh_manifest.get("asset_sha256")
    topology_hash = mesh_manifest.get("topology_sha256")
    vertex_count = mesh_manifest.get("vertex_count")

    for label, value in (
        ("mesh_manifest.asset_sha256", asset_hash),
        ("expected_asset_sha256", expected_asset_sha256),
        ("mesh_manifest.topology_sha256", topology_hash),
        ("expected_topology_sha256", expected_topology_sha256),
    ):
        if not isinstance(value, str) or not _SHA256.fullmatch(value):
            raise ValueError(f"{label} must be a lowercase SHA-256 digest")

    if asset_hash != expected_asset_sha256:
        raise ValueError("mesh asset hash does not match the expected source")
    if topology_hash != expected_topology_sha256:
        raise ValueError("mesh topology hash does not match the expected topology")
    if isinstance(vertex_count, bool) or not isinstance(vertex_count, int) or vertex_count <= 0:
        raise ValueError("mesh_manifest.vertex_count must be a positive integer")
    return {
        "asset_sha256": asset_hash,
        "topology_sha256": topology_hash,
        "vertex_count": vertex_count,
    }


def bind_mesh_region_weights(
    mesh_manifest: Mapping,
    *,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
    region_ids: Sequence[str],
    adjacency: Mapping[str, Sequence[str]],
    vertex_region_influences: Mapping[int, Mapping[str, float]],
    protected_vertex_indices: Sequence[int] = (),
) -> dict:
    """Validate explicit per-vertex influences against a hash-bound mesh manifest."""
    binding = _checked_binding(mesh_manifest, expected_asset_sha256, expected_topology_sha256)
    vertex_count = binding["vertex_count"]
    if not isinstance(vertex_region_influences, Mapping):
        raise ValueError("vertex_region_influences must be a mapping")

    supplied_indices = set(vertex_region_influences)
    if any(isinstance(index, bool) or not isinstance(index, int) for index in supplied_indices):
        raise ValueError("vertex indices must be integers")
    invalid = sorted(index for index in supplied_indices if index < 0 or index >= vertex_count)
    if invalid:
        raise ValueError(f"vertex indices are outside the mesh: {invalid}")
    if len(supplied_indices) != vertex_count:
        missing_count = vertex_count - len(supplied_indices)
        raise ValueError(f"vertex influence coverage is incomplete: {missing_count} vertices missing")

    if isinstance(protected_vertex_indices, (str, bytes)) or not isinstance(protected_vertex_indices, Sequence):
        raise ValueError("protected_vertex_indices must be a sequence")
    # Validate before constructing a set so malformed, unhashable entries
    # consistently fail with the adapter's public ValueError contract.
    if any(
        isinstance(index, bool) or not isinstance(index, int)
        for index in protected_vertex_indices
    ):
        raise ValueError("protected vertex indices must be integers")
    protected = set(protected_vertex_indices)
    invalid_protected = sorted(index for index in protected if index < 0 or index >= vertex_count)
    if invalid_protected:
        raise ValueError(f"protected vertex indices are outside the mesh: {invalid_protected}")

    samples = {str(index): vertex_region_influences[index] for index in range(vertex_count)}
    normalized = normalize_region_blend_weights(
        region_ids,
        adjacency,
        samples,
        protected_sample_ids=[str(index) for index in sorted(protected)],
    )
    # Normalization sorts by sample ID as text ("10" before "2"); the displacement step
    # reads the samples in vertex order.
    ordered = sorted(normalized["samples"], key=lambda sample: int(sample["sample_id"]))
    review_count = sum(sample["status"] == "needs_review" for sample in ordered)
    return {
        "schema_version": "1.0",
        "method": "hash_bound_explicit_vertex_region_adapter_v1",
        "mesh_binding": binding,
        "normalized_influences": ordered,
        "summary": {
            "vertex_count": vertex_count,
            "normalized_vertex_count": vertex_count - review_count,
            "needs_review_vertex_count": review_count,
        },
        "limitations": [
            "region_influences_are_caller_supplied",
            "hash_binding_does_not_prove_semantic_mesh_identity",
            "no_mesh_geometry_or_topology_is_read_or_modified",
            "no_spatial_falloff_or_smoothing_is_generated",
            "protected_vertices_require_review",
            "requires_human_approval_before_any_geometry_application",
        ],
    }


def bind_region_falloff(
    mesh_manifest: Mapping,
    falloff: Mapping,
    *,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
) -> dict:
    """Bind a result of generate_geodesic_region_falloff to the mesh its edges came from.

    The result can be given to apply_bounded_region_displacements. Only the vertex count
    can be compared: that the edges are those of this mesh is the caller's word.
    """
    binding = _checked_binding(mesh_manifest, expected_asset_sha256, expected_topology_sha256)
    if not isinstance(falloff, Mapping) or falloff.get("method") != FALLOFF_METHOD:
        raise ValueError("falloff must be a result of generate_geodesic_region_falloff")
    if falloff.get("vertex_count") != binding["vertex_count"]:
        raise ValueError("falloff vertex count does not match the mesh")
    return {
        **falloff,
        "mesh_binding": binding,
        "limitations": [
            *falloff["limitations"], "hash_binding_does_not_prove_falloff_edges_are_of_this_mesh"],
    }
