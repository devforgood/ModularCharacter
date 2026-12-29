"""Create and validate a non-destructive Blender mesh candidate.

The adapter applies already-reviewed local-space coordinates from the pure core
stage. It duplicates the object and mesh datablock, never edits the source, and
fails closed on topology changes, degenerate faces or face-normal inversion.
Import this module only inside Blender.
"""
from __future__ import annotations


def create_bounded_displacement_candidate(
    source_object,
    displacement_result: dict,
    *,
    expected_asset_sha256: str,
    expected_topology_sha256: str,
    collection=None,
    protected_vertex_indices: list[int] | tuple[int, ...] = (),
    coordinate_tolerance: float = 1e-8,
    max_edge_displacement_delta: float | None = None,
) -> dict:
    """Return a detached duplicate mesh only when basic geometry checks pass.

    Coordinates in displacement_result are interpreted in the source mesh's
    local space. UVs, material slots, vertex groups, shape keys and modifiers
    are not rewritten; shape-key meshes are rejected because editing the base
    coordinates alone would leave key blocks inconsistent.
    """
    import math

    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    from modularcharacter.core.body_fit import places_of

    def fail(reason: str, metrics: dict | None = None) -> dict:
        return {"status": "failed", "object": None,
                "report": {"reason": reason, "geometry": metrics or {}}}

    if source_object is None or getattr(source_object, "type", None) != "MESH":
        return fail("source_object_must_be_mesh")
    if source_object.data.shape_keys is not None:
        return fail("shape_key_mesh_requires_dedicated_key_block_deformation")
    if not isinstance(displacement_result, dict):
        return fail("displacement_result_must_be_mapping")
    if displacement_result.get("status") not in {"candidate", "needs_review", "no_change"}:
        return fail("displacement_result_status_is_not_eligible")
    binding = displacement_result.get("mesh_binding")
    if not isinstance(binding, dict):
        return fail("mesh_binding_missing")
    if binding.get("asset_sha256") != expected_asset_sha256:
        return fail("mesh_asset_hash_mismatch")
    if binding.get("topology_sha256") != expected_topology_sha256:
        return fail("mesh_topology_hash_mismatch")
    if binding.get("vertex_count") != len(source_object.data.vertices):
        return fail("mesh_binding_vertex_count_mismatch")
    coordinates = displacement_result.get("derived_vertices")
    if not isinstance(coordinates, list) or len(coordinates) != len(source_object.data.vertices):
        return fail("derived_vertex_count_mismatch")
    try:
        parsed = []
        for index, raw in enumerate(coordinates):
            if not isinstance(raw, (list, tuple)) or len(raw) != 3:
                return fail(f"invalid_derived_coordinate_{index}")
            if any(isinstance(value, bool) for value in raw):
                return fail(f"invalid_derived_coordinate_{index}")
            point = tuple(float(value) for value in raw)
            if not all(math.isfinite(value) for value in point):
                return fail(f"non_finite_derived_coordinate_{index}")
            parsed.append(point)
    except (TypeError, ValueError, OverflowError):
        return fail("invalid_derived_coordinates")

    if (not isinstance(protected_vertex_indices, (list, tuple))
            or any(isinstance(index, bool) or not isinstance(index, int)
                   for index in protected_vertex_indices)):
        return fail("invalid_protected_vertex_indices")
    if len(set(protected_vertex_indices)) != len(protected_vertex_indices):
        return fail("duplicate_protected_vertex_indices")
    if any(index < 0 or index >= len(source_object.data.vertices)
           for index in protected_vertex_indices):
        return fail("protected_vertex_index_out_of_range")
    if isinstance(coordinate_tolerance, bool):
        return fail("invalid_coordinate_tolerance")
    try:
        tolerance = float(coordinate_tolerance)
    except (TypeError, ValueError, OverflowError):
        return fail("invalid_coordinate_tolerance")
    if not math.isfinite(tolerance) or tolerance < 0:
        return fail("invalid_coordinate_tolerance")
    protected_drift = []
    for index in protected_vertex_indices:
        original = source_object.data.vertices[index].co
        if (Vector(parsed[index]) - original).length > tolerance:
            protected_drift.append(index)
    if protected_drift:
        return fail("protected_boundary_drift", {
            "protected_vertex_indices": list(protected_vertex_indices),
            "drifted_protected_vertex_indices": protected_drift,
            "coordinate_tolerance": tolerance,
        })

    if max_edge_displacement_delta is not None:
        if isinstance(max_edge_displacement_delta, bool):
            return fail("invalid_max_edge_displacement_delta")
        try:
            edge_limit = float(max_edge_displacement_delta)
        except (TypeError, ValueError, OverflowError):
            return fail("invalid_max_edge_displacement_delta")
        if not math.isfinite(edge_limit) or edge_limit < 0:
            return fail("invalid_max_edge_displacement_delta")
    else:
        edge_limit = None

    source_mesh = source_object.data
    source_mesh.update()
    original_normals = [polygon.normal.copy() for polygon in source_mesh.polygons]
    original_areas = [float(polygon.area) for polygon in source_mesh.polygons]
    original_polygons = [tuple(polygon.vertices) for polygon in source_mesh.polygons]
    original_edges = [tuple(edge.vertices) for edge in source_mesh.edges]
    original_vertex_count = len(source_mesh.vertices)

    derived_mesh = source_mesh.copy()
    derived_mesh.name = source_mesh.name + "_bounded_candidate"
    for vertex, point in zip(derived_mesh.vertices, parsed, strict=True):
        vertex.co = point
    derived_mesh.update()

    if (len(derived_mesh.vertices) != original_vertex_count
            or [tuple(poly.vertices) for poly in derived_mesh.polygons] != original_polygons
            or [tuple(edge.vertices) for edge in derived_mesh.edges] != original_edges):
        bpy.data.meshes.remove(derived_mesh)
        return fail("topology_changed_during_coordinate_application")

    # Build a triangle BVH over the candidate. Ignore triangle pairs that share a vertex
    # or meet in one place of the source, as at a seam where a format split the vertices:
    # those are neighbours, not self-intersections.
    derived_mesh.calc_loop_triangles()
    triangles = list(derived_mesh.loop_triangles)
    triangle_vertices = [tuple(triangle.vertices) for triangle in triangles]
    place = places_of([tuple(vertex.co) for vertex in source_mesh.vertices])
    triangle_places = [{place[index] for index in triangle} for triangle in triangle_vertices]

    def crossing_pairs(mesh) -> set[tuple[int, int]]:
        if len(triangle_vertices) < 2:
            return set()
        tree = BVHTree.FromPolygons([vertex.co.copy() for vertex in mesh.vertices],
                                    triangle_vertices, all_triangles=True)
        return {(first, second) for first, second in tree.overlap(tree)
                if first < second and triangle_places[first].isdisjoint(
                    triangle_places[second])}

    # Characters often cross themselves as their author made them. Only what the
    # displacement added counts against it, told by the same triangles in the source.
    crossing = crossing_pairs(derived_mesh)
    crossing_in_source = crossing_pairs(source_mesh)
    self_intersections = [{
        "triangle_indices": [first, second],
        "polygon_indices": [triangles[first].polygon_index, triangles[second].polygon_index],
    } for first, second in sorted(crossing - crossing_in_source)]

    flipped = []
    degenerate = []
    area_ratios = []
    for index, polygon in enumerate(derived_mesh.polygons):
        area = float(polygon.area)
        before_area = original_areas[index]
        ratio = area / before_area if before_area > 1e-15 else 0.0
        area_ratios.append(ratio)
        if area <= 1e-12:
            degenerate.append(index)
        if original_normals[index].dot(polygon.normal) <= 0.0:
            flipped.append(index)

    deltas = [Vector(parsed[i]) - source_mesh.vertices[i].co for i in range(original_vertex_count)]
    edge_gradients = [
        (deltas[a] - deltas[b]).length for a, b in original_edges
    ]
    max_gradient = max(edge_gradients, default=0.0)
    edge_use_count = {}
    for polygon in source_mesh.polygons:
        for edge_key in polygon.edge_keys:
            key = tuple(sorted(edge_key))
            edge_use_count[key] = edge_use_count.get(key, 0) + 1
    boundary_edges = sum(count == 1 for count in edge_use_count.values())
    geometry = {
        "vertex_count": len(derived_mesh.vertices),
        "edge_count": len(derived_mesh.edges),
        "face_count": len(derived_mesh.polygons),
        "boundary_edge_count": boundary_edges,
        "flipped_face_indices": flipped,
        "degenerate_face_indices": degenerate,
        "minimum_face_area_ratio": min(area_ratios, default=1.0),
        "maximum_edge_displacement_delta": max_gradient,
        "edge_displacement_limit": edge_limit,
        "protected_vertex_indices": list(protected_vertex_indices),
        "coordinate_tolerance": tolerance,
        "protected_boundary_drift_indices": protected_drift,
        "self_intersection_pairs": self_intersections,
        "self_intersection_pair_count": len(self_intersections),
        "source_self_intersection_pair_count": len(crossing_in_source),
        "kept_self_intersection_pair_count": len(crossing & crossing_in_source),
    }
    failures = []
    if self_intersections:
        failures.append("self_intersection")
    if flipped:
        failures.append("face_normal_inversion")
    if degenerate:
        failures.append("degenerate_face")
    if edge_limit is not None and max_gradient > edge_limit:
        failures.append("edge_displacement_discontinuity")

    if failures:
        bpy.data.meshes.remove(derived_mesh)
        return fail(";".join(failures), geometry)

    derived_object = source_object.copy()
    derived_object.data = derived_mesh
    derived_object.name = source_object.name + "_bounded_candidate"
    if collection is None:
        collection = bpy.context.scene.collection
    collection.objects.link(derived_object)
    derived_object.matrix_world = source_object.matrix_world.copy()
    return {
        "status": ("needs_review" if displacement_result.get("status") == "needs_review"
                   else "candidate"),
        "object": derived_object,
        "report": {
            "schema_version": "1.0",
            "method": "blender_bounded_displacement_geometry_check_v2",
            "source_object": source_object.name,
            "derived_object": derived_object.name,
            "geometry": geometry,
            "preservation": {
                "source_object_and_mesh_unchanged": True,
                "derived_from_mesh_datablock_copy": True,
                "vertex_group_definitions_copied": True,
                "material_slots_copied": True,
                "modifiers_copied_not_applied": True,
            },
            "limitations": [
                "coordinate_frame_is_source_mesh_local_space",
                "shape_keys_are_rejected",
                "triangle_bvh_self_intersection_detection_excludes_topological_neighbours",
                "self_intersections_already_in_the_source_are_counted_not_judged",
                "coplanar_or_near_tangent_intersections_may_require_manual_review",
                "no_uv_seam_or_material_quality_judgement",
                "no_rig_deformation_or_animation_validation",
                "candidate_requires_human_approval",
            ],
        },
    }
