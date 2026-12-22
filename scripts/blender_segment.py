"""Blender background-mode mesh dump and view renders for segmentation.

Run inside Blender; see docs/SEGMENTATION.md. Nothing is saved back to the asset.

`dump` writes, for every mesh object, what it carries and the geometry the face
graph is built from. `views` draws the asset from several directions, works out
which face of one object each pixel shows, and counts for every face the pixels
that masks given for those views cover. The graph, the fusion of the views, the
label refinement and the boundary measurements are in
src/modularcharacter/core/segmentation and run without Blender.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Euler, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import load_source, world_matrix  # noqa: E402

GROUP_WEIGHT = 0.5   # a vertex belongs to a label's group from this weight up
# Attributes Blender keeps for itself; everything else on a mesh is somebody's data.
BUILT_IN_ATTRIBUTES = {"position", "material_index", "sharp_edge", "sharp_face", "crease_edge",
                       "crease_vert", "bevel_weight_edge", "bevel_weight_vert", "uv_seam",
                       "custom_normal", "freestyle_edge", "freestyle_face"}


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--action", choices=["dump", "views"], default="dump")
    parser.add_argument("--job", type=Path, help=(
        'dump: {"vertex_groups": {group: label}, "default_label": label}; '
        'views: {"object", "directions", "size", "samples", "output_dir", "masks"}'))
    return parser.parse_args(raw)


def attribute_inventory(obj) -> dict:
    mesh = obj.data
    colors = {attribute.name for attribute in mesh.color_attributes}
    uvs = {layer.name for layer in mesh.uv_layers}
    groups = {group.name for group in obj.vertex_groups}
    return {
        "uv_layers": [layer.name for layer in mesh.uv_layers],
        "color_attributes": sorted(colors),
        "vertex_groups": [group.name for group in obj.vertex_groups],
        "shape_keys": ([key.name for key in mesh.shape_keys.key_blocks]
                       if mesh.shape_keys else []),
        "custom_split_normals": bool(mesh.has_custom_normals),
        "other_attributes": sorted(
            attribute.name for attribute in mesh.attributes
            if attribute.name not in BUILT_IN_ATTRIBUTES | colors | uvs | groups
            and not attribute.name.startswith(".")),
    }


def armature_of(obj) -> str | None:
    for modifier in obj.modifiers:
        if modifier.type == "ARMATURE" and modifier.object is not None:
            return modifier.object.name
    return None


def uv_areas(mesh, polygons: list[list[int]], starts: list[int]) -> list[float] | None:
    """Area of each face in the active UV layer."""
    layer = mesh.uv_layers.active
    if layer is None:
        return None
    coordinates = numpy.empty(len(mesh.loops) * 2, dtype=numpy.float64)
    layer.data.foreach_get("uv", coordinates)
    coordinates = coordinates.reshape(-1, 2)
    areas = []
    for start, polygon in zip(starts, polygons, strict=True):
        corner = coordinates[start:start + len(polygon)]
        following = numpy.roll(corner, -1, axis=0)
        areas.append(round(abs(float(numpy.sum(
            corner[:, 0] * following[:, 1] - following[:, 0] * corner[:, 1]))) / 2.0, 8))
    return areas


def group_weights(obj) -> list[dict[int, float]]:
    return [{element.group: element.weight for element in vertex.groups}
            for vertex in obj.data.vertices]


def dominant_groups(weights: list[dict[int, float]], polygons: list[list[int]]) -> list[int]:
    """Per face, the vertex group with most weight on its vertices; -1 without any."""
    found = []
    for polygon in polygons:
        totals: dict[int, float] = {}
        for vertex in polygon:
            for group, weight in weights[vertex].items():
                totals[group] = totals.get(group, 0.0) + weight
        found.append(max(sorted(totals), key=totals.get) if totals else -1)
    return found


def labels_from_groups(obj, weights: list[dict[int, float]], polygons: list[list[int]],
                       wanted: dict[str, str], default: str) -> dict | None:
    """Label a face when every vertex of it is in one label's vertex groups.

    A face in the groups of two labels says two things and stays `unknown`.
    """
    indices = {obj.vertex_groups[name].index: label
               for name, label in wanted.items() if name in obj.vertex_groups}
    if not indices:
        return None
    labels, conflicts = [], 0
    for polygon in polygons:
        claimed = None
        for vertex in polygon:
            mine = {indices[group] for group, weight in weights[vertex].items()
                    if group in indices and weight >= GROUP_WEIGHT}
            claimed = mine if claimed is None else claimed & mine
        if not claimed:
            labels.append(default)
        elif len(claimed) == 1:
            labels.append(next(iter(claimed)))
        else:
            labels.append("unknown")
            conflicts += 1
    return {"labels": labels, "conflicting_face_count": conflicts,
            "groups_found": sorted(name for name in wanted if name in obj.vertex_groups)}


def describe(obj, job: dict) -> dict:
    mesh = obj.data
    positions = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", positions)
    matrix = numpy.array(obj.matrix_world, dtype=numpy.float64)
    positions = positions.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    polygons = [list(polygon.vertices) for polygon in mesh.polygons]
    starts = [polygon.loop_start for polygon in mesh.polygons]
    weights = group_weights(obj)
    entry = {
        "name": obj.name,
        "vertex_count": len(mesh.vertices),
        "edge_count": len(mesh.edges),
        "polygon_count": len(mesh.polygons),
        "loop_count": len(mesh.loops),
        "materials": [slot.material.name if slot.material else None
                      for slot in obj.material_slots],
        "attributes": attribute_inventory(obj),
        "armature": armature_of(obj),
        "world_matrix": world_matrix(obj),
        "positions": numpy.round(positions, 6).tolist(),
        "polygons": polygons,
        "material_indices": [polygon.material_index for polygon in mesh.polygons],
        "dominant_groups": dominant_groups(weights, polygons),
        "uv_areas": uv_areas(mesh, polygons, starts),
        "group_labels": None,
    }
    if job.get("vertex_groups"):
        entry["group_labels"] = labels_from_groups(
            obj, weights, polygons, job["vertex_groups"], job.get("default_label", "unknown"))
    return entry


BACKGROUND = (0.5, 0.5, 0.5)
OTHER_OBJECT = -2   # a pixel that shows a mesh other than the one being labelled
NOTHING = -1


def world_triangles(obj) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
    """World positions, triangles as vertex indices, and each triangle's polygon."""
    mesh = obj.data
    positions = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", positions)
    matrix = numpy.array(obj.matrix_world, dtype=numpy.float64)
    positions = positions.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    mesh.calc_loop_triangles()
    corners = numpy.empty(len(mesh.loop_triangles) * 3, dtype=numpy.int32)
    mesh.loop_triangles.foreach_get("vertices", corners)
    polygons = numpy.empty(len(mesh.loop_triangles), dtype=numpy.int32)
    mesh.loop_triangles.foreach_get("polygon_index", polygons)
    return positions, corners.reshape(-1, 3), polygons


def rasterize(layers, center, right, up, toward, scale: float, size: int):
    """Which face each pixel shows, looking along -`toward` with an orthographic camera.

    `layers` is a list of (positions, triangles, ids). Returns the id of the
    nearest surface at each pixel centre and its depth; rows run bottom to top,
    as Blender stores images. Both sides of a triangle count.
    """
    ids = numpy.full((size, size), NOTHING, dtype=numpy.int32)
    depth = numpy.full((size, size), -numpy.inf, dtype=numpy.float64)
    for positions, triangles, triangle_ids in layers:
        offset = positions - center
        x = (offset @ right / scale + 0.5) * size
        y = (offset @ up / scale + 0.5) * size
        z = offset @ toward
        for (a, b, c), found in zip(triangles, triangle_ids, strict=True):
            ax, ay, bx, by, cx, cy = x[a], y[a], x[b], y[b], x[c], y[c]
            area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
            if area == 0.0:
                continue
            left = max(int(numpy.floor(min(ax, bx, cx) - 0.5)), 0)
            low = max(int(numpy.floor(min(ay, by, cy) - 0.5)), 0)
            high_x = min(int(numpy.ceil(max(ax, bx, cx) + 0.5)), size)
            high_y = min(int(numpy.ceil(max(ay, by, cy) + 0.5)), size)
            if left >= high_x or low >= high_y:
                continue
            px = numpy.arange(left, high_x) + 0.5
            py = (numpy.arange(low, high_y) + 0.5)[:, None]
            first = ((bx - px) * (cy - py) - (by - py) * (cx - px)) / area
            second = ((cx - px) * (ay - py) - (cy - py) * (ax - px)) / area
            third = 1.0 - first - second
            inside = (first >= 0.0) & (second >= 0.0) & (third >= 0.0)
            if not inside.any():
                continue
            here = first * z[a] + second * z[b] + third * z[c]
            window = depth[low:high_y, left:high_x]
            nearer = inside & (here > window)
            window[nearer] = here[nearer]
            ids[low:high_y, left:high_x][nearer] = found
    return ids, depth


def read_mask(path: Path, size: int) -> numpy.ndarray:
    """A mask picture as booleans, bottom row first. White and opaque is inside."""
    image = bpy.data.images.load(str(path))
    try:
        if tuple(image.size) != (size, size):
            raise SystemExit(f"Mask {path.name} is {image.size[0]}x{image.size[1]}; "
                             f"the views are {size}x{size}.")
        image.colorspace_settings.name = "Non-Color"
        pixels = numpy.empty(size * size * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    pixels = pixels.reshape(size, size, 4)
    return (pixels[:, :, :3].max(axis=2) * pixels[:, :, 3]) > 0.5


def counts_by_face(ids: numpy.ndarray, chosen: numpy.ndarray) -> list[list[int]]:
    """[face, pixels] for every face with a chosen pixel, in face order."""
    faces, counts = numpy.unique(ids[chosen & (ids >= 0)], return_counts=True)
    return [[int(face), int(count)] for face, count in zip(faces, counts, strict=True)]


def render_views(job: dict) -> dict:
    scene = bpy.context.scene
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons]
    target = bpy.data.objects.get(job["object"])
    if target is None or target not in meshes:
        raise SystemExit(f"No mesh object named {job['object']}.")
    for obj in bpy.data.objects:   # bones and helpers would hide the surface
        obj.hide_render = obj not in meshes
    for obj in meshes:
        if obj.name not in scene.collection.all_objects:
            scene.collection.objects.link(obj)

    layers = []
    for obj in meshes:
        positions, triangles, polygons = world_triangles(obj)
        layers.append((positions, triangles,
                       polygons if obj == target else numpy.full(len(polygons), OTHER_OBJECT)))
    points = numpy.concatenate([layer[0] for layer in layers])
    low, high = points.min(axis=0), points.max(axis=0)
    center, extent = (low + high) / 2.0, high - low
    # One scale for every direction, so a face covers pixels in proportion to how it is seen.
    # The widest the asset can look from any of the directions, with a margin.
    scale = 1.08 * max(float(extent[2]), float(numpy.hypot(extent[0], extent[1])))
    distance = scale * 2.0 + 1.0
    size, out_dir = job["size"], Path(job["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)

    camera_data = bpy.data.cameras.new("SegmentCamera")
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = scale
    camera_data.clip_start, camera_data.clip_end = 0.01, distance * 2.0
    camera = bpy.data.objects.new("SegmentCamera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = job["samples"]
    scene.cycles.use_denoising = False
    scene.cycles.seed = 0
    scene.render.film_transparent = True
    scene.render.resolution_x = scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"
    # Even light from everywhere, and a lamp beside the camera so that shape shows.
    scene.world = bpy.data.worlds.new("SegmentWorld")
    scene.world.use_nodes = False
    scene.world.color = (0.6, 0.6, 0.6)
    lamp_data = bpy.data.lights.new("SegmentLamp", "SUN")
    lamp_data.energy = 2.0
    lamp_data.angle = 0.5
    lamp = bpy.data.objects.new("SegmentLamp", lamp_data)
    scene.collection.objects.link(lamp)

    masks_by_view: dict[str, list[dict]] = {}
    for mask in job.get("masks") or []:
        masks_by_view.setdefault(mask["view"], []).append(mask)
    views = []
    for name, direction in job["directions"]:
        toward = Vector(direction).normalized()
        rotation = (-toward).to_track_quat("-Z", "Y")
        camera.location = Vector(center) + toward * distance
        camera.rotation_euler = rotation.to_euler()
        lamp.rotation_euler = (rotation @ Euler((0.5, 0.5, 0.0)).to_quaternion()).to_euler()
        right = numpy.array(rotation @ Vector((1.0, 0.0, 0.0)))
        up = numpy.array(rotation @ Vector((0.0, 1.0, 0.0)))
        ids, depth = rasterize(layers, center, right, up, numpy.array(toward), scale, size)

        raw = out_dir / f".{name}_render.png"
        scene.render.filepath = str(raw)
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(str(raw))
        pixels = numpy.empty(size * size * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        bpy.data.images.remove(image)
        raw.unlink()
        pixels = pixels.reshape(size, size, 4)
        alpha = pixels[:, :, 3:4]
        # Over a plain background, for a person or a model to look at.
        flat = numpy.concatenate([pixels[:, :, :3] * alpha + numpy.array(BACKGROUND) * (1 - alpha),
                                  numpy.ones((size, size, 1), dtype=numpy.float32)], axis=2)
        picture = bpy.data.images.new(f"{name}_color", width=size, height=size, alpha=False)
        picture.pixels.foreach_set(flat.astype(numpy.float32).ravel())
        picture.filepath_raw = str(out_dir / f"{name}_color.png")
        picture.file_format = "PNG"
        picture.save()
        bpy.data.images.remove(picture)
        # faces: the polygon each pixel shows, -1 nothing, -2 another object. depth:
        # distance along the view direction from the centre, towards the camera.
        for kind, values in (("faces", ids), ("depth", depth.astype(numpy.float32))):
            # mtime 0: the same picture gives the same file
            with open(out_dir / f"{name}_{kind}.npy.gz", "wb") as raw_file, \
                    gzip.GzipFile(fileobj=raw_file, mode="wb", mtime=0) as stream:
                numpy.save(stream, values)

        drawn, mapped = alpha[:, :, 0] > 0.5, ids != NOTHING
        seen = ids >= 0
        entry = {
            "name": name, "direction": [round(float(value), 6) for value in toward],
            "files": {"color": f"{name}_color.png", "faces": f"{name}_faces.npy.gz",
                      "depth": f"{name}_depth.npy.gz"},
            "target_pixel_count": int(seen.sum()),
            "other_object_pixel_count": int((ids == OTHER_OBJECT).sum()),
            "visible_face_count": int(len(numpy.unique(ids[seen]))),
            # Share of the picture where the render and the face map disagree
            # about there being a surface. Edge pixels always do a little.
            "silhouette_mismatch": round(float((drawn != mapped).mean()), 6),
            "visible": counts_by_face(ids, seen),
            "masks": [],
        }
        for mask in masks_by_view.get(name, []):
            inside = read_mask(Path(mask["path"]), size)
            entry["masks"].append({
                "file": mask["file"], "label": mask["label"], "confidence": mask["confidence"],
                "pixel_count": int(inside.sum()),
                "pixels_off_target": int((inside & ~seen).sum()),
                "faces": counts_by_face(ids, inside)})
        views.append(entry)
    return {
        "object": target.name, "size": size, "samples": job["samples"],
        "engine": "CYCLES", "camera": "orthographic",
        "lighting": "uniform world 0.6 and a sun of 2.0 beside the camera", "ortho_scale": round(scale, 6),
        "center": [round(float(value), 6) for value in center],
        "background": list(BACKGROUND), "face_count": len(target.data.polygons),
        "views": views,
    }


def main() -> None:
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8")) if args.job else {}
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
        note = None
    else:
        note = load_source(args.input)
    if args.action == "views":
        args.output.write_text(json.dumps({
            "blender": bpy.app.version_string, **render_views(job)}), encoding="utf-8")
        print(f"Segmentation views: {args.output}")
        return
    objects = [describe(obj, job) for obj in sorted(bpy.data.objects, key=lambda o: o.name)
               if obj.type == "MESH" and obj.data.polygons]
    args.output.write_text(json.dumps({
        "blender": bpy.app.version_string,
        "python": sys.version.split()[0],
        "import_note": note,
        "objects": objects,
    }), encoding="utf-8")
    print(f"Segmentation mesh dump: {args.output}")


if __name__ == "__main__":
    main()
