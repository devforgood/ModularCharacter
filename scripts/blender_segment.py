"""Blender background-mode mesh dump and view renders for segmentation.

Run inside Blender; see docs/SEGMENTATION.md. Nothing is saved back to the asset.

`dump` writes, for every mesh object, what it carries and the geometry the face
graph is built from. `views` draws the asset from several directions, works out
which face of one object each pixel shows, and counts for every face the pixels
that masks given for those views cover. `cut` applies a planned cut along the
label boundaries to a copy of the asset and checks what the copy kept.
`separate` writes one part file per label and checks, on reading each again,
what it kept. The graph, the fusion of the views, the label refinement, the
boundary measurements and the plans of the cut and of the separation are in
src/modularcharacter/core/segmentation and run without Blender.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import bmesh
import bpy
import numpy
from mathutils import Euler, Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.face_material import make_opaque, show_albedo  # noqa: E402
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    armature_bones, load_part_file, load_source, reset_to_empty_scene, shape_key_details,
    world_matrix,
)
from modularcharacter.core.segmentation.separation import (  # noqa: E402
    EXTRACTION_METHOD, plan_separation,
)
from modularcharacter.core.segmentation.viewpoints import (  # noqa: E402
    choose_views, fibonacci_directions,
)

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
    parser.add_argument("--action", choices=["dump", "views", "cut", "separate"],
                        default="dump")
    parser.add_argument("--job", type=Path, help=(
        'dump: {"vertex_groups": {group: label}, "default_label": label}; '
        'views: {"object", "directions", "size", "samples", "output_dir", "masks", '
        '"count_only", "frame": {"center", "size"}, "positions", "opaque", "albedo"}; '
        'cut: {"object", "plan", "output", "normal_tolerance_degrees"}; '
        'separate: {"object", "labels", "output_dir", "part_ids", "weld_tolerance", '
        '"tiny_island_polygons", "normal_tolerance_degrees"}'))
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
    """World positions, triangles as vertex indices, and each triangle's polygon.

    Positions are where the render draws the vertices: with shape keys at their
    values and modifiers applied, when that keeps the vertices; the mesh as stored
    otherwise (a modifier that adds geometry), and the silhouette check then shows it.
    """
    mesh = obj.data
    positions = numpy.empty(len(mesh.vertices) * 3, dtype=numpy.float64)
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    (evaluated if len(evaluated.vertices) == len(mesh.vertices) else mesh).vertices.foreach_get(
        "co", positions)
    matrix = numpy.array(obj.matrix_world, dtype=numpy.float64)
    positions = positions.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3]
    mesh.calc_loop_triangles()
    corners = numpy.empty(len(mesh.loop_triangles) * 3, dtype=numpy.int32)
    mesh.loop_triangles.foreach_get("vertices", corners)
    polygons = numpy.empty(len(mesh.loop_triangles), dtype=numpy.int32)
    mesh.loop_triangles.foreach_get("polygon_index", polygons)
    return positions, corners.reshape(-1, 3), polygons


AT_ONCE = 500_000    # pixels of triangles worked on together: memory, not the result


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
        # Most triangles of a dense mesh lie outside the picture or between pixel centres.
        across, upright = x[triangles], y[triangles]
        first_x = numpy.maximum(numpy.ceil(across.min(axis=1) - 0.5), 0)
        first_y = numpy.maximum(numpy.ceil(upright.min(axis=1) - 0.5), 0)
        drawn = ((first_x <= numpy.minimum(numpy.floor(across.max(axis=1) - 0.5), size - 1))
                 & (first_y <= numpy.minimum(numpy.floor(upright.max(axis=1) - 0.5), size - 1)))
        corners = triangles[drawn]
        named = numpy.asarray(triangle_ids)[drawn]
        ax, bx, cx = x[corners].T
        ay, by, cy = y[corners].T
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        left = numpy.maximum(numpy.floor(x[corners].min(axis=1) - 0.5), 0).astype(numpy.int64)
        low = numpy.maximum(numpy.floor(y[corners].min(axis=1) - 0.5), 0).astype(numpy.int64)
        wide = numpy.minimum(numpy.ceil(x[corners].max(axis=1) + 0.5), size).astype(
            numpy.int64) - left
        tall = numpy.minimum(numpy.ceil(y[corners].max(axis=1) + 0.5), size).astype(
            numpy.int64) - low
        held = numpy.where(area == 0.0, 0, wide * tall)      # pixels around each triangle
        upto = numpy.cumsum(held)
        start = 0
        while start < len(corners):
            before = upto[start - 1] if start else 0
            stop = max(int(numpy.searchsorted(upto, before + AT_ONCE, "right")), start + 1)
            which = numpy.repeat(numpy.arange(start, stop), held[start:stop])
            step = numpy.arange(len(which)) + before - (upto - held)[which]
            column = left[which] + step % wide[which]
            row = low[which] + step // wide[which]
            px, py = column + 0.5, row + 0.5
            first = ((bx[which] - px) * (cy[which] - py)
                     - (by[which] - py) * (cx[which] - px)) / area[which]
            second = ((cx[which] - px) * (ay[which] - py)
                      - (cy[which] - py) * (ax[which] - px)) / area[which]
            third = 1.0 - first - second
            inside = (first >= 0.0) & (second >= 0.0) & (third >= 0.0)
            which, first, second, third = (
                values[inside] for values in (which, first, second, third))
            pixel = (row * size + column)[inside]
            a, b, c = corners[which].T
            here = first * z[a] + second * z[b] + third * z[c]
            nearer = here > depth.reshape(-1)[pixel]
            which, pixel, here = which[nearer], pixel[nearer], here[nearer]
            numpy.maximum.at(depth.reshape(-1), pixel, here)
            top = here == depth.reshape(-1)[pixel]
            # Of two as near the first stays, as if they were drawn one after the other:
            # written last to first, the first is what is left.
            ids.reshape(-1)[pixel[top][::-1]] = named[which[top][::-1]]
            start = stop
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


def count_masks(job: dict) -> dict:
    """Count, for views drawn by an earlier run, the pixels of masks made since.

    The face maps are read from the files that run wrote; nothing is drawn again.
    """
    target = bpy.data.objects.get(job["object"])
    if target is None or target.type != "MESH":
        raise SystemExit(f"No mesh object named {job['object']}.")
    size, out_dir = job["size"], Path(job["output_dir"])
    masks_by_view: dict[str, list[dict]] = {}
    for mask in job.get("masks") or []:
        masks_by_view.setdefault(mask["view"], []).append(mask)
    views = []
    for name, _ in job["directions"]:
        with gzip.open(out_dir / f"{name}_faces.npy.gz", "rb") as stream:
            ids = numpy.load(stream)
        if ids.shape != (size, size) or ids.max() >= len(target.data.polygons):
            raise SystemExit(f"The face map of {name} is not of this mesh at this size.")
        seen, found = ids >= 0, []
        for mask in masks_by_view.get(name, []):
            inside = read_mask(Path(mask["path"]), size)
            found.append({
                "file": mask["file"], "label": mask["label"], "confidence": mask["confidence"],
                "pixel_count": int(inside.sum()),
                "pixels_off_target": int((inside & ~seen).sum()),
                "faces": counts_by_face(ids, inside)})
        views.append({"name": name, "masks": found})
    return {"object": target.name, "face_count": len(target.data.polygons), "views": views}


HIGHLIGHT = (1.0, 0.0, 1.0)     # a colour characters seldom wear


def read_picture(path: Path, size: int) -> numpy.ndarray:
    """A view render as it was written: rows bottom to top, three channels."""
    image = bpy.data.images.load(str(path))
    try:
        if tuple(image.size) != (size, size):
            raise SystemExit(f"{path.name} is not {size}x{size}.")
        pixels = numpy.empty(size * size * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
    finally:
        bpy.data.images.remove(image)
    return pixels.reshape(size, size, 4)[:, :, :3]


def shell_pictures(job: dict) -> dict:
    """One picture per shell: the view that shows most of it, dimmed, with the shell
    in a loud colour, cut to the shell and some of what is around it.

    Made from the renders and face maps an earlier run wrote; nothing is drawn again.
    """
    size, view_dir, out_dir = job["size"], Path(job["view_dir"]), Path(job["output_dir"])
    shell_of = numpy.array(job["components"], dtype=numpy.int64)
    count = int(shell_of.max()) + 1
    out_dir.mkdir(parents=True, exist_ok=True)
    maps, pixels_in = {}, {}
    for name in job["views"]:
        with gzip.open(view_dir / f"{name}_faces.npy.gz", "rb") as stream:
            ids = numpy.load(stream)
        if ids.shape != (size, size) or ids.max() >= len(shell_of):
            raise SystemExit(f"The face map of {name} is not of this mesh at this size.")
        shells = numpy.where(ids >= 0, shell_of[numpy.clip(ids, 0, None)], -1)
        maps[name] = shells
        pixels_in[name] = numpy.bincount(shells[shells >= 0], minlength=count)
    pictures, found = {}, []
    for shell in range(count):
        best = max(job["views"], key=lambda name: int(pixels_in[name][shell]))
        shown = int(pixels_in[best][shell])
        entry = {"shell": shell, "view": None, "pixel_count": 0, "picture": None,
                 "pixel_counts": {name: int(pixels_in[name][shell]) for name in job["views"]}}
        found.append(entry)
        if not shown:
            continue      # hidden from every view: there is nothing to show
        if best not in pictures:
            pictures[best] = read_picture(view_dir / f"{best}_color.png", size)
        here = maps[best] == shell
        drawn = pictures[best] * 0.35 + 0.25
        drawn[here] = pictures[best][here] * 0.35 + numpy.array(HIGHLIGHT) * 0.65
        rows, columns = numpy.nonzero(here)
        # A square around the shell, never less than a third of the frame: a button
        # alone on a picture says nothing of where it sits.
        side = min(size, max(size // 3, int(1.5 * max(numpy.ptp(rows), numpy.ptp(columns))) + 48))
        low = int(min(max((rows.min() + rows.max()) // 2 - side // 2, 0), size - side))
        left = int(min(max((columns.min() + columns.max()) // 2 - side // 2, 0), size - side))
        cut = drawn[low:low + side, left:left + side]
        picture = bpy.data.images.new(f"shell_{shell}", width=side, height=side, alpha=False)
        picture.pixels.foreach_set(numpy.concatenate(
            [cut, numpy.ones((side, side, 1), dtype=numpy.float32)], axis=2
        ).astype(numpy.float32).ravel())
        picture.filepath_raw = str(out_dir / f"shell_{shell:03d}.png")
        picture.file_format = "PNG"
        picture.save()
        bpy.data.images.remove(picture)
        entry.update({"view": best, "pixel_count": shown, "picture": f"shell_{shell:03d}.png"})
    return {"shells": found}


def save_flat(raw: Path, path: Path, size: int) -> numpy.ndarray:
    """A render put over a plain background, for a person or a model to look at. The
    render is removed; its alpha is returned."""
    image = bpy.data.images.load(str(raw))
    pixels = numpy.empty(size * size * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    raw.unlink()
    pixels = pixels.reshape(size, size, 4)
    alpha = pixels[:, :, 3:4]
    flat = numpy.concatenate([pixels[:, :, :3] * alpha + numpy.array(BACKGROUND) * (1 - alpha),
                              numpy.ones((size, size, 1), dtype=numpy.float32)], axis=2)
    picture = bpy.data.images.new(path.stem, width=size, height=size, alpha=False)
    picture.pixels.foreach_set(flat.astype(numpy.float32).ravel())
    picture.filepath_raw = str(path)
    picture.file_format = "PNG"
    picture.save()
    bpy.data.images.remove(picture)
    return alpha


SELECT_SIZE = 256    # side of the face maps the extra directions are chosen from
# A face counts as shown by a direction when it fills at least this share of the
# pixels it would fill seen straight on and unhidden: within 60 degrees of straight
# on, less for what lies in front of it. Uncalibrated.
MIN_FACING = 0.5


def view_axes(direction):
    """The camera's rotation and its right, up and viewing axes for a direction."""
    toward = Vector(direction).normalized()
    rotation = (-toward).to_track_quat("-Z", "Y")
    return (rotation, toward, numpy.array(rotation @ Vector((1.0, 0.0, 0.0))),
            numpy.array(rotation @ Vector((0.0, 1.0, 0.0))))


def extra_directions(job: dict, target, layers, center, points) -> tuple[list, dict, float]:
    """More directions to draw from, chosen for the surface the given ones do not show.

    Returns the directions to add, what was chosen and why it stopped, and the
    width a picture needs so that the asset fits it from every direction used.
    The choosing looks at small face maps. A face counts as shown when it fills
    at least MIN_FACING of the pixels it would fill seen straight on: a face seen
    edge-on or mostly hidden is not shown, though a pixel or two may lie on it.
    What the views then show is counted from the views themselves.
    """
    wanted = job["extra_views"]
    positions, triangles, polygons = next(
        layer for layer in layers if not (numpy.asarray(layer[2]) == OTHER_OBJECT).all())
    corners = positions[triangles]
    areas = numpy.zeros(len(target.data.polygons), dtype=numpy.float64)
    numpy.add.at(areas, polygons, numpy.linalg.norm(numpy.cross(
        corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2.0)
    offset = points - center
    reach = float(numpy.linalg.norm(offset, axis=1).max()) * 2.0 * 1.08   # fits any direction
    straight_on = areas / (reach / SELECT_SIZE) ** 2      # pixels a face fills at best

    def faces_seen(direction) -> set[int]:
        _, toward, right, up = view_axes(direction)
        ids, _ = rasterize(layers, center, right, up, numpy.array(toward), reach, SELECT_SIZE)
        faces, counts = numpy.unique(ids[ids >= 0], return_counts=True)
        return set(faces[counts >= MIN_FACING * straight_on[faces]].tolist())

    seen: set[int] = set()
    for _, direction in job["directions"]:
        seen |= faces_seen(direction)
    candidates = {f"candidate_{index:02d}": direction
                  for index, direction in enumerate(fibonacci_directions(wanted["candidates"]))}
    chosen = choose_views(seen, {name: faces_seen(direction)
                                 for name, direction in candidates.items()},
                          areas.tolist(), wanted["count"], wanted["min_gain"])
    added = [(f"extra_{number:02d}", candidates[entry["name"]])
             for number, entry in enumerate(chosen["added"], 1)]
    # One scale for every view: the widest the asset looks from any direction used.
    width = 0.0
    for _, direction in [*job["directions"], *added]:
        _, _, right, up = view_axes(direction)
        width = max(width, float(numpy.abs(offset @ right).max()) * 2.0,
                    float(numpy.abs(offset @ up).max()) * 2.0)
    record = {
        "asked_for": wanted["count"], "candidates": wanted["candidates"],
        "min_gain": wanted["min_gain"], "selection_size": SELECT_SIZE,
        "min_facing": MIN_FACING,
        "stopped": chosen["stopped"],
        "added": [{"name": name, "direction": [round(float(value), 6) for value in direction],
                   "gain_when_chosen": entry["gain"]}
                  for (name, direction), entry in zip(added, chosen["added"], strict=True)],
    }
    return added, record, 1.08 * width


def render_views(job: dict) -> dict:
    if job.get("shell_pictures"):
        return shell_pictures(job)
    if job.get("count_only"):
        return count_masks(job)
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

    solid = (make_opaque(meshes, everything=job["opaque"] == "everything")
             if job.get("opaque") else None)
    layers = []
    for obj in meshes:
        positions, triangles, polygons = world_triangles(obj)
        layers.append((positions, triangles,
                       polygons if obj == target else numpy.full(len(polygons), OTHER_OBJECT)))
    as_drawn = layers[meshes.index(target)][0]
    points = numpy.concatenate([layer[0] for layer in layers])
    low, high = points.min(axis=0), points.max(axis=0)
    center, extent = (low + high) / 2.0, high - low
    # One scale for every direction, so a face covers pixels in proportion to how it is seen.
    # The widest the asset can look from any of the directions, with a margin.
    scale = 1.08 * max(float(extent[2]), float(numpy.hypot(extent[0], extent[1])))
    directions, extra = [tuple(entry) for entry in job["directions"]], None
    if job.get("extra_views"):
        added, extra, needed = extra_directions(job, target, layers, center, points)
        directions += added
        # A direction from above or below a corner can need a wider picture than the
        # fixed ones do. Every view then gets that width: all at one scale.
        extra["ortho_scale_without"] = round(scale, 6)
        scale = max(scale, needed)
    if job.get("frame"):   # a part of the asset, such as the head, fills the view instead
        center = numpy.array(job["frame"]["center"], dtype=numpy.float64)
        scale = float(job["frame"]["size"])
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
    for name, direction in directions:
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
        alpha = save_flat(raw, out_dir / f"{name}_color.png", size)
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
    if job.get("albedo"):   # the colours of the surface alone, once every view is drawn
        show_albedo(meshes)
        scene.world.color = (0.0, 0.0, 0.0)
        lamp_data.energy = 0.0
        for name, direction in directions:
            toward = Vector(direction).normalized()
            camera.location = Vector(center) + toward * distance
            camera.rotation_euler = (-toward).to_track_quat("-Z", "Y").to_euler()
            raw = out_dir / f".{name}_render.png"
            scene.render.filepath = str(raw)
            bpy.ops.render.render(write_still=True)
            save_flat(raw, out_dir / f"{name}_albedo.png", size)
    return {
        "object": target.name, "size": size, "samples": job["samples"],
        "engine": "CYCLES", "camera": "orthographic",
        "lighting": "uniform world 0.6 and a sun of 2.0 beside the camera", "ortho_scale": round(scale, 6),
        "center": [round(float(value), 6) for value in center],
        "background": list(BACKGROUND), "face_count": len(target.data.polygons),
        "views": views,
        **({"extra_views": extra} if extra is not None else {}),
        # Where the vertices are in the pictures: posed, which the stored mesh is not.
        **({"drawn_opaque": solid} if solid is not None else {}),
        **({"positions": numpy.round(as_drawn, 6).tolist(),
            "polygons": [list(polygon.vertices) for polygon in target.data.polygons]}
           if job.get("positions") else {}),
    }


LABEL_ATTRIBUTE = "mc_segment_label"       # per face: index into LABEL_ORDER
SOURCE_ATTRIBUTE = "mc_source_face"        # per face: the polygon of the source it was
PLAN_ATTRIBUTE = "mc_plan_vertex"          # per vertex: its number in the cut plan
LABEL_ORDER = ("body", "clothing", "accessory", "unknown")
TOLERANCE = 1e-5
NORMAL_TOLERANCE_DEGREES = 2.0


def mesh_state(obj) -> dict:
    """What a cut must keep: per vertex, per face corner and per face."""
    mesh = obj.data
    count = len(mesh.vertices)
    positions = numpy.empty(count * 3, dtype=numpy.float64)
    mesh.vertices.foreach_get("co", positions)
    weights = numpy.zeros((count, max(1, len(obj.vertex_groups))), dtype=numpy.float64)
    for vertex in mesh.vertices:
        for element in vertex.groups:
            weights[vertex.index, element.group] = element.weight
    keys = {}
    if mesh.shape_keys:
        for key in mesh.shape_keys.key_blocks:
            values = numpy.empty(count * 3, dtype=numpy.float64)
            key.data.foreach_get("co", values)
            keys[key.name] = values.reshape(-1, 3)
    loops = numpy.empty(len(mesh.loops), dtype=numpy.int64)
    mesh.loops.foreach_get("vertex_index", loops)
    corners = {}
    for layer in mesh.uv_layers:
        values = numpy.empty(len(mesh.loops) * 2, dtype=numpy.float64)
        layer.data.foreach_get("uv", values)
        corners["uv:" + layer.name] = values.reshape(-1, 2)
    if mesh.has_custom_normals:
        values = numpy.empty(len(mesh.loops) * 3, dtype=numpy.float64)
        mesh.corner_normals.foreach_get("vector", values)
        corners["normal"] = values.reshape(-1, 3)
    return {
        "positions": positions.reshape(-1, 3), "weights": weights, "shape_keys": keys,
        "loop_vertices": loops, "corners": corners,
        "polygons": [(polygon.loop_start, polygon.loop_total) for polygon in mesh.polygons],
        "material_indices": [polygon.material_index for polygon in mesh.polygons],
        "names": {"vertex_groups": [group.name for group in obj.vertex_groups],
                  "uv_layers": [layer.name for layer in mesh.uv_layers],
                  "shape_keys": list(keys),
                  "materials": [slot.material.name if slot.material else None
                                for slot in obj.material_slots],
                  "armature": armature_of(obj),
                  "custom_split_normals": bool(mesh.has_custom_normals)},
    }


def integer_attribute(mesh, name: str, domain: str) -> numpy.ndarray:
    attribute = mesh.attributes[name]
    values = numpy.empty(len(attribute.data), dtype=numpy.int32)
    attribute.data.foreach_get("value", values)
    assert attribute.domain == domain
    return values


def apply_cut(obj, plan: dict) -> None:
    """Split the edges and faces the plan names and label every face."""
    mesh = obj.data
    bm = bmesh.new()
    bm.from_mesh(mesh)
    number = bm.verts.layers.int.new(PLAN_ATTRIBUTE)
    source = bm.faces.layers.int.new(SOURCE_ATTRIBUTE)
    label = bm.faces.layers.int.new(LABEL_ATTRIBUTE)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    vertices = list(bm.verts)
    for index, vertex in enumerate(vertices):
        vertex[number] = index
    for index, face in enumerate(bm.faces):
        face[source] = index
    for a, b, t in plan["edge_splits"]:
        edge = bm.edges.get((vertices[a], vertices[b]))
        if edge is None:
            raise SystemExit(f"The plan splits an edge the mesh does not have: {a}-{b}.")
        _, made = bmesh.utils.edge_split(edge, vertices[a], t)
        made[number] = len(vertices)
        vertices.append(made)
    for face_index, a, b in plan["face_splits"]:
        face = next((face for face in vertices[a].link_faces
                     if face[source] == face_index and vertices[b] in face.verts), None)
        if face is None:
            raise SystemExit(f"The plan divides face {face_index} between vertices it lacks.")
        bmesh.utils.face_split(face, vertices[a], vertices[b])
    wanted = {(origin, frozenset(polygon)): LABEL_ORDER.index(name)
              for polygon, name, origin in zip(plan["polygons"], plan["labels"],
                                               plan["source_faces"], strict=True)}
    if len(bm.faces) != len(plan["polygons"]):
        raise SystemExit(f"The cut left {len(bm.faces)} faces; the plan has "
                         f"{len(plan['polygons'])}.")
    for face in bm.faces:
        key = (face[source], frozenset(vertex[number] for vertex in face.verts))
        if key not in wanted:
            raise SystemExit(f"The cut made a face the plan does not have, from face {key[0]}.")
        face[label] = wanted[key]
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def expected_corners(before: dict, mesh, plan: dict, name: str) -> numpy.ndarray:
    """What every face corner of the cut mesh should hold of a per-corner value of
    the source: its source face's value at that vertex, or, at a vertex put on an
    edge, the blend of that face's values at the edge's two ends."""
    values = before["corners"][name]
    old_count = len(before["positions"])
    number = integer_attribute(mesh, PLAN_ATTRIBUTE, "POINT")
    source = integer_attribute(mesh, SOURCE_ATTRIBUTE, "FACE")
    corner_of = {}
    for face, (start, size) in enumerate(before["polygons"]):
        for loop in range(start, start + size):
            corner_of[(face, int(before["loop_vertices"][loop]))] = loop
    wanted = numpy.empty((len(mesh.loops), values.shape[1]), dtype=numpy.float64)
    for polygon in mesh.polygons:
        origin = int(source[polygon.index])
        for loop, vertex in zip(polygon.loop_indices, polygon.vertices, strict=True):
            vertex = int(number[vertex])
            if vertex < old_count:
                wanted[loop] = values[corner_of[(origin, vertex)]]
            else:
                a, b, t = plan["edge_splits"][vertex - old_count]
                first, second = values[corner_of[(origin, a)]], values[corner_of[(origin, b)]]
                wanted[loop] = first + t * (second - first)
    if name == "normal":
        lengths = numpy.linalg.norm(wanted, axis=1, keepdims=True)
        wanted = numpy.divide(wanted, lengths, out=numpy.zeros_like(wanted), where=lengths > 0)
    return wanted


def _check(findings: list[str]) -> dict:
    return {"result": "failed" if findings else "passed", "findings": findings[:10]}


def compare_cut(before: dict, obj, plan: dict,
                normal_tolerance: float = NORMAL_TOLERANCE_DEGREES) -> dict:
    """Every check of what the cut mesh kept of the source, and what it found."""
    after = mesh_state(obj)
    mesh = obj.data
    checks = {"names": _check([f"{name}: {before['names'][name]} became {after['names'][name]}"
                               for name in before["names"]
                               if before["names"][name] != after["names"][name]])}
    old_count = len(before["positions"])
    number = integer_attribute(mesh, PLAN_ATTRIBUTE, "POINT")
    source = integer_attribute(mesh, SOURCE_ATTRIBUTE, "FACE")
    labels = integer_attribute(mesh, LABEL_ATTRIBUTE, "FACE")
    total = old_count + len(plan["edge_splits"])
    findings = []
    if sorted(number.tolist()) != list(range(total)):
        findings.append(f"{len(number)} vertices; {total} expected, each once")
    if len(mesh.polygons) != len(plan["polygons"]):
        findings.append(f"{len(mesh.polygons)} faces; {len(plan['polygons'])} planned")
    checks["counts"] = _check(findings)
    if findings:
        return checks
    where = numpy.argsort(number)            # plan number -> vertex index now

    def expected(values: numpy.ndarray) -> numpy.ndarray:
        """Per plan vertex: the source's value, or the blend of an edge's two ends."""
        made = [values[a] + t * (values[b] - values[a]) for a, b, t in plan["edge_splits"]]
        return numpy.concatenate([values, numpy.array(made).reshape(-1, values.shape[1])])

    def worst(name: str, found: numpy.ndarray, wanted: numpy.ndarray) -> list[str]:
        gap = numpy.abs(found - wanted).max(axis=1)
        split = gap[old_count:].max() if len(gap) > old_count else 0.0
        return ([f"{name}: source vertices moved by up to {gap[:old_count].max():.6g}"]
                if gap[:old_count].max() > TOLERANCE else []) + (
            [f"{name}: new vertices are off the blend of their edge by up to {split:.6g}"]
            if split > TOLERANCE else [])

    checks["positions"] = _check(worst("position", after["positions"][where],
                                       expected(before["positions"])))
    checks["weights"] = _check(worst("weight", after["weights"][where],
                                     expected(before["weights"])))
    checks["shape_keys"] = _check([
        finding for name, values in before["shape_keys"].items() if name in after["shape_keys"]
        for finding in worst(f"shape key {name}", after["shape_keys"][name][where],
                             expected(values))])

    findings = {}
    for name in before["corners"]:
        if name not in after["corners"]:
            continue
        wanted, found = expected_corners(before, mesh, plan, name), after["corners"][name]
        if name == "normal":
            cosine = numpy.clip((found * wanted).sum(axis=1), -1.0, 1.0)
            off = numpy.degrees(numpy.arccos(cosine))
            findings[name] = off[off > normal_tolerance].tolist()
        else:
            off = numpy.abs(found - wanted).max(axis=1)
            findings[name] = off[off > TOLERANCE].tolist()
    material_findings, label_findings = [], []
    planned_labels = {(origin, frozenset(polygon)): LABEL_ORDER.index(name)
                      for polygon, name, origin in zip(plan["polygons"], plan["labels"],
                                                       plan["source_faces"], strict=True)}
    for polygon in mesh.polygons:
        origin = int(source[polygon.index])
        if polygon.material_index != before["material_indices"][origin]:
            material_findings.append(f"face {polygon.index} from source face {origin}")
        key = (origin, frozenset(int(number[v]) for v in polygon.vertices))
        if planned_labels.get(key) != int(labels[polygon.index]):
            label_findings.append(f"face {polygon.index} from source face {origin}")
    checks["uvs"] = _check([
        f"{name[3:]}: {len(found)} face corners are off by up to {max(found):.6g}"
        for name, found in findings.items() if name.startswith("uv:") and found])
    if "normal" in before["corners"]:
        found = findings.get("normal", [])
        checks["custom_normals"] = _check(
            ["the cut mesh has no custom normals"] if "normal" not in after["corners"] else
            [f"{len(found)} face corners turned by up to {max(found):.3f} degrees"]
            if found else [])
    checks["materials"] = _check(material_findings)
    checks["labels"] = _check(label_findings)
    return checks


def cut(job: dict) -> dict:
    obj = bpy.data.objects.get(job["object"])
    if obj is None or obj.type != "MESH":
        raise SystemExit(f"No mesh object named {job['object']}.")
    plan = job["plan"]
    if len(obj.data.polygons) != plan["source_face_count"]:
        raise SystemExit("The mesh is not the one the cut was planned for.")
    before = mesh_state(obj)
    apply_cut(obj, plan)
    if "normal" in before["corners"]:
        # Editing the mesh does not carry custom normals over; they are put back
        # from the source's, and compare_cut reads them again from the saved file.
        obj.data.normals_split_custom_set(
            expected_corners(before, obj.data, plan, "normal").tolist())
    output = Path(job["output"])
    try:
        bpy.ops.file.pack_all()
    except RuntimeError as error:   # a texture that is not there cannot be packed
        print(f"Not every image could be packed: {error}")
    bpy.ops.wm.save_as_mainfile(filepath=str(output))
    bpy.ops.wm.open_mainfile(filepath=str(output))
    obj = bpy.data.objects[job["object"]]
    checks = compare_cut(before, obj, plan, job.get("normal_tolerance_degrees",
                                                    NORMAL_TOLERANCE_DEGREES))
    failed = sorted(name for name, check in checks.items() if check["result"] == "failed")
    if failed:
        output.unlink(missing_ok=True)   # a cut that lost something is not kept
    return {"status": "rolled_back" if failed else "applied", "failed_checks": failed,
            "checks": checks,
            "not_checked": ["color attributes", "other attributes", "edge data"],
            "polygon_count": len(obj.data.polygons), "vertex_count": len(obj.data.vertices),
            # In the order the saved file has its faces, which is not the plan's.
            "labels": [LABEL_ORDER[index] for index in
                       integer_attribute(obj.data, LABEL_ATTRIBUTE, "FACE").tolist()],
            "source_faces": integer_attribute(obj.data, SOURCE_ATTRIBUTE, "FACE").tolist()}


BASE_FACE_ATTRIBUTE = "mc_base_face"       # per face: its polygon in the mesh it was cut from
BASE_VERTEX_ATTRIBUTE = "mc_base_vertex"   # per vertex: its vertex in that mesh
SEPARATION_NOT_CHECKED = ["other attributes", "edge data"]


def other_state(obj) -> dict:
    """What a separation must keep besides what `mesh_state` reads."""
    mesh = obj.data
    colors = {}
    for attribute in mesh.color_attributes:
        values = numpy.empty(len(attribute.data) * 4, dtype=numpy.float64)
        attribute.data.foreach_get("color", values)
        colors[attribute.name] = (attribute.domain, values.reshape(-1, 4))
    armature = next((modifier.object for modifier in obj.modifiers
                     if modifier.type == "ARMATURE" and modifier.object is not None), None)
    return {"colors": colors, "matrix_world": world_matrix(obj),
            "bones": armature_bones(armature) if armature else None}


def cut_out(obj, labels: list[int], label: int):
    """A copy of `obj` that holds the faces of one label and nothing else of the mesh.

    Material slots, vertex groups, shape keys and modifiers stay as they are.
    """
    copy = obj.copy()
    copy.data = obj.data.copy()
    for collection in obj.users_collection:
        collection.objects.link(copy)
    bm = bmesh.new()
    bm.from_mesh(copy.data)
    layers = {name: domain.layers.int.get(name) or domain.layers.int.new(name)
              for name, domain in ((BASE_VERTEX_ATTRIBUTE, bm.verts),
                                   (BASE_FACE_ATTRIBUTE, bm.faces),
                                   (SOURCE_ATTRIBUTE, bm.faces), (LABEL_ATTRIBUTE, bm.faces))}
    # A mesh that was not cut is the source itself, face for face.
    from_source = SOURCE_ATTRIBUTE in obj.data.attributes
    for index, vertex in enumerate(bm.verts):
        vertex[layers[BASE_VERTEX_ATTRIBUTE]] = index
    doomed = []
    for index, face in enumerate(bm.faces):
        face[layers[BASE_FACE_ATTRIBUTE]] = index
        face[layers[LABEL_ATTRIBUTE]] = labels[index]
        if not from_source:
            face[layers[SOURCE_ATTRIBUTE]] = index
        if labels[index] != label:
            doomed.append(face)
    bmesh.ops.delete(bm, geom=doomed, context="FACES")
    bm.to_mesh(copy.data)
    bm.free()
    copy.data.update()
    copy.name = f"{obj.name}.{LABEL_ORDER[label]}"
    return copy


def base_corners(before: dict, mesh) -> tuple[numpy.ndarray, list[str]]:
    """For every face corner of a part, the corner of the base mesh it was, and
    what does not fit: a corner the base face lacks, or a face wound otherwise."""
    face_of = integer_attribute(mesh, BASE_FACE_ATTRIBUTE, "FACE")
    vertex_of = integer_attribute(mesh, BASE_VERTEX_ATTRIBUTE, "POINT")
    found = numpy.full(len(mesh.loops), -1, dtype=numpy.int64)
    findings = []
    for polygon in mesh.polygons:
        start, size = before["polygons"][int(face_of[polygon.index])]
        where = {int(before["loop_vertices"][loop]): loop for loop in range(start, start + size)}
        loops = [where.get(int(vertex_of[vertex]), -1) for vertex in polygon.vertices]
        if len(loops) != size or -1 in loops:
            findings.append(f"face {polygon.index} has other corners than base face "
                            f"{int(face_of[polygon.index])}")
            continue
        if any((loop - loops[0]) % size != step for step, loop in enumerate(loops)):
            findings.append(f"face {polygon.index} is wound otherwise than base face "
                            f"{int(face_of[polygon.index])}")
        found[list(polygon.loop_indices)] = loops
    return found, findings


def compare_part(before: dict, other: dict, obj, label: int, faces: list[int],
                 normal_tolerance: float) -> dict:
    """Every check of what a part kept of the mesh it was cut from."""
    after, mesh = mesh_state(obj), obj.data
    now = other_state(obj)
    checks = {"names": _check([f"{name}: {before['names'][name]} became {after['names'][name]}"
                               for name in before["names"]
                               if before["names"][name] != after["names"][name]]),
              "transform": _check([] if now["matrix_world"] == other["matrix_world"] else
                                  [f"the object's world matrix became {now['matrix_world']}"]),
              "armature": _check([] if now["bones"] == other["bones"] else
                                 ["the bones of the armature are not the ones the source had"])}
    names = {attribute.name for attribute in mesh.attributes}
    missing = sorted({BASE_FACE_ATTRIBUTE, BASE_VERTEX_ATTRIBUTE, LABEL_ATTRIBUTE,
                      SOURCE_ATTRIBUTE} - names)
    if missing:
        checks["faces"] = _check([f"the part lacks the attribute {name}" for name in missing])
        return checks
    face_of = integer_attribute(mesh, BASE_FACE_ATTRIBUTE, "FACE")
    vertex_of = integer_attribute(mesh, BASE_VERTEX_ATTRIBUTE, "POINT")
    wanted_vertices = sorted({int(before["loop_vertices"][loop]) for face in faces
                              for loop in range(before["polygons"][face][0],
                                                sum(before["polygons"][face]))})
    findings = []
    if sorted(face_of.tolist()) != faces:
        findings.append(f"{len(face_of)} faces; the {len(faces)} of the label expected, each once")
    if sorted(vertex_of.tolist()) != wanted_vertices:
        findings.append(f"{len(vertex_of)} vertices; the {len(wanted_vertices)} of those faces "
                        "expected, each once")
    checks["faces"] = _check(findings)
    if findings:
        return checks

    def worst(name: str, found: numpy.ndarray, wanted: numpy.ndarray) -> list[str]:
        gap = float(numpy.abs(found - wanted).max()) if len(found) else 0.0
        return [f"{name}: off by up to {gap:.6g}"] if gap > TOLERANCE else []

    checks["positions"] = _check(worst("position", after["positions"],
                                       before["positions"][vertex_of]))
    checks["weights"] = _check(worst("weight", after["weights"], before["weights"][vertex_of]))
    checks["shape_keys"] = _check([
        finding for name, values in before["shape_keys"].items() if name in after["shape_keys"]
        for finding in worst(f"shape key {name}", after["shape_keys"][name], values[vertex_of])])
    loops, findings = base_corners(before, mesh)
    checks["face_corners"] = _check(findings)
    if findings:
        return checks
    checks["uvs"] = _check([
        finding for name, values in before["corners"].items()
        if name.startswith("uv:") and name in after["corners"]
        for finding in worst(f"UV layer {name[3:]}", after["corners"][name], values[loops])])
    if "normal" in before["corners"]:
        if "normal" not in after["corners"]:
            checks["custom_normals"] = _check(["the part has no custom normals"])
        else:
            cosine = numpy.clip((after["corners"]["normal"] * before["corners"]["normal"][loops])
                                .sum(axis=1), -1.0, 1.0)
            off = numpy.degrees(numpy.arccos(cosine))
            off = off[off > normal_tolerance]
            checks["custom_normals"] = _check(
                [f"{len(off)} face corners turned by up to {off.max():.3f} degrees"]
                if len(off) else [])
    findings = []
    for name, (domain, values) in other["colors"].items():
        if name not in now["colors"] or now["colors"][name][0] != domain:
            findings.append(f"{name}: missing or on another domain")
        elif domain in ("POINT", "CORNER"):
            findings += worst(f"color attribute {name}", now["colors"][name][1],
                              values[vertex_of if domain == "POINT" else loops])
        else:
            findings.append(f"{name}: on the domain {domain}, which is not compared")
    checks["colors"] = _check(findings)
    checks["materials"] = _check([
        f"face {index} from base face {int(face)}" for index, face in enumerate(face_of)
        if after["material_indices"][index] != before["material_indices"][int(face)]])
    labels = integer_attribute(mesh, LABEL_ATTRIBUTE, "FACE")
    checks["labels"] = _check([f"face {index}" for index in numpy.flatnonzero(labels != label)])
    return checks


def separate(job: dict) -> dict:
    """Write one part file per label; read each again and say what it kept."""
    # The part files are written and described as the extraction's are.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from blender_extract import (
        describe_geometry, describe_rig, describe_transform, discard, export_part,
    )
    obj = bpy.data.objects.get(job["object"])
    if obj is None or obj.type != "MESH":
        raise SystemExit(f"No mesh object named {job['object']}.")
    mesh = obj.data
    if len(mesh.polygons) != len(job["labels"]):
        raise SystemExit("The mesh is not the one the labels are for.")
    labels = [LABEL_ORDER.index(name) for name in job["labels"]]
    before, other = mesh_state(obj), other_state(obj)
    matrix = numpy.array(obj.matrix_world, dtype=numpy.float64)
    world = before["positions"] @ matrix[:3, :3].T + matrix[:3, 3]
    planned = plan_separation(world.tolist(), [list(polygon.vertices) for polygon in mesh.polygons],
                              job["labels"], job["weld_tolerance"])
    normal_tolerance = job.get("normal_tolerance_degrees", NORMAL_TOLERANCE_DEGREES)
    output_dir = Path(job["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        bpy.ops.file.pack_all()
    except RuntimeError as error:   # a texture that is not there cannot be packed
        print(f"Not every image could be packed: {error}")

    parts = []
    for plan in planned:
        label = LABEL_ORDER.index(plan["label"])
        part = cut_out(obj, labels, label)
        if "normal" in before["corners"]:
            # Taking faces away changes the normals custom ones are stored against;
            # they are put back from the source's and read again from the part file.
            loops, findings = base_corners(before, part.data)
            if not findings:
                part.data.normals_split_custom_set(before["corners"]["normal"][loops].tolist())
        part_id = job["part_ids"][plan["label"]]
        file_name = part_id + ".blend"
        export_part(part, output_dir / file_name, "blend")
        parts.append({
            "part_id": part_id, "label": plan["label"], "object_name": part.name,
            "extraction": {"method": EXTRACTION_METHOD, "object_name": obj.name,
                           "material_name": None, "label": plan["label"]},
            "file": {"name": file_name, "format": "blend"},
            "geometry": describe_geometry(part, job["weld_tolerance"],
                                          job.get("tiny_island_polygons", 4),
                                          plan["cut_boundary_edge_count"]),
            "source_boundary_edge_count": plan["source_boundary_edge_count"],
            "transform": describe_transform(obj),
            "uv_layers": [layer.name for layer in part.data.uv_layers],
            "vertex_groups": [group.name for group in part.vertex_groups],
            "shape_keys": ([key.name for key in part.data.shape_keys.key_blocks]
                           if part.data.shape_keys else []),
            "shape_key_details": shape_key_details(part),
            "materials": [slot.material.name for slot in part.material_slots if slot.material],
            "rig": describe_rig(part),
            "faces": plan["faces"],
        })
        discard(part)

    # Every part is judged by what its file holds. This discards the scene, so
    # it comes after everything was written and described.
    failed = []
    for part in parts:
        reset_to_empty_scene()
        meshes = [found for found in load_part_file(output_dir / part["file"]["name"])
                  if found.type == "MESH" and found.data.polygons]
        if len(meshes) != 1:
            part["checks"] = {"faces": _check([f"the file holds {len(meshes)} meshes with faces"])}
        else:
            part["checks"] = compare_part(before, other, meshes[0],
                                          LABEL_ORDER.index(part["label"]), part.pop("faces"),
                                          normal_tolerance)
        part.pop("faces", None)
        failed += [f"{part['label']}:{name}" for name, check in sorted(part["checks"].items())
                   if check["result"] == "failed"]
    if failed:   # parts that lost something are not kept, nor the ones beside them
        for part in parts:
            (output_dir / part["file"]["name"]).unlink(missing_ok=True)
    return {"status": "rolled_back" if failed else "separated", "failed_checks": failed,
            "base_face_count": len(labels), "parts": parts,
            "not_checked": SEPARATION_NOT_CHECKED}


def main() -> None:
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8")) if args.job else {}
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
        note = None
    else:
        note = load_source(args.input)
    if args.action == "cut":
        args.output.write_text(json.dumps({
            "blender": bpy.app.version_string, **cut(job)}), encoding="utf-8")
        print(f"Segmentation cut: {args.output}")
        return
    if args.action == "separate":
        args.output.write_text(json.dumps({
            "blender": bpy.app.version_string, **separate(job)}), encoding="utf-8")
        print(f"Segmentation parts: {args.output}")
        return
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
