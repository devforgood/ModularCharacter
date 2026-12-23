"""Find where a mesh's base colour looks like the other material of the character.

Run inside Blender (src/modularcharacter/contamination_cli.py does that). Reads the asset,
a label per face and the search's parameters from the job; writes the measurements as JSON
and, for every texture with a finding, a mask of its texels and which region each belongs to.
Draws the asset from the directions of the job first: the surface a view shows is searched by
itself, and each region is measured in every view that shows it. The asset is only read.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import bpy
import numpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_face_apply import Refused, base_image, triangles_of  # noqa: E402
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
    settled,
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
               known: numpy.ndarray, low: numpy.ndarray, size: float, everyone: numpy.ndarray, out: Path) -> dict:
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
        points = share @ corners[index]
        key = settled(points, keys(points, labels[index], low, size), known, low, size)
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


def draw(job: dict) -> dict:
    """The asset drawn from the directions of the job, as the report has it. Changes the
    materials of the scene in memory."""
    drawn = render_views({**job["views"], "object": job["object"], "opaque": "everything",
                          "albedo": True, "output_dir": str(Path(job["output_dir"]) / "views")})
    return {
        **{key: drawn[key] for key in ("size", "samples", "engine", "camera", "ortho_scale",
                                       "center", "drawn_opaque")},
        "views": [{"name": view["name"], "direction": view["direction"],
                   "files": {**view["files"], "albedo": f"{view['name']}_albedo.png"},
                   "silhouette_mismatch": view["silhouette_mismatch"]}
                  for view in drawn["views"]]}


def each_view(folder: Path, views: dict, surface: SimpleNamespace) -> Iterator[tuple]:
    """For each view that `draw` left in `folder` its entry and, for each pixel, the face,
    the place in the world and the patch it shows (its number, or -1)."""
    for view in views["views"]:
        ids, depth = (numpy.load(gzip.open(folder / "views" / view["files"][kind]))
                      for kind in ("faces", "depth"))
        _, toward, right, up = view_axes(view["direction"])
        points = places(depth, right, up, toward, views["center"], views["ortho_scale"])
        yield view, ids, points, patches_shown(ids, points, surface.by_face,
                                               surface.patches["key"], surface.low, surface.size)


def seen_in(folder: Path, views: dict, surface: SimpleNamespace) -> numpy.ndarray:
    """Which patches any of the views shows."""
    seen = numpy.zeros(len(surface.patches["key"]), dtype=bool)
    for _, _, _, shown in each_view(folder, views, surface):
        seen[numpy.unique(shown[shown >= 0])] = True
    return seen


def look_at(out: Path, result: dict, surface: SimpleNamespace, region_of_patch: numpy.ndarray,
            seen: numpy.ndarray) -> None:
    """Add to every region what each view shows of it, the share of it that any view shows,
    and a picture. Faces whose colour could not be read are drawn too, but in a colour that
    means nothing."""
    regions, cube, areas = result["regions"], surface.size, surface.patches["area"]
    measured = numpy.zeros(len(surface.by_face), dtype=bool)
    for _, chosen, _ in surface.parts:
        measured[surface.polygons[chosen]] = True
    best: list = [None] * len(regions)
    for region in regions:
        region["views"] = []
    for view, ids, points, shown in each_view(out, result["views"], surface):
        picture = read_picture(out / "views" / view["files"]["albedo"], result["views"]["size"])
        of_region = numpy.where(shown >= 0, region_of_patch[shown], -1)
        label = numpy.where((ids >= 0) & measured[ids], surface.by_face[ids], -1)
        for number in numpy.unique(of_region[of_region >= 0]):
            region, inside = regions[number], of_region == number
            entry = region_in_view(inside, (of_region < 0)
                                   & (label == LABELS.index(region["lies_on"])),
                                   points, picture, region["colour"], cube)
            region["views"].append({"view": view["name"], **entry})
            if best[number] is None or entry["pixels"] > best[number][0]:
                best[number] = (entry["pixels"], view["name"], crop_with_outline(inside, picture))
    for number, region in enumerate(regions):
        mine = region_of_patch == number
        region["seen"] = float(areas[mine & seen].sum() / areas[mine].sum())
        region["picture"] = None
        if best[number] is not None:
            name = f"region_{number:03d}.png"
            rows = numpy.ones((*best[number][2].shape[:2], 4), dtype=numpy.float32)
            rows[..., :3] = best[number][2]
            save_png(name, rows, out / name)
            region["picture"] = {"file": name, "view": best[number][1]}


def open_source(path: Path) -> None:
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        load_source(path)


def measure(job: dict) -> SimpleNamespace:
    """The colours of the object of the job on its surface, in the scene that is open.

    `meshes`, `target`, `by_face` (the label number of each face); for each triangle its
    `corners`, `polygons`, `labels` and `areas`; the grid's `low` and `size`; `shows`, the
    triangles large enough to be seen; `parts` (image, triangles, UV corners); for each
    point scattered over them `points`, `shown`, its colour, `owner`, its triangle, and
    `shares`, the weights of the corners; `patches` and `pairs`,
    None when nothing could be read, and then `refused` may say why.
    """
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data.polygons]
    target = next((obj for obj in meshes if obj.name == job["object"]), None)
    if target is None:
        raise RuntimeError(f"There is no mesh object {job['object']!r}. Known: "
                           + ", ".join(sorted(obj.name for obj in meshes)))
    named = load_label_file(Path(job["labels"]), len(target.data.polygons))["labels"]
    by_face = numpy.array([LABELS.index(name) for name in named])
    positions, triangles, polygons = world_triangles(target)
    labels = by_face[polygons]
    corners = positions[triangles]
    areas = areas_of(corners)
    used = corners[areas > 0.0].reshape(-1, 3)
    low = used.min(axis=0)
    size = float((used.max(axis=0) - low).max()) / GRID
    shows = areas > 1e-6 * size ** 2          # spare parts drawn together show nothing
    pieces = pieces_of(positions, triangles, size * WELD)
    refused = None
    try:
        images = triangles_of(target)
    except Refused as error:
        images, refused = {}, str(error)
    points, shown, weights, owner, parts, shares = [], [], [], [], [], []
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
        shown.append(look_up(pixels_of(image)[..., :3], where).astype(float))
        weights.append((areas[chosen] / numpy.bincount(triangle))[triangle])
        owner.append(chosen[triangle])
        shares.append(share)
    patches = pairs = None
    if points:
        owner, points = numpy.concatenate(owner), numpy.concatenate(points)
        shown, shares = numpy.concatenate(shown), numpy.concatenate(shares)
        patches = gather(keys(points, labels[owner], low, size), lab(shown),
                         numpy.concatenate(weights), pieces[owner])
        pairs = neighbours(patches["cube"])
    return SimpleNamespace(
        meshes=meshes, target=target, by_face=by_face, corners=corners, polygons=polygons,
        labels=labels, areas=areas, low=low, size=size, shows=shows, refused=refused,
        images=images, parts=parts, points=points, shown=shown, owner=owner, shares=shares,
        patches=patches, pairs=pairs)


def find_regions(surface: SimpleNamespace, directions: list, parameters: SearchParameters,
                 seen: numpy.ndarray) -> tuple[list[dict], numpy.ndarray, dict]:
    """The regions, the region of every patch (-1 for none), and how much of each label has
    colours of the other. In each direction first those on the patches that are `seen`,
    compared with nothing else, then those on the rest; the largest first.

    Generated meshes have an inner wall right behind the outer one, in colours nobody chose:
    counted together it joined stains into one region with what is hidden, and made their
    colours look at home."""
    patches, regions, alike = surface.patches, [], {}
    region_of_patch = numpy.full(len(patches["key"]), -1)
    for lies_on, resembles in directions:
        own, other = LABELS.index(lies_on), LABELS.index(resembles)
        found, alike[resembles] = search(patches, surface.pairs, own, other, parameters,
                                         compared=seen)
        hidden, _ = search(patches, surface.pairs, own, other, parameters, wanted=~seen)
        for region in found + hidden:
            inside = region.pop("patches")
            region_of_patch[inside] = len(regions)
            held = numpy.isin(patches["number"], inside)
            cube = patches["cube"][inside]
            regions.append({
                **region, "colour": region["colour"].tolist(), "lies_on": lies_on,
                "patch_count": len(inside),
                "center": surface.points[held].mean(axis=0).tolist(),
                "bounds": [(surface.low + (cube.min(axis=0) - 1) * surface.size).tolist(),
                           (surface.low + cube.max(axis=0) * surface.size).tolist()],
                "faces": numpy.unique(surface.polygons[surface.owner[held]]).tolist()})
    return regions, region_of_patch, alike


def everyone_on(meshes: list, images, image_of=base_image) -> dict:
    """Per image of `images` the UV corners of every triangle, of any mesh, that uses it."""
    found: dict = {}
    for obj in meshes:
        try:
            using = triangles_of(obj, image_of)
        except Refused:
            continue     # what moves its texture is not worked out
        for image, parts in using.items():
            if image in images:
                found.setdefault(image, []).extend(uv for _, uv in parts)
    return {image: numpy.concatenate(uvs) for image, uvs in found.items()}


def main() -> None:
    parser = argparse.ArgumentParser()
    for name in ("--input", "--output", "--job"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    open_source(args.input)
    parameters = SearchParameters(**job["parameters"])
    surface = measure(job)
    areas, shows, labels = surface.areas, surface.shows, surface.labels
    result = {"object": surface.target.name, "face_count": len(surface.by_face),
              "cube": surface.size, "parameters": asdict(parameters),
              "area": float(areas[shows].sum()),
              "area_by_label": {name: float(areas[shows & (labels == index)].sum())
                                for index, name in enumerate(LABELS)},
              "measured_area": float(sum(areas[chosen].sum()
                                         for _, chosen, _ in surface.parts)),
              "refused": surface.refused, "regions": [], "alike": {}, "textures": [],
              "views": None, "seen_area": None}
    # With one of the two missing there is nothing to compare, and nothing to look for.
    if surface.patches is not None and all(
            (surface.patches["label"] == LABELS.index(name)).any()
            for name, _ in job["directions"]):
        patches, owner, out = surface.patches, surface.owner, Path(job["output_dir"])
        everyone = everyone_on(surface.meshes, surface.images)
        result["views"] = draw(job)
        seen = seen_in(out, result["views"], surface)
        result["seen_area"] = float(patches["area"][seen].sum())
        result["regions"], region_of_patch, result["alike"] = find_regions(
            surface, job["directions"], parameters, seen)
        flagged = region_of_patch >= 0
        if flagged.any():
            region_of = (patches["key"][flagged], region_of_patch[flagged])
            touched = numpy.zeros(len(areas), dtype=bool)
            touched[owner[flagged[patches["number"]]]] = True
            for number, (image, chosen, uv) in enumerate(surface.parts):
                if touched[chosen].any():
                    result["textures"].append(write_mask(
                        image, number, uv, surface.corners[chosen], labels[chosen],
                        touched[chosen], region_of, patches["key"], surface.low, surface.size,
                        everyone[image], out))
            look_at(out, result, surface, region_of_patch, seen)
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
