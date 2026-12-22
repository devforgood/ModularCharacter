"""Read the textures, materials and UVs of the face regions of a mesh.

Run inside Blender (src/modularcharacter/face_cli.py does that) with a job
{"object", "regions": a region per mesh face, "picture", "faces": the close-up of the
face's colours and the mesh face each of its pixels shows}. It measures the detail in
that picture, reads what the materials do with alpha, light and normals on each
region, and how each UV layer unwraps it. What the numbers mean is decided outside
Blender (core/face_repair/detectors.py). Nothing is saved to the asset.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import bpy
import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.face_material import (  # noqa: E402
    SEE_THROUGH, channel, driver_of, images_behind, pixels_of, principled,
)
from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.adapters.blender.texture_measures import detail  # noqa: E402

OVERLAP_GRID = 1024       # cells per side on which UV triangles are counted
SCALARS = {"roughness": "Roughness", "metallic": "Metallic", "ior": "IOR",
           "specular": "Specular IOR Level", "coat": "Coat Weight",
           "transmission": "Transmission Weight"}


def fill(triangles, width: int, height: int, add=None):
    """Cells whose centre lies in a triangle (in cells): a mask, or counts added to `add`."""
    target = numpy.zeros((height, width), dtype=bool) if add is None else add
    for a, b, c in triangles:
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if area == 0.0:
            continue
        left = max(int(numpy.floor(min(a[0], b[0], c[0]) - 0.5)), 0)
        low = max(int(numpy.floor(min(a[1], b[1], c[1]) - 0.5)), 0)
        right = min(int(numpy.ceil(max(a[0], b[0], c[0]) + 0.5)), width)
        high = min(int(numpy.ceil(max(a[1], b[1], c[1]) + 0.5)), height)
        if left >= right or low >= high:
            continue
        x = numpy.arange(left, right) + 0.5
        y = (numpy.arange(low, high) + 0.5)[:, None]
        first = ((b[0] - x) * (c[1] - y) - (b[1] - y) * (c[0] - x)) / area
        second = ((c[0] - x) * (a[1] - y) - (c[1] - y) * (a[0] - x)) / area
        inside = (first > 0.0) & (second > 0.0) & (first + second < 1.0)
        if add is None:
            target[low:high, left:right] |= inside
        else:
            target[low:high, left:right] += inside
    return target


def home(triangles: numpy.ndarray) -> tuple[numpy.ndarray, int]:
    """Triangles moved by whole tiles into the unit square, and how many had to be."""
    tile = numpy.floor(triangles.mean(axis=1, keepdims=True))
    return triangles - tile, int((tile != 0).any(axis=(1, 2)).sum())


def uv_measures(uv: numpy.ndarray, positions: numpy.ndarray) -> dict:
    """How triangles (N x 3) are unwrapped. Stretch: the ratio of the longest to the
    shortest way the map scales a triangle, 1 when it keeps its shape."""
    first, second = positions[:, 1] - positions[:, 0], positions[:, 2] - positions[:, 0]
    area = numpy.linalg.norm(numpy.cross(first, second), axis=1) / 2.0
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    signed = (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) / 2.0
    total = float(area.sum()) or 1.0
    flat = numpy.abs(signed) < 1e-12
    good = ~flat & (area > 1e-16)
    length = numpy.linalg.norm(first, axis=1)
    along = first / numpy.maximum(length, 1e-12)[:, None]
    x2 = (second * along).sum(axis=1)
    y2 = numpy.linalg.norm(second - along * x2[:, None], axis=1)
    stretch = numpy.ones(len(uv))
    with numpy.errstate(divide="ignore", invalid="ignore"):
        column1 = a / length[:, None]
        column2 = (b - column1 * x2[:, None]) / y2[:, None]
        jacobian = numpy.stack([column1, column2], axis=2)
        jacobian[~good] = numpy.eye(2)
        singular = numpy.linalg.svd(jacobian, compute_uv=False)
        stretch = singular[:, 0] / numpy.maximum(singular[:, 1], 1e-12)
    moved, outside = home(uv)
    counts = fill(moved * OVERLAP_GRID, OVERLAP_GRID, OVERLAP_GRID,
                  numpy.zeros((OVERLAP_GRID, OVERLAP_GRID), dtype=numpy.int32))
    covered = int((counts > 0).sum())
    order = numpy.argsort(stretch)
    weight = numpy.cumsum(area[order]) / total
    mirrored = float(area[signed < 0].sum()) / total
    return {"triangle_count": len(uv), "uv_area": round(float(numpy.abs(signed).sum()), 9),
            "degenerate_area_ratio": round(float(area[flat].sum()) / total, 6),
            "outside_unit_square": outside,
            "overlap_ratio": round(int((counts > 1).sum()) / covered, 6) if covered else None,
            "mirrored_area_ratio": round(mirrored, 6),
            "stretch_median": round(float(stretch[order][numpy.searchsorted(weight, 0.5)]), 4),
            "stretch_p95": round(float(stretch[order][min(numpy.searchsorted(weight, 0.95),
                                                         len(order) - 1)]), 4)}


def largest_island(uv: numpy.ndarray, vertices: numpy.ndarray, area: numpy.ndarray) -> float:
    """The share of the surface in the largest connected piece of the texture."""
    keys = numpy.concatenate([vertices.reshape(-1, 1),
                              numpy.round(uv.reshape(-1, 2) * 1e5)], axis=1)
    _, corner = numpy.unique(keys, axis=0, return_inverse=True)
    parent = list(range(int(corner.max()) + 1))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index
    for a, b, c in corner.reshape(-1, 3).tolist():
        parent[root(a)] = root(b)
        parent[root(b)] = root(c)
    pieces: dict[int, float] = {}
    for first, size in zip(corner.reshape(-1, 3)[:, 0].tolist(), area.tolist(), strict=True):
        pieces[root(first)] = pieces.get(root(first), 0.0) + size
    return max(pieces.values()) / (float(area.sum()) or 1.0)


def inputs_of(shader) -> dict:
    """What drives each input that decides how skin takes light: a number or an image."""
    found = {}
    for key, name in SCALARS.items():
        socket = shader.inputs.get(name)
        if socket is not None:
            driver = driver_of(socket)
            found[key] = {"value": None if socket.is_linked else round(
                float(socket.default_value), 6),
                "image": driver[0].image.name if driver else None,
                "linked": socket.is_linked}
    normal = images_behind(shader.inputs["Normal"])
    found["normal"] = {"linked": shader.inputs["Normal"].is_linked, "images": [
        {"name": node.image.name, "size": list(node.image.size),
         "colorspace": node.image.colorspace_settings.name} for node, _ in normal]}
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
    else:
        load_source(args.input)
    obj = bpy.data.objects[job["object"]]
    mesh = obj.data
    if len(job["regions"]) != len(mesh.polygons):
        raise SystemExit("The regions are not of this mesh.")
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    corners, loops = numpy.empty(count * 3, dtype=int), numpy.empty(count * 3, dtype=int)
    polygon, slots = numpy.empty(count, dtype=int), numpy.empty(count, dtype=int)
    mesh.loop_triangles.foreach_get("vertices", corners)
    mesh.loop_triangles.foreach_get("loops", loops)
    mesh.loop_triangles.foreach_get("polygon_index", polygon)
    mesh.loop_triangles.foreach_get("material_index", slots)
    places = numpy.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", places)
    places = (places.reshape(-1, 3) @ numpy.array(obj.matrix_world)[:3, :3].T)[corners]
    places, vertices = places.reshape(-1, 3, 3), corners.reshape(-1, 3)
    surface = numpy.linalg.norm(numpy.cross(places[:, 1] - places[:, 0],
                                            places[:, 2] - places[:, 0]), axis=1) / 2.0
    layers = {}
    for layer in mesh.uv_layers:
        flat = numpy.empty(len(mesh.loops) * 2)
        layer.data.foreach_get("uv", flat)
        layers[layer.name] = flat.reshape(-1, 2)[loops].reshape(-1, 3, 2)
    active = mesh.uv_layers.active.name if mesh.uv_layers.active else None
    region_of = numpy.array(job["regions"])[polygon]
    names = [name for name in dict.fromkeys(job["regions"]) if name != "unknown"]
    result = {"object": obj.name, "uv_layers": list(layers), "active_uv_layer": active,
              "regions": {}, "materials": {}}
    pixels: dict[str, numpy.ndarray] = {}

    def loaded(image):
        if image.name not in pixels:
            pixels[image.name] = pixels_of(image)
        return pixels[image.name]

    for region in names:
        mine = region_of == region
        entry = {"triangle_count": int(mine.sum()), "materials": [],
                 "uv": {name: {**uv_measures(uv[mine], places[mine]),
                               "largest_island_ratio": round(largest_island(
                                   uv[mine], vertices[mine], surface[mine]), 6)}
                        for name, uv in layers.items()}}
        result["regions"][region] = entry
        for slot in sorted(set(slots[mine].tolist())):
            material = obj.material_slots[slot].material if slot < len(obj.material_slots) else None
            shader = principled(material)
            chosen = mine & (slots == slot)
            cut = {"material": material.name if material else None, "problem": None,
                   "triangle_count": int(chosen.sum())}
            entry["materials"].append(cut)
            if shader is None or active is None:
                cut["problem"] = "no Principled BSDF" if shader is None else "no UV map"
                continue
            result["materials"][material.name] = inputs_of(shader)
            triangles, _ = home(layers[active][chosen])

            def over_region(image, triangles=triangles):
                """Pixels of an image and the mask of those the region covers."""
                values = loaded(image)
                height, width = values.shape[:2]
                return values, fill(triangles * (width, height), width, height)

            cut["scalars"] = {}
            for key, name in SCALARS.items():
                driver = driver_of(shader.inputs[name]) if name in shader.inputs else None
                if driver and driver[0].image.size[0]:
                    values, mask = over_region(driver[0].image)
                    if mask.any():
                        cut["scalars"][key] = round(
                            float(channel(values, driver[1])[mask].mean()), 6)
            alpha = shader.inputs["Alpha"]
            driver = driver_of(alpha)
            cut["alpha"] = None
            if not alpha.is_linked:
                value = float(alpha.default_value)
                cut["alpha"] = {"image": None, "output": None, "see_through_ratio": float(
                    SEE_THROUGH[0] < value < SEE_THROUGH[1]),
                    "hole_ratio": float(value <= SEE_THROUGH[0])}
            elif driver and driver[0].image.size[0]:
                values, mask = over_region(driver[0].image)
                if mask.any():
                    seen = channel(values, driver[1])[mask]
                    cut["alpha"] = {
                        "image": driver[0].image.name, "output": driver[1],
                        "see_through_ratio": round(float(
                            ((seen > SEE_THROUGH[0]) & (seen < SEE_THROUGH[1])).mean()), 6),
                        "hole_ratio": round(float((seen <= SEE_THROUGH[0]).mean()), 6)}
            usable = [node for node, _ in images_behind(shader.inputs["Base Color"])
                      if node.image.size[0]]
            if len(usable) != 1:
                cut["problem"] = f"{len(usable)} readable base colour images"
                continue
            _, mask = over_region(usable[0].image)
            cut.update(image=usable[0].image.name, image_size=list(usable[0].image.size),
                       colorspace=usable[0].image.colorspace_settings.name,
                       texel_count=int(mask.sum()))
    with gzip.open(job["faces"], "rb") as stream:
        shown = numpy.load(stream)
    names = numpy.array([*("" if name == "unknown" else name for name in job["regions"]), "", ""])
    picture = pixels_of(bpy.data.images.load(job["picture"])) * 255.0
    result["detail"] = detail(picture, names[shown])
    args.output.write_text(json.dumps(result, indent=1), encoding="utf-8")


main()
