"""Find where a mesh's base colour looks like the other material of the character.

Run inside Blender (src/modularcharacter/contamination_cli.py does that). Reads the asset,
a label per face and the search's parameters from the job; writes the measurements as JSON
and, for every texture with a finding, a mask of its texels and which region each belongs to.
Then draws the asset from the directions of the job and measures each region in every view
that shows it. The asset is only read.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from dataclasses import asdict
from pathlib import Path

import bpy
import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_face_apply import Refused, triangles_of  # noqa: E402
from blender_material import save_png  # noqa: E402
from blender_segment import (  # noqa: E402
    read_picture, render_views, view_axes, world_triangles,
)

from modularcharacter.adapters.blender.face_material import pixels_of  # noqa: E402
from modularcharacter.adapters.blender.face_project import (  # noqa: E402
    TILE, cells, near_change,
)
from modularcharacter.adapters.blender.region_views import (  # noqa: E402
    crop_with_outline, patches_shown, places, region_in_view,
)
from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.adapters.blender.surface_patches import (  # noqa: E402
    GRID, SearchParameters, connected, gather, keys, lab, look_up, neighbours, scatter, search,
)
from modularcharacter.core.segmentation.labels import LABELS, load_label_file  # noqa: E402

WELD = 1e-3          # of a cube: vertices this near are one, as at a UV seam


def areas_of(corners: numpy.ndarray) -> numpy.ndarray:
    return numpy.linalg.norm(numpy.cross(corners[:, 1] - corners[:, 0],
                                         corners[:, 2] - corners[:, 0]), axis=1) / 2


def pieces_of(positions: numpy.ndarray, triangles: numpy.ndarray, near: float) -> numpy.ndarray:
    """The piece of mesh each triangle belongs to, joined over vertices in one place."""
    _, welded = numpy.unique(numpy.round(positions / near).astype(numpy.int64), axis=0,
                             return_inverse=True)
    corners = welded.reshape(-1)[triangles]
    joined = connected(int(corners.max()) + 1,
                       numpy.concatenate([corners[:, :2], corners[:, 1:]]))
    return numpy.unique(joined[corners[:, 0]], return_inverse=True)[1].reshape(-1)


def write_mask(image, number: int, uv: numpy.ndarray, corners: numpy.ndarray,
               labels: numpy.ndarray, chosen: numpy.ndarray, region_of: tuple,
               low: numpy.ndarray, size: float, everyone: numpy.ndarray, out: Path) -> dict:
    """The texels of the regions in one image: a mask, white where one lies, a map with the
    region of every texel (-1 for none), and for each region how many texels it has, how many
    of them another surface shows too, on how many UV islands they lie and how many of them
    touch a texel of another island, whose colour filtering mixes in."""
    width, height = image.size
    scale = numpy.array([width, height], dtype=float)
    wanted, names = region_of
    region = numpy.zeros((height, width), dtype=numpy.int32)       # 0 for none
    for index in numpy.nonzero(chosen)[0]:
        found = cells(uv[index] * scale, width, height)
        if found is None:
            continue
        rows, columns, share = found
        key = keys(share @ corners[index], labels[index], low, size)
        place = numpy.minimum(numpy.searchsorted(wanted, key), len(wanted) - 1)
        inside = wanted[place] == key
        region[rows[inside], columns[inside]] = names[place[inside]] + 1
    marked = numpy.zeros((-(-height // TILE), -(-width // TILE)), dtype=bool)
    rows, columns = numpy.nonzero(region)
    marked[rows // TILE, columns // TILE] = True
    uses = numpy.zeros((height, width), dtype=numpy.int32)
    island = numpy.zeros((height, width), dtype=numpy.int64)       # 0 for none
    if len(rows):
        texels = everyone * scale
        of_triangle = islands_of(texels)
        for index in numpy.nonzero(near_change(texels, marked))[0]:
            found = cells(texels[index], width, height)
            if found is not None:
                numpy.add.at(uses, found[:2], 1)
                island[found[:2]] = of_triangle[index] + 1
    seam = numpy.zeros((height, width), dtype=bool)
    for shift, axis in ((1, 0), (-1, 0), (1, 1), (-1, 1)):
        beside = numpy.roll(island, shift, axis)
        seam |= (beside > 0) & (beside != island)
    name = f"mask_{number}.png"
    white = numpy.repeat((region > 0).astype(numpy.float32)[..., None], 4, axis=2)
    white[..., 3] = 1.0
    save_png(f"mask_{number}", white, out / name, "Non-Color")
    write_map(out / f"regions_{number}.npy.gz", region - 1)
    counts = numpy.bincount(region.reshape(-1), minlength=int(names.max()) + 2)
    shared = numpy.bincount(region[uses > 1], minlength=len(counts))
    seams = numpy.bincount(region[seam], minlength=len(counts))
    pairs = numpy.unique(numpy.stack([region[region > 0], island[region > 0]]), axis=1)
    held = numpy.bincount(pairs[0], minlength=len(counts))
    return {"image": image.name, "size": [width, height], "mask": name,
            "region_map": f"regions_{number}.npy.gz",
            "regions": [{"region": int(index) - 1, "texels": int(counts[index]),
                         "shared_texels": int(shared[index]),
                         "uv_islands": int(held[index]), "seam_texels": int(seams[index])}
                        for index in numpy.nonzero(counts)[0] if index]}


def islands_of(texels: numpy.ndarray) -> numpy.ndarray:
    """The UV island of each triangle (N x 3 x 2, in texels), joined over shared corners."""
    _, corner = numpy.unique(numpy.round(texels.reshape(-1, 2) * 64).astype(numpy.int64),
                             axis=0, return_inverse=True)
    corner = corner.reshape(-1, 3)
    return connected(int(corner.max()) + 1,
                     numpy.concatenate([corner[:, :2], corner[:, 1:]]))[corner[:, 0]]


def write_map(path: Path, values: numpy.ndarray) -> None:
    with open(path, "wb") as raw, gzip.GzipFile(      # mtime 0: the same map, the same file
            fileobj=raw, mode="wb", mtime=0) as stream:
        numpy.save(stream, values)


def look_at(job: dict, result: dict, labels: numpy.ndarray, wanted: numpy.ndarray,
            names: numpy.ndarray, areas: numpy.ndarray, measured: numpy.ndarray,
            low: numpy.ndarray, cube: float) -> None:
    """Draw the asset and add to every region what each view shows of it, the share of it
    that any view shows, and a picture. `wanted` are the regions' patches, `names` their
    regions, `areas` their areas and `measured` the faces whose colour could be read: the
    others are drawn, but in a colour that means nothing. Changes the materials of the scene in memory."""
    out, size = Path(job["output_dir"]), job["views"]["size"]
    drawn = render_views({**job["views"], "object": job["object"], "opaque": "everything",
                          "albedo": True, "output_dir": str(out / "views")})
    regions = result["regions"]
    seen = numpy.zeros(len(wanted), dtype=bool)
    best: list = [None] * len(regions)
    for region in regions:
        region["views"] = []
    for view in drawn["views"]:
        ids, depth = (numpy.load(gzip.open(out / "views" / view["files"][kind]))
                      for kind in ("faces", "depth"))
        picture = read_picture(out / "views" / f"{view['name']}_albedo.png", size)
        _, toward, right, up = view_axes(view["direction"])
        points = places(depth, right, up, toward, drawn["center"], drawn["ortho_scale"])
        shown = patches_shown(ids, points, labels, wanted, low, cube)
        seen[numpy.unique(shown[shown >= 0])] = True
        of_region = numpy.where(shown >= 0, names[shown], -1)
        label = numpy.where((ids >= 0) & measured[ids], labels[ids], -1)
        for number in numpy.unique(of_region[of_region >= 0]):
            region, inside = regions[number], of_region == number
            entry = region_in_view(inside, (of_region < 0)
                                   & (label == LABELS.index(region["lies_on"])),
                                   points, picture, region["colour"], cube)
            region["views"].append({"view": view["name"], **entry})
            if best[number] is None or entry["pixels"] > best[number][0]:
                best[number] = (entry["pixels"], view["name"], crop_with_outline(inside, picture))
    for number, region in enumerate(regions):
        mine = names == number
        region["seen"] = float(areas[mine & seen].sum() / areas[mine].sum())
        region["picture"] = None
        if best[number] is not None:
            name = f"region_{number:03d}.png"
            rows = numpy.ones((*best[number][2].shape[:2], 4), dtype=numpy.float32)
            rows[..., :3] = best[number][2]
            save_png(name, rows, out / name)
            region["picture"] = {"file": name, "view": best[number][1]}
    result["views"] = {
        **{key: drawn[key] for key in ("size", "samples", "engine", "camera", "ortho_scale",
                                       "center", "drawn_opaque")},
        "views": [{"name": view["name"], "direction": view["direction"],
                   "files": {**view["files"], "albedo": f"{view['name']}_albedo.png"},
                   "silhouette_mismatch": view["silhouette_mismatch"]}
                  for view in drawn["views"]]}


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("--input", "--output", "--job"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    if args.input.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(args.input))
    else:
        load_source(args.input)
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons]
    target = next((obj for obj in meshes if obj.name == job["object"]), None)
    if target is None:
        raise RuntimeError(f"There is no mesh object {job['object']!r}. Known: "
                           + ", ".join(sorted(obj.name for obj in meshes)))
    parameters = SearchParameters(**job["parameters"])
    named = load_label_file(Path(job["labels"]), len(target.data.polygons))["labels"]
    positions, triangles, polygons = world_triangles(target)
    labels = numpy.array([LABELS.index(name) for name in named])[polygons]
    corners = positions[triangles]
    areas = areas_of(corners)
    used = corners[areas > 0.0].reshape(-1, 3)
    low = used.min(axis=0)
    size = float((used.max(axis=0) - low).max()) / GRID
    shows = areas > 1e-6 * size ** 2          # spare parts drawn together show nothing
    pieces = pieces_of(positions, triangles, size * WELD)
    result = {"object": target.name, "face_count": len(named), "cube": size,
              "parameters": asdict(parameters), "area": float(areas[shows].sum()),
              "area_by_label": {name: float(areas[shows & (labels == index)].sum())
                                for index, name in enumerate(LABELS)},
              "refused": None, "regions": [], "alike": {}, "textures": [], "views": None}
    try:
        images = triangles_of(target)
    except Refused as error:
        images, result["refused"] = {}, str(error)
    points, colours, weights, owner, parts = [], [], [], [], []
    for image, found in images.items():
        chosen = numpy.concatenate([part[0] for part in found])
        uv = numpy.concatenate([part[1] for part in found])
        uv, chosen = uv[shows[chosen]], chosen[shows[chosen]]
        parts.append((image, chosen, uv))
        if not len(chosen):
            continue
        triangle, share = scatter(areas[chosen], size)
        points.append(numpy.einsum("ij,ijk->ik", share, corners[chosen[triangle]]))
        where = numpy.einsum("ij,ijk->ik", share, uv[triangle])
        colours.append(lab(look_up(pixels_of(image)[..., :3], where).astype(float)))
        weights.append((areas[chosen] / numpy.bincount(triangle))[triangle])
        owner.append(chosen[triangle])
    result["measured_area"] = float(sum(areas[chosen].sum() for _, chosen, _ in parts))
    if points:
        owner = numpy.concatenate(owner)
        points = numpy.concatenate(points)
        patches = gather(keys(points, labels[owner], low, size), numpy.concatenate(colours),
                         numpy.concatenate(weights), pieces[owner])
        pairs = neighbours(patches["cube"])
        region_of_patch = numpy.full(len(patches["key"]), -1)
        for lies_on, resembles in job["directions"]:
            regions, alike = search(patches, pairs, LABELS.index(lies_on),
                                    LABELS.index(resembles), parameters)
            result["alike"][resembles] = alike
            for region in regions:
                inside = region.pop("patches")
                region_of_patch[inside] = len(result["regions"])
                held = numpy.isin(patches["number"], inside)
                cube = patches["cube"][inside]
                result["regions"].append({
                    **region, "colour": region["colour"].tolist(), "lies_on": lies_on,
                    "patch_count": len(inside), "center": points[held].mean(axis=0).tolist(),
                    "bounds": [(low + (cube.min(axis=0) - 1) * size).tolist(),
                               (low + cube.max(axis=0) * size).tolist()],
                    "faces": numpy.unique(polygons[owner[held]]).tolist()})
        flagged = region_of_patch >= 0
        if flagged.any():
            region_of = (patches["key"][flagged], region_of_patch[flagged])
            touched = numpy.zeros(len(areas), dtype=bool)
            touched[owner[flagged[patches["number"]]]] = True
            others: dict = {}
            for obj in meshes:
                try:
                    using = images if obj is target else triangles_of(obj)
                except Refused:
                    continue     # what moves its texture is not worked out
                for image, found in using.items():
                    if image in images:
                        others.setdefault(image, []).extend(uv for _, uv in found)
            for number, (image, chosen, uv) in enumerate(parts):
                if touched[chosen].any():
                    result["textures"].append(write_mask(
                        image, number, uv, corners[chosen], labels[chosen], touched[chosen],
                        region_of, low, size, numpy.concatenate(others[image]),
                        Path(job["output_dir"])))
            by_face = numpy.array([LABELS.index(name) for name in named])
            measured = numpy.zeros(len(named), dtype=bool)
            for _, chosen, _ in parts:
                measured[polygons[chosen]] = True
            look_at(job, result, by_face, *region_of, patches["area"][flagged], measured,
                    low, size)
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
