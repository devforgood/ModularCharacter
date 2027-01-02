"""Conservative native-Blender Body Prior mesh compositor.

Run inside Blender:
  blender scene.blend --background --python scripts/body_prior_blender_compose.py -- \
    --source-object Body --candidate-object Prior --manifest regions.json --output review.blend

Manifest schema 1.0: source_object, candidate_object, region_statuses,
face_region_ids, and generated_vertex_weights (candidate vertex index string ->
{bone_name: normalized weight}). Generated skin weights are mandatory when the
source has an armature modifier. This script never grants approval.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

TRANSFERABLE = {"partial", "missing_geometry"}

def parse_args():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--source-object", required=True)
    p.add_argument("--candidate-object", required=True)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a, unknown = p.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return a

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def require(ok, message):
    if not ok:
        raise ValueError(message)


def mesh_geometry_sha256(mesh):
    payload = {
        "vertices": [tuple(float(component) for component in vertex.co)
                     for vertex in mesh.vertices],
        "polygons": [tuple(int(index) for index in polygon.vertices)
                     for polygon in mesh.polygons],
    }
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()

def mesh_topology_diagnostics(mesh, area_epsilon=1e-12):
    """Measure topology defects without changing or repairing the mesh."""
    edge_face_counts = {tuple(sorted(edge.vertices)): 0 for edge in mesh.edges}
    face_adjacency = [set() for _ in mesh.polygons]
    edge_owners = {}
    degenerate_faces = 0
    face_signatures = set()
    duplicate_faces = 0

    for face_index, polygon in enumerate(mesh.polygons):
        if not math.isfinite(polygon.area) or polygon.area <= area_epsilon:
            degenerate_faces += 1
        signature = tuple(sorted(int(v) for v in polygon.vertices))
        if signature in face_signatures:
            duplicate_faces += 1
        face_signatures.add(signature)
        for edge_key in polygon.edge_keys:
            key = tuple(sorted(int(v) for v in edge_key))
            edge_owners.setdefault(key, []).append(face_index)

    for key, owners in edge_owners.items():
        edge_face_counts[key] = len(owners)
        for owner in owners:
            face_adjacency[owner].update(i for i in owners if i != owner)

    unseen = set(range(len(mesh.polygons)))
    components = 0
    while unseen:
        components += 1
        pending = [unseen.pop()]
        while pending:
            current = pending.pop()
            neighbors = face_adjacency[current] & unseen
            unseen.difference_update(neighbors)
            pending.extend(neighbors)

    boundary_edges = sum(count == 1 for count in edge_face_counts.values())
    nonmanifold_edges = sum(count > 2 for count in edge_face_counts.values())
    wire_edges = sum(count == 0 for count in edge_face_counts.values())
    return {
        "boundary_edges": boundary_edges,
        "nonmanifold_edges": nonmanifold_edges,
        "wire_edges": wire_edges,
        "degenerate_faces": degenerate_faces,
        "duplicate_faces": duplicate_faces,
        "connected_face_components": components,
        "area_epsilon": area_epsilon,
        "repair_performed": False,
    }


def _boundary_vertices(polygons):
    edge_owners = {}
    for polygon in polygons:
        for edge_key in polygon.edge_keys:
            key = tuple(sorted(int(v) for v in edge_key))
            edge_owners[key] = edge_owners.get(key, 0) + 1
    boundary_edges = [edge for edge, count in edge_owners.items() if count == 1]
    return boundary_edges, {vertex for edge in boundary_edges for vertex in edge}


def mesh_contact_diagnostics(source_mesh, candidate_mesh, candidate_transform,
                             selected_face_indices, distance_tolerance=1e-5):
    """Measure boundary proximity and BVH intersections without modifying geometry."""
    source_boundary_edges, source_boundary_vertices = _boundary_vertices(source_mesh.polygons)
    selected_polygons = [candidate_mesh.polygons[i] for i in selected_face_indices]
    candidate_boundary_edges, candidate_boundary_vertices = _boundary_vertices(selected_polygons)

    source_points = [source_mesh.vertices[i].co.copy() for i in sorted(source_boundary_vertices)]
    candidate_points = {
        i: candidate_transform @ candidate_mesh.vertices[i].co
        for i in candidate_boundary_vertices
    }
    nearest_boundary_distance = None
    source_boundary_vertices_within_tolerance = 0
    if source_points and candidate_points:
        tree = KDTree(len(candidate_points))
        for index, point in candidate_points.items():
            tree.insert(point, index)
        tree.balance()
        distances = [tree.find(point)[2] for point in source_points]
        nearest_boundary_distance = min(distances)
        source_boundary_vertices_within_tolerance = sum(
            distance <= distance_tolerance for distance in distances
        )

    source_bvh = BVHTree.FromPolygons(
        [vertex.co.copy() for vertex in source_mesh.vertices],
        [tuple(poly.vertices) for poly in source_mesh.polygons],
        all_triangles=True,
    )
    candidate_used = sorted(candidate_boundary_vertices |
                            {v for i in selected_face_indices
                             for v in candidate_mesh.polygons[i].vertices})
    candidate_remap = {old: new for new, old in enumerate(candidate_used)}
    candidate_bvh = BVHTree.FromPolygons(
        [candidate_transform @ candidate_mesh.vertices[i].co for i in candidate_used],
        [tuple(candidate_remap[v] for v in candidate_mesh.polygons[i].vertices)
         for i in selected_face_indices],
        all_triangles=True,
    )
    intersection_pairs = candidate_bvh.overlap(source_bvh) if source_mesh.polygons else []

    return {
        "source_boundary_edges": len(source_boundary_edges),
        "candidate_boundary_edges": len(candidate_boundary_edges),
        "nearest_boundary_distance": (
            float(nearest_boundary_distance) if nearest_boundary_distance is not None else None
        ),
        "distance_tolerance": distance_tolerance,
        "source_boundary_vertices_within_tolerance": source_boundary_vertices_within_tolerance,
        "bvh_intersection_pairs": len(intersection_pairs),
        "intersection_check": "Blender BVHTree overlap; review required for coplanar/touching cases",
        "repair_performed": False,
    }


def main():
    args = parse_args()
    manifest_path, output = args.manifest.resolve(), args.output.resolve()
    require(manifest_path.is_file(), "manifest does not exist")
    require(not output.exists(), "output must be a new path")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(manifest.get("schema_version") == "1.0", "unsupported manifest schema")
    src, cand = bpy.data.objects.get(args.source_object), bpy.data.objects.get(args.candidate_object)
    require(src and src.type == "MESH", "source mesh object not found")
    require(cand and cand.type == "MESH", "candidate mesh object not found")
    require(src != cand, "source and candidate must differ")
    require(manifest.get("source_object") == src.name, "source object mismatch")
    require(manifest.get("candidate_object") == cand.name, "candidate object mismatch")
    require(not src.data.shape_keys and not cand.data.shape_keys,
            "source/candidate shape keys require a dedicated transfer policy")

    statuses, labels = manifest.get("region_statuses"), manifest.get("face_region_ids")
    require(isinstance(statuses, dict) and statuses, "region_statuses must be non-empty")
    require(isinstance(labels, list) and len(labels) == len(cand.data.polygons),
            "face_region_ids must label every candidate polygon")
    require(all(v in {"complete", "partial", "missing_geometry", "clothing_occluded",
                      "intentionally_internal", "insufficient_evidence"} for v in statuses.values()),
            "unsupported region status")
    require(all(isinstance(x, str) and x in statuses for x in labels), "unknown region label")
    selected = [i for i, label in enumerate(labels) if statuses[label] in TRANSFERABLE]
    require(selected, "no transferable region faces")

    # Do not silently discard arbitrary custom data. This slice supports UV maps,
    # material assignments, vertex groups and source object modifiers.
    supported = {"position", "material_index", "sharp_face", "sharp_edge"}
    source_uv_names = {layer.name for layer in src.data.uv_layers}
    candidate_uv_names = {layer.name for layer in cand.data.uv_layers}
    source_color_names = {attr.name for attr in src.data.color_attributes}
    candidate_color_names = {attr.name for attr in cand.data.color_attributes}
    for attr in src.data.attributes:
        require(attr.name in supported or attr.name in source_uv_names
                or attr.name in source_color_names or attr.name.startswith("."),
                f"unsupported source mesh attribute: {attr.name}")
    for attr in cand.data.attributes:
        require(attr.name in supported or attr.name in candidate_uv_names
                or attr.name in candidate_color_names or attr.name.startswith("."),
                f"unsupported candidate mesh attribute: {attr.name}")

    sm, cm = src.data, cand.data
    source_v, source_p, source_l = len(sm.vertices), len(sm.polygons), len(sm.loops)
    used = sorted({v for fi in selected for v in cm.polygons[fi].vertices})
    remap = {old: source_v + i for i, old in enumerate(used)}
    transform = src.matrix_world.inverted() @ cand.matrix_world
    verts = [tuple(v.co) for v in sm.vertices]
    verts += [tuple(transform @ cm.vertices[i].co) for i in used]
    faces = [tuple(p.vertices) for p in sm.polygons]
    faces += [tuple(remap[v] for v in cm.polygons[i].vertices) for i in selected]
    mesh = bpy.data.meshes.new(sm.name + "_body_prior_review")
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    # Retain source material-slot order and append candidate-only materials.
    materials = list(sm.materials)
    slot_map = {}
    for i, mat in enumerate(cm.materials):
        if mat not in materials:
            materials.append(mat)
        slot_map[i] = materials.index(mat)
    for mat in materials:
        mesh.materials.append(mat)
    for i, poly in enumerate(sm.polygons):
        mesh.polygons[i].material_index = poly.material_index
        mesh.polygons[i].use_smooth = poly.use_smooth
    for out_i, fi in enumerate(selected, start=source_p):
        mesh.polygons[out_i].material_index = slot_map.get(cm.polygons[fi].material_index, 0)
        mesh.polygons[out_i].use_smooth = cm.polygons[fi].use_smooth

    # UV coordinates are copied per loop; layer sets must match exactly.
    require({x.name for x in sm.uv_layers} == {x.name for x in cm.uv_layers},
            "source/candidate UV layer sets differ")
    for layer in sm.uv_layers:
        target = mesh.uv_layers.new(name=layer.name)
        other = cm.uv_layers[layer.name]
        for i in range(source_l):
            target.data[i].uv = layer.data[i].uv
        out_i = source_l
        for fi in selected:
            for li in cm.polygons[fi].loop_indices:
                target.data[out_i].uv = other.data[li].uv
                out_i += 1

    # Preserve POINT and CORNER color attributes. Other domains/types fail closed.
    require({a.name for a in sm.color_attributes} == {a.name for a in cm.color_attributes},
            "source/candidate color attribute sets differ")
    for attr in sm.color_attributes:
        require(attr.data_type in {"FLOAT_COLOR", "BYTE_COLOR"} and
                attr.domain in {"POINT", "CORNER"}, f"unsupported color attribute {attr.name}")
        other = cm.color_attributes[attr.name]
        require((attr.data_type, attr.domain) == (other.data_type, other.domain),
                f"color attribute mismatch: {attr.name}")
        target = mesh.color_attributes.new(name=attr.name, type=attr.data_type, domain=attr.domain)
        if attr.domain == "POINT":
            for i, item in enumerate(attr.data):
                target.data[i].color = item.color
            for i, old in enumerate(used, start=source_v):
                target.data[i].color = other.data[old].color
        else:
            for i, item in enumerate(attr.data):
                target.data[i].color = item.color
            out_i = source_l
            for fi in selected:
                for li in cm.polygons[fi].loop_indices:
                    target.data[out_i].color = other.data[li].color
                    out_i += 1

    # Duplicate source object to retain armature and other modifiers, then rebuild
    # vertex groups with original weights plus explicit generated-vertex weights.
    result = src.copy()
    result.data = mesh
    result.name = src.name + "_BodyPriorReview"
    for group in list(result.vertex_groups):
        result.vertex_groups.remove(group)
    group_names = [g.name for g in src.vertex_groups]
    groups = {name: result.vertex_groups.new(name=name) for name in group_names}
    for vertex in sm.vertices:
        for membership in vertex.groups:
            name = src.vertex_groups[membership.group].name
            groups[name].add([vertex.index], membership.weight, "REPLACE")

    armatures = [m for m in src.modifiers if m.type == "ARMATURE" and m.object]
    weights = manifest.get("generated_vertex_weights", {})
    if armatures:
        bones = {b.name for b in armatures[0].object.data.bones}
        require(isinstance(weights, dict), "generated_vertex_weights must be an object")
        for old in used:
            values = weights.get(str(old))
            require(isinstance(values, dict) and values, f"missing weights for candidate vertex {old}")
            normalized, total = {}, 0.0
            for name, raw in values.items():
                require(name in bones and name in groups, f"unknown bone/group: {name}")
                value = float(raw)
                require(math.isfinite(value) and 0 <= value <= 1, "invalid skin weight")
                if value:
                    normalized[name] = value
                    total += value
            require(normalized and abs(total - 1.0) <= 1e-4, "generated weights must sum to 1")
            out_index = remap[old]
            for name, value in normalized.items():
                groups[name].add([out_index], value, "REPLACE")
    else:
        require(not weights, "weights supplied but source has no armature modifier")

    collection = src.users_collection[0] if src.users_collection else bpy.context.scene.collection
    collection.objects.link(result)
    topology = mesh_topology_diagnostics(mesh)
    contact = mesh_contact_diagnostics(sm, cm, transform, selected)
    report = {
        "contact_diagnostics": contact,
        "topology_diagnostics": topology,
        "schema_version": "1.0", "status": "needs_review", "approval_ready": False,
        "method": "blender_native_attribute_rig_composition_v1",
        "source_object": src.name, "candidate_object": cand.name,
        "manifest_sha256": sha256(manifest_path),
        "source_geometry_sha256": mesh_geometry_sha256(sm),
        "candidate_geometry_sha256": mesh_geometry_sha256(cm),
        "source_vertices_preserved": source_v, "source_polygons_preserved": source_p,
        "appended_vertices": len(used), "appended_polygons": len(selected),
        "uv_layers": [x.name for x in sm.uv_layers],
        "color_attributes": [x.name for x in sm.color_attributes],
        "material_slots": [m.name if m else None for m in materials],
        "armature_modifiers": len(armatures),
        "review_reasons": [
            "no boundary welding, seam stitching, fairing or intersection repair",
            "shape keys and unsupported generic attributes fail closed",
            "custom split normals and PBR node-graph equivalence are not certified",
            "candidate anatomy and generated skin weights require visual review",
            "human approval remains mandatory",
        ],
    }
    result["body_prior_report"] = json.dumps(report, ensure_ascii=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    print(json.dumps(report, ensure_ascii=False))

if __name__ == "__main__":
    main()
