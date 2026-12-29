"""Fit the incomplete regions of a body mesh to a template: inputs, solve and measures.

Reads what `modularcharacter body-fit` is given, checks that its files speak of the same
mesh and template, runs the solve and measures the result. Standard library only: it runs
in Blender's Python, and nothing here touches a mesh.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.body_reconstruction import summarize_geometry_checks
from modularcharacter.core.body_region_geometry_validation import (
    validate_deformed_triangles, validate_triangle_topology, validate_vertex_links,
)
from modularcharacter.core.body_region_solve import solve_region_displacements

REQUEST_VERSION = "1.0"
LIMITS = ("falloff_radius", "max_displacement", "max_residual_spread", "max_rms_error")
OPTIONAL_LIMITS = ("max_edge_displacement_delta",)
# Vertices this near lie in one place: a format split them at a seam.
SAME_PLACE = 1e-6

Point = Sequence[float]


class BodyFitError(ValueError):
    """What was given cannot be used for a fit."""


def _mapping(value: Any, name: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise BodyFitError(f"{name} must be a JSON object")
    return value


def _entries(value: Any, name: str) -> list:
    if not isinstance(value, list):
        raise BodyFitError(f"{name} must be a list")
    return value


def _only(value: Mapping, name: str, allowed: Sequence[str]) -> None:
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise BodyFitError(f"{name} has unknown fields: {', '.join(unknown)}")


def read_inputs(request: Any, profile: Any, assessment: Any, source_sha256: str) -> dict:
    """The arguments of a fit, from the three files a person gives.

    The assessment has to be of this source file and against this template; otherwise its
    region statuses say nothing about the mesh at hand.
    """
    request = _mapping(request, "the request")
    profile = _mapping(profile, "the template profile")
    assessment = _mapping(assessment, "the assessment report")
    _only(request, "the request", ("schema_version", "landmarks", "region_adjacency",
                                   "protected_vertex_indices", "limits"))
    if request.get("schema_version") != REQUEST_VERSION:
        raise BodyFitError(f"the request must have schema_version {REQUEST_VERSION}")
    source = _mapping(assessment.get("source"), "the assessment's source")
    reference = _mapping(assessment.get("reference"), "the assessment's reference")
    asset = _mapping(profile.get("asset"), "the template profile's asset")
    if source.get("sha256") != source_sha256:
        raise BodyFitError("the assessment report is of another file than the source mesh")
    if reference.get("kind") != "body_template" or reference.get("sha256") != asset.get("sha256"):
        raise BodyFitError("the assessment report was not made against this template")

    statuses: dict[str, str] = {}
    for entry in _entries(assessment.get("regions"), "the assessment's regions"):
        entry = _mapping(entry, "an assessed region")
        region_id = entry.get("region_id")
        if not isinstance(region_id, str) or region_id in statuses:
            raise BodyFitError("assessed regions need unique region_id values")
        statuses[region_id] = entry.get("status")
    known = {_mapping(entry, "a template region").get("region_id")
             for entry in _entries(profile.get("regions"), "the template's regions")}
    if set(statuses) - known:
        raise BodyFitError("assessed regions the template does not have: "
                           + ", ".join(sorted(set(statuses) - known)))

    scale = profile.get("unit_scale")
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 0 < scale < math.inf:
        raise BodyFitError("the template profile needs a positive unit_scale")
    template = {_mapping(entry, "a template landmark").get("landmark_id"): entry
                for entry in _entries(profile.get("landmarks"), "the template's landmarks")}

    region_landmarks: dict[str, list[str]] = {region_id: [] for region_id in statuses}
    template_landmarks, vertices, confidences = [], {}, {}
    for landmark_id, entry in sorted(_mapping(request.get("landmarks"), "landmarks").items()):
        entry = _mapping(entry, f"landmark {landmark_id}")
        _only(entry, f"landmark {landmark_id}", ("vertex_index", "confidence", "evidence"))
        if landmark_id not in template:
            raise BodyFitError(f"the template has no landmark {landmark_id}")
        index = entry.get("vertex_index")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise BodyFitError(f"landmark {landmark_id} needs a vertex_index")
        marked = template[landmark_id]
        regions = [region_id for region_id in marked.get("region_ids", ())
                   if region_id in statuses]
        if not regions:
            raise BodyFitError(f"landmark {landmark_id} is in no assessed region")
        for region_id in regions:
            region_landmarks[region_id].append(landmark_id)
        position = marked.get("position")
        if (not isinstance(position, list) or len(position) != 3
                or any(isinstance(value, bool) or not isinstance(value, (int, float))
                       for value in position)):
            raise BodyFitError(f"the template's landmark {landmark_id} needs a position")
        template_landmarks.append({
            "landmark_id": landmark_id, "position": [value * scale for value in position],
            "confidence": marked.get("confidence")})
        vertices[landmark_id], confidences[landmark_id] = index, entry.get("confidence")

    adjacency: dict[str, list[str]] = {region_id: [] for region_id in statuses}
    for pair in _entries(request.get("region_adjacency"), "region_adjacency"):
        if (not isinstance(pair, list) or len(pair) != 2 or pair[0] == pair[1]
                or any(region_id not in statuses for region_id in pair)):
            raise BodyFitError("region_adjacency holds pairs of different assessed regions")
        for one, other in (pair, pair[::-1]):
            if other not in adjacency[one]:
                adjacency[one].append(other)

    limits = _mapping(request.get("limits"), "limits")
    _only(limits, "limits", LIMITS + OPTIONAL_LIMITS)
    for name in LIMITS + OPTIONAL_LIMITS:
        value = limits.get(name)
        if name not in limits and name in OPTIONAL_LIMITS:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
                0 < value < math.inf):
            raise BodyFitError(f"limits.{name} must be a positive number")
    protected = _entries(request.get("protected_vertex_indices", []), "protected_vertex_indices")
    if any(isinstance(index, bool) or not isinstance(index, int) or index < 0
           for index in protected):
        raise BodyFitError("protected_vertex_indices must be vertex indices")
    return {
        "asset_id": source.get("asset_id"), "region_statuses": statuses,
        "region_adjacency": adjacency, "region_landmark_ids": region_landmarks,
        "template_landmarks": template_landmarks, "landmark_vertex_indices": vertices,
        "landmark_confidences": confidences, "protected_vertex_indices": sorted(set(protected)),
        "limits": {name: float(value) for name, value in limits.items()},
        "unused_template_landmarks": sorted(set(template) - set(vertices))}


def places_of(points: Sequence[Point]) -> list[int]:
    """For each vertex the first vertex that lies in its place."""
    cells: dict[tuple[int, ...], list[int]] = {}
    first = []
    for index, point in enumerate(points):
        cell = tuple(math.floor(value / SAME_PLACE) for value in point)
        near = (other for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
                for other in cells.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ())
                if math.dist(point, points[other]) <= SAME_PLACE)
        found = min(near, default=index)
        if found == index:
            cells.setdefault(cell, []).append(index)
        first.append(found)
    return first


def _percentile(ordered: Sequence[float], share: float) -> float:
    """Nearest rank."""
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def _area(points: Sequence[Point], triangle: Sequence[int]) -> float:
    a, b, c = (points[index] for index in triangle)
    u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
    return 0.5 * math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2],
                            u[0] * v[1] - u[1] * v[0])


def _volume(points: Sequence[Point], triangles: Sequence[Sequence[int]]) -> float:
    total = 0.0
    for a, b, c in ((points[i] for i in triangle) for triangle in triangles):
        total += (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2])
                  + a[2] * (b[0] * c[1] - b[1] * c[0]))
    return total / 6.0


def fit_body(points: Sequence[Point], edges: Sequence[Sequence[int]],
             triangles: Sequence[Sequence[int]], inputs: Mapping, *,
             asset_sha256: str, topology_sha256: str) -> tuple[dict, dict]:
    """The displacement for the candidate mesh, and what the report says of it.

    Vertices in one place are one here, as on the surface they come from: they get one
    displacement, and an influence passes from one side of a seam to the other.
    """
    count = len(points)
    asked = [*inputs["landmark_vertex_indices"].values(), *inputs["protected_vertex_indices"]]
    if any(index >= count for index in asked):
        raise BodyFitError(f"a vertex index is outside the mesh of {count} vertices")
    place = places_of(points)
    kept = sorted(set(place))
    number = {index: position for position, index in enumerate(kept)}
    one = [number[index] for index in place]
    welded = [points[index] for index in kept]
    joined = {tuple(sorted((one[a], one[b]))) for a, b in edges if one[a] != one[b]}
    faces = [face for face in (tuple(one[index] for index in triangle) for triangle in triangles)
             if len(set(face)) == 3]
    marks = {name: one[index] for name, index in inputs["landmark_vertex_indices"].items()}
    protected = sorted({one[index] for index in inputs["protected_vertex_indices"]})
    limits = inputs["limits"]
    solved = solve_region_displacements(
        welded, [(a, b, math.dist(welded[a], welded[b])) for a, b in sorted(joined)],
        {"asset_sha256": asset_sha256, "topology_sha256": topology_sha256,
         "vertex_count": len(welded)},
        inputs["template_landmarks"],
        [{"landmark_id": name, "position": list(welded[index]),
          "confidence": inputs["landmark_confidences"][name]}
         for name, index in marks.items()],
        expected_asset_sha256=asset_sha256, expected_topology_sha256=topology_sha256,
        region_statuses=inputs["region_statuses"], region_adjacency=inputs["region_adjacency"],
        region_landmark_ids=inputs["region_landmark_ids"], landmark_vertex_indices=marks,
        protected_vertex_indices=protected, **{name: limits[name] for name in LIMITS})
    derived = solved["derived_vertices"]
    moved = [math.dist(a, b) for a, b in zip(welded, derived, strict=True)]
    # A vertex belongs to the region with the most influence on it.
    owner = [max(sorted(sample["weights"]), key=sample["weights"].get)
             if sample["weights"] else None for sample in solved["vertex_influences"]]
    before = dict.fromkeys([*inputs["region_statuses"], None], 0.0)
    after = dict(before)
    for face in faces:
        for total, places in ((before, welded), (after, derived)):
            for index in face:
                total[owner[index]] += _area(places, face) / 3.0
    regions = []
    for region in solved["regions"]:
        name = region["region_id"]
        own = sorted(moved[index] for index in range(len(welded)) if owner[index] == name)
        regions.append({
            **region, "vertex_count": len(own),
            "moved_vertex_count": sum(value > 1e-12 for value in own),
            "displacement": {"max": own[-1], "mean": sum(own) / len(own),
                             "p50": _percentile(own, 0.5), "p95": _percentile(own, 0.95),
                             } if own else None,
            "surface_area_before": before[name], "surface_area_after": after[name]})

    topology = validate_triangle_topology(len(welded), faces)
    closed = not (topology["boundary_edges"] or topology["non_manifold_edges"]
                  or topology["inconsistent_winding_edges"])
    checks = summarize_geometry_checks(
        geometry=validate_deformed_triangles(welded, derived, faces),
        topology=topology, vertex_links=validate_vertex_links(len(welded), faces))
    reasons = set(checks["review_reasons"])
    reasons.update(reason for region in regions for reason in region["review_reasons"])
    reasons.update(reason for region in regions for reason in region["held_reasons"]
                   if reason != "assessment_does_not_ask_for_fitting"
                   and region["assessment_status"] in ("partial", "missing_geometry"))
    held = solved["summary"]["needs_review_vertex_count"]
    changed = solved["summary"]["moved_vertex_count"] > 0
    if held and changed:
        reasons.add("vertices_without_a_decided_region")
    displacement = {
        "status": solved["status"],
        "mesh_binding": {**solved["mesh_binding"], "vertex_count": count},
        "derived_vertices": [
            [value + derived[one[index]][axis] - welded[one[index]][axis]
             for axis, value in enumerate(points[index])] for index in range(count)]}
    return displacement, {
        "status": "needs_review" if reasons else "candidate" if changed else "no_change",
        "review_reasons": sorted(reasons),
        "mesh": {"vertex_count": count, "place_count": len(welded),
                 "triangle_count": len(triangles), "closed": closed,
                 "volume_before": _volume(welded, faces) if closed else None,
                 "volume_after": _volume(derived, faces) if closed else None,
                 "surface_area_undecided": before[None]},
        "vertices": {"moved": solved["summary"]["moved_vertex_count"], "undecided": held,
                     "protected": len(protected),
                     "max_displacement": solved["summary"]["max_applied_displacement"]},
        "registration": {key: solved["registration"][key] for key in (
            "status", "method", "landmark_count", "fit_landmark_count", "rms_error",
            "transform_source_to_template", "residuals")},
        "regions": regions, "geometry_validation": checks,
        "unused_template_landmarks": inputs["unused_template_landmarks"],
        "limitations": solved["limitations"]}
