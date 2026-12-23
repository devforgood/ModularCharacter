"""Fill regions found by blender_texture_contamination.py with clean surface from beside
them, or with what blender_contamination_paint.py had painted, in a copy of the asset, and
check the copy.

Run inside Blender (src/modularcharacter/contamination_repair_run.py does that). Action
"repair" reads the asset, finds the regions again, writes each changed texture as a new
PNG and a .blend that uses them. Action "check", in a Blender of its own: opens the copy,
compares everything else with the asset, untouched texels bit by bit, searches it again
and draws it beside the pictures of the inspection. The asset's file is only read.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

import bpy
import numpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_face_apply import (  # noqa: E402
    MAX_SHARED, Refused, can_be_written, rest_digest, triangles_of, with_layer, write_copy,
)
from blender_face_patch import read as read_picture_file  # noqa: E402
from blender_material import save_png  # noqa: E402
from blender_segment import read_picture, render_views, view_axes  # noqa: E402
from blender_texture_contamination import (  # noqa: E402
    everyone_on, find_regions, measure, open_source, seen_in,
)

from modularcharacter.adapters.blender.face_material import (  # noqa: E402
    driver_of, images_behind, pixels_of, principled,
)
from modularcharacter.adapters.blender.face_project import (  # noqa: E402
    PADDING, TEXEL_MEAN, TILE, cells, grown, near_change, pad, sample,
)
from modularcharacter.adapters.blender.keep import (  # noqa: E402
    CannotCheck, differences, snapshot,
)
from modularcharacter.adapters.blender.region_views import (  # noqa: E402
    crop_with_outline, patches_shown, places,
)
from modularcharacter.adapters.blender.surface_clone import (  # noqa: E402
    CloneParameters, find_donor, lands, next_to, out_of_place, spread, spread_from_rim, with_edge,
)
from modularcharacter.adapters.blender.surface_paint import (  # noqa: E402
    Closeup, PaintParameters, draw_near, look_at, prefilled,
)
from modularcharacter.adapters.blender.surface_patches import (  # noqa: E402
    SearchParameters, keys, lab, settled,
)
from modularcharacter.adapters.blender.texture_measures import smooth  # noqa: E402
from modularcharacter.core.segmentation.labels import LABELS  # noqa: E402
from modularcharacter.core.texture_contamination import NO_DONOR  # noqa: E402

SCALARS = ("Roughness", "Metallic")
SCALAR_STEP = 0.1        # from 0 to 1: a map that differs less is as it should be there
SAME_REGION = 0.1        # of a region's patches found again: it is still there


def image_digests() -> dict[str, str]:
    """A hash of the pixels of every image a material uses."""
    used = {node.image for material in bpy.data.materials if material.node_tree
            for node in material.node_tree.nodes if node.type == "TEX_IMAGE" and node.image}
    return {image.name: hashlib.sha256(numpy.round(pixels_of(image) * 255.0).astype(
        numpy.uint8).tobytes()).hexdigest() for image in used if image.size[0]}


class Layer:
    """One thing the materials read from images by the object's UVs: the base colour, or a
    scalar such as roughness from one channel. `value` looks it up at places on triangles."""

    def __init__(self, count: int, parts: list, channels: dict) -> None:
        self.parts, self.channels = parts, channels
        self.image_of = numpy.full(count, -1)
        self.uv = numpy.zeros((count, 3, 2))
        for number, (_, chosen, uv) in enumerate(parts):
            self.image_of[chosen], self.uv[chosen] = number, uv
        self.pixels = [pixels_of(image) for image, _, _ in parts]

    def value(self, triangles: numpy.ndarray, shares: numpy.ndarray) -> numpy.ndarray:
        """Not a number where a triangle's material has no such image."""
        found = None
        for number, (image, _, _) in enumerate(self.parts):
            here = self.image_of[triangles] == number
            pixels = self.pixels[number][..., self.channels[image]]
            if found is None:
                found = numpy.full((len(triangles), pixels.shape[2]), numpy.nan)
            if here.any():
                uv = numpy.einsum("ij,ijk->ik", shares[here], self.uv[triangles[here]]) % 1.0
                found[here] = sample(pixels, uv[:, 0] * pixels.shape[1],
                                     uv[:, 1] * pixels.shape[0])
        return found


def scalar_layer(surface: SimpleNamespace, name: str, everyone: dict) -> Layer | None:
    """The layer of a scalar input, where one channel of one image drives it. Adds to
    `everyone` the triangles that use its images."""
    channels: dict = {}

    def image_of(material):
        shader = principled(material)
        found = driver_of(shader.inputs[name]) if shader else None
        if found is None:
            return None
        node, output = found
        wanted = ([("Red", "Green", "Blue", "Alpha").index(output)] if output != "Color"
                  else [0, 1, 2])
        if channels.setdefault(node.image, wanted) != wanted:
            raise Refused(f"{node.image.name} gives {name} from several of its channels.")
        return with_layer(material, node)
    parts = []
    for image, found in triangles_of(surface.target, image_of).items():
        chosen, uv = (numpy.concatenate([part[side] for part in found]) for side in (0, 1))
        kept = surface.shows[chosen]
        parts.append((image, chosen[kept], uv[kept]))
    if not parts:
        return None
    for image, uv in everyone_on(surface.meshes, channels, image_of).items():
        everyone[image] = numpy.concatenate([everyone[image], uv]) if (
            image in everyone and image not in surface.images) else everyone.get(image, uv)
    return Layer(len(surface.areas), parts, channels)


class CleanSurface:
    """The triangles of one label, to find the nearest place on. In cubes of the grid."""

    def __init__(self, surface: SimpleNamespace, label: int, dirty: numpy.ndarray) -> None:
        self.surface, self.label = surface, label
        on_image = numpy.zeros(len(surface.areas), dtype=bool)
        for _, chosen, _ in surface.parts:
            on_image[chosen] = True
        self.triangles = numpy.nonzero(on_image & (surface.labels == label))[0]
        self.corners = (surface.corners[self.triangles] - surface.low) / surface.size
        self.tree = BVHTree.FromPolygons(
            self.corners.reshape(-1, 3).tolist(),
            numpy.arange(len(self.triangles) * 3).reshape(-1, 3).tolist(), all_triangles=True)
        self.keys, self.dirty = surface.patches["key"], dirty

    def patch_at(self, points: numpy.ndarray) -> numpy.ndarray:
        """The patch each place lies in, -1 where no colour was measured."""
        low, size = self.surface.low, self.surface.size
        points = points * size + low
        key = settled(points, keys(points, numpy.full(len(points), self.label), low, size),
                      self.keys, low, size)
        place = numpy.minimum(numpy.searchsorted(self.keys, key), len(self.keys) - 1)
        return numpy.where(self.keys[place] == key, place, -1)

    def nearest(self, points: numpy.ndarray) -> tuple:
        """Hits (x, y, z, triangle), distances, normals, and whether the place is clean."""
        hits, normals = numpy.zeros((len(points), 4)), numpy.zeros((len(points), 3))
        away = numpy.full(len(points), numpy.inf)
        for index, point in enumerate(points.tolist()):
            place, normal, triangle, distance = self.tree.find_nearest(point)
            if place is not None:
                hits[index], normals[index] = (*place, triangle), normal
                away[index] = distance
        patch = self.patch_at(hits[:, :3])
        return hits, away, normals, (patch >= 0) & ~self.dirty[patch]

    def on_triangles(self, hits: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
        """The triangles of the surface that were hit and the weights of their corners."""
        found = hits[:, 3].astype(int)
        first, second, third = (self.corners[found, corner] for corner in range(3))
        one, two, place = second - first, third - first, hits[:, :3] - first
        a, b, c = ((x * y).sum(axis=1) for x, y in ((one, one), (one, two), (two, two)))
        d, e = (place * one).sum(axis=1), (place * two).sum(axis=1)
        below = numpy.maximum(a * c - b * b, 1e-30)
        second, third = (c * d - b * e) / below, (a * e - b * d) / below
        shares = numpy.clip(numpy.stack([1.0 - second - third, second, third], axis=1), 0.0, 1.0)
        return self.triangles[found], shares / shares.sum(axis=1, keepdims=True)


def texels_of(surface: SimpleNamespace, layer: Layer, number: int, inside: numpy.ndarray,
              label: int) -> tuple:
    """The texels of one image that show the patches `inside`: rows, columns, their places
    in cubes, and the triangle of each. A triangle counts if a point or corner lies there."""
    image, chosen, uv = layer.parts[number]
    wanted = surface.patches["key"][inside]
    touched = numpy.zeros(len(surface.areas), dtype=bool)
    touched[surface.owner[inside[surface.patches["number"]]]] = True
    mine = surface.labels[chosen] == label
    corner_keys = keys(surface.corners[chosen].reshape(-1, 3), numpy.full(len(chosen) * 3, label),
                       surface.low, surface.size).reshape(-1, 3)
    mine &= touched[chosen] | numpy.isin(corner_keys, wanted).any(axis=1)
    width, height = image.size
    found = []
    for index in numpy.nonzero(mine)[0]:
        cell = cells(uv[index] * (width, height), width, height)
        if cell is None:
            continue
        rows, columns, share = cell
        points = share @ surface.corners[chosen[index]]
        key = keys(points, numpy.full(len(points), label), surface.low, surface.size)
        there = numpy.isin(settled(points, key, surface.patches["key"], surface.low,
                                   surface.size), wanted)
        if there.any():
            found.append((rows[there], columns[there],
                          (points[there] - surface.low) / surface.size,
                          numpy.full(int(there.sum()), chosen[index])))
    if not found:
        return None
    return tuple(numpy.concatenate(values) for values in zip(*found, strict=True))


def uses_near(everyone: numpy.ndarray, reached: numpy.ndarray) -> numpy.ndarray:
    """How many triangles show each texel, at and around those reached."""
    height, width = reached.shape
    marked = numpy.zeros((-(-height // TILE), -(-width // TILE)), dtype=bool)
    rows, columns = numpy.nonzero(grown(reached, PADDING))
    marked[rows // TILE, columns // TILE] = True
    uses = numpy.zeros(reached.shape, dtype=numpy.int32)
    texels = everyone * (width, height)
    for triangle in texels[near_change(texels, marked)]:
        found = cells(triangle, width, height)
        if found is not None:
            numpy.add.at(uses, found[:2], 1)
    return uses


class Copies:
    """The textures as they are being changed, and which texels are."""

    def __init__(self) -> None:
        self.old: dict = {}
        self.new: dict = {}
        self.changed: dict = {}

    def write(self, image, channels: list, reached: numpy.ndarray, values: numpy.ndarray,
              uses: numpy.ndarray) -> int:
        """Puts `values` where `reached`, and past the edges of the islands. Returns the
        number of texels there."""
        if image not in self.new:
            can_be_written(image)
            self.old[image] = pixels_of(image)
            self.new[image] = self.old[image].copy()
            self.changed[image] = numpy.zeros(reached.shape, dtype=bool)
        known = pad(values, reached, uses == 0)
        part = self.new[image][known]
        part[:, channels] = numpy.clip(values[known], 0.0, 1.0)
        self.new[image][known] = part
        self.changed[image] |= known
        return int((known & ~reached).sum())


def patch_means(surface: SimpleNamespace, values: numpy.ndarray) -> numpy.ndarray:
    """The mean over each patch of what its points have, leaving out what is no number."""
    number, count = surface.patches["number"], len(surface.patches["key"])
    known = numpy.isfinite(values).all(axis=1)
    held = numpy.bincount(number[known], minlength=count)
    with numpy.errstate(invalid="ignore"):
        return numpy.stack([numpy.bincount(number[known], values[known, axis], count) / held
                            for axis in range(values.shape[1])], axis=1)


class FromSurface:
    """What a region is filled with: the clean surface at the donor's place."""

    def __init__(self, clean: CleanSurface, donor, layer: Layer, means: numpy.ndarray,
                 parameters: CloneParameters) -> None:
        self.clean, self.donor, self.layer = clean, donor, layer
        self.means, self.parameters = means, parameters

    def beside(self, middles: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
        """The mean over the patch that comes to lie at each place, and whether one does."""
        hits, away, _, good = self.clean.nearest(self.donor.carry(middles))
        return self.means[self.clean.patch_at(hits[:, :3])], good & (away <= self.donor.far)

    def at(self, points: numpy.ndarray, normals: numpy.ndarray, texel: float) -> tuple:
        """What comes to lie at each place, and whether something does."""
        hits, away, facing, good = self.clean.nearest(self.donor.carry(points))
        good = lands(facing, away, good, normals @ self.donor.turn.T, self.donor.far,
                     self.parameters)
        return self.layer.value(*self.clean.on_triangles(hits)), good


class FromPainting:
    """What a region is filled with: a picture painted over its close-up."""

    def __init__(self, closeup: Closeup, painted: numpy.ndarray) -> None:
        self.closeup, self.painted = closeup, painted
        self.scale = closeup.camera.size / closeup.camera.width      # pixels to a cube

    def blurred(self, pixels: float) -> numpy.ndarray:
        """Averaged over what a patch or texel of this size covers."""
        if TEXEL_MEAN * pixels < 0.3:
            return self.painted
        return numpy.stack([smooth(self.painted[..., index], TEXEL_MEAN * pixels)
                            for index in range(3)], axis=2)

    def beside(self, middles: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
        x, y, good = self.closeup.find(middles)
        return sample(self.blurred(self.scale), x, y), good

    def at(self, points: numpy.ndarray, normals: numpy.ndarray, texel: float) -> tuple:
        x, y, good = self.closeup.find(points, normals)
        return sample(self.blurred(self.scale * texel), x, y), good


class FromRim:
    """What a map of a painted region is filled with: a colour picture says nothing about
    roughness, so it gets what lies around it and no detail."""

    def __init__(self, channels: int) -> None:
        self.channels = channels

    def beside(self, middles: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
        return numpy.zeros((len(middles), self.channels)), numpy.ones(len(middles), dtype=bool)

    def at(self, points: numpy.ndarray, normals: numpy.ndarray, texel: float) -> tuple:
        return (numpy.zeros((len(points), self.channels)), numpy.zeros(len(points), dtype=bool))


def fill(work: SimpleNamespace, layer: Layer, means: numpy.ndarray, source, place: Place,
         copies: Copies) -> dict:
    """Write one layer of a region: what the source has, shifted so that it meets the rim.
    Raises Refused, before anything is written, when other places show the same texels."""
    surface, parameters, middles = work.surface, work.parameters, work.middles
    # What the rim has more than what the source puts beside it, patch by patch.
    beside = numpy.nonzero(place.rim)[0]
    there, good = source.beside(middles[beside])
    more = means[beside] - there
    kept = good & numpy.isfinite(more).all(axis=1)
    whole = numpy.isfinite(means[beside]).all(axis=1)
    if kept.sum() < 4:
        raise Refused("What lies around it cannot be compared with the donor.")
    planned, texels, shared = [], 0, 0
    for number, (image, _, _) in enumerate(layer.parts):
        found = texels_of(surface, layer, number, place.inside, place.label)
        if found is None:
            continue
        rows, columns, points, triangles = found
        reached = numpy.zeros((image.size[1], image.size[0]), dtype=bool)
        reached[rows, columns] = True
        uses = uses_near(work.everyone[image], reached)
        shared += int((reached & (uses > 1)).sum())
        texels += int(reached.sum())
        planned.append((image, rows, columns, points, triangles, uses))
    if not texels:
        raise Refused("No texel shows it.")
    if shared > MAX_SHARED * texels:
        raise Refused(f"{shared / texels:.0%} of its texels show in another place too.")
    texel = (float(surface.patches["area"][place.inside].sum()) / texels) ** 0.5 / surface.size
    smoothed = padded = 0
    for image, rows, columns, points, triangles, uses in planned:
        own = uses[rows, columns] == 1       # the few that others show too stay as they are
        rows, columns, points, triangles = (values[own] for values in
                                            (rows, columns, points, triangles))
        if not len(rows):
            continue
        values, good = source.at(points, normals_of(surface.corners[triangles]), texel)
        values = values + spread_from_rim(points, middles[beside][kept], more[kept],
                                          parameters.soft)
        good = good & numpy.isfinite(values).all(axis=1)
        if not good.all():        # nothing to copy there: only the shade of the rim
            values[~good] = spread_from_rim(points[~good], middles[beside][whole],
                                            means[beside][whole], parameters.soft)
        smoothed += int((~good).sum())
        grid = numpy.zeros((*uses.shape, values.shape[1]), dtype=numpy.float32)
        reached = numpy.zeros(uses.shape, dtype=bool)
        grid[rows, columns], reached[rows, columns] = values, True
        padded += copies.write(image, layer.channels[image], reached, grid, uses)
    return {"images": [entry[0].name for entry in planned], "texels": texels,
            "shared_texels": shared, "padded_texels": padded,
            "without_detail": round(smoothed / texels, 4)}


def normals_of(corners: numpy.ndarray) -> numpy.ndarray:
    normals = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    return normals / numpy.maximum(numpy.linalg.norm(normals, axis=1, keepdims=True), 1e-30)


@dataclass(frozen=True)
class Place:
    """A region and what lies around it: which patches, and points spread over both."""
    label: int
    inside: numpy.ndarray
    rim: numpy.ndarray
    in_region: numpy.ndarray
    in_rim: numpy.ndarray


def found_again(job: dict, surface: SimpleNamespace) -> tuple[list[dict], numpy.ndarray, dict]:
    """The regions of a surface, with what the pictures of the inspection show of it taken
    as seen: the faces are the same in the asset and in its copy."""
    return find_regions(surface, job["directions"], SearchParameters(**job["parameters"]),
                        seen_in(Path(job["inspection"]), job["views"], surface))


def prepared(job: dict) -> SimpleNamespace:
    """The asset opened and measured, and the regions of its inspection found again. In
    cubes of the grid: `points` and `normals` of the points, `middles` of the patches."""
    open_source(Path(job["source"]))
    before, images_before = snapshot(), image_digests()
    parameters = CloneParameters()
    surface = measure(job)
    regions, region_of_patch, _ = found_again(job, surface)
    if [region["faces"] for region in regions] != job["expected_faces"]:
        raise Refused("The search finds other regions than the inspection did; inspect again.")
    patches = surface.patches
    held = numpy.bincount(patches["number"])
    points = (surface.points - surface.low) / surface.size
    middles = numpy.stack([numpy.bincount(patches["number"], points[:, axis]) / held
                           for axis in range(3)], axis=1)
    # Every region is left out as a donor, also those nobody repairs.
    grown_regions, dirty = [], numpy.zeros(len(held), dtype=bool)
    for number, region in enumerate(regions):
        own = patches["label"] == LABELS.index(region["lies_on"])
        inside = with_edge(region_of_patch == number, own, patches["colour"], surface.pairs,
                           parameters)
        grown_regions.append(inside)
        dirty |= inside
    return SimpleNamespace(
        surface=surface, regions=regions, region_of_patch=region_of_patch,
        grown_regions=grown_regions, dirty=dirty, points=points, middles=middles,
        normals=normals_of(surface.corners[surface.owner]), parameters=parameters,
        everyone=everyone_on(surface.meshes, surface.images),
        base=Layer(len(surface.areas), surface.parts,
                   {image: [0, 1, 2] for image, _, _ in surface.parts}),
        base_means=patch_means(surface, surface.shown),
        before=before, images_before=images_before)


def place_of(work: SimpleNamespace, number: int) -> Place:
    patches, parameters = work.surface.patches, work.parameters
    label, inside = LABELS.index(work.regions[number]["lies_on"]), work.grown_regions[number]
    own = patches["label"] == label
    rim = numpy.zeros(len(own), dtype=bool)
    for _ in range(parameters.rim_rounds):
        rim |= next_to(inside | rim, work.surface.pairs) & own & ~work.dirty
    if rim.sum() < 12:
        raise Refused("Too little clean surface lies around it.")
    in_region, in_rim = (numpy.nonzero(chosen[patches["number"]])[0] for chosen in (inside, rim))
    return Place(label, inside, rim, in_region[spread(len(in_region), parameters.samples)],
                 in_rim[spread(len(in_rim), parameters.samples)])


def donor_of(work: SimpleNamespace, place: Place, clean: CleanSurface):
    """A place to fill a region from, None when there is none."""
    patches, points, parameters = work.surface.patches, work.points, work.parameters
    center = points[place.in_region].mean(axis=0)
    reach = parameters.reach + 2.0 * float(
        numpy.linalg.norm(points[place.in_region] - center, axis=1).max())
    usable = (patches["label"] == place.label) & ~work.dirty & ~place.rim
    near = numpy.nonzero(usable[patches["number"]]
                         & (numpy.linalg.norm(points - center, axis=1) < reach))[0]
    near = near[spread(len(near), parameters.donors)]
    return find_donor(
        (points[place.in_region], work.normals[place.in_region]),
        (points[place.in_rim], work.normals[place.in_rim],
         patches["colour"][patches["number"][place.in_rim]]),
        (points[near], work.normals[near]), clean.nearest,
        lambda hits: patches["colour"][clean.patch_at(hits[:, :3])], parameters)


def closeup_of(work: SimpleNamespace, place: Place, size: int) -> tuple[Closeup, dict]:
    """The picture an image model paints a region in, without its stain: `picture`, and
    `mask`, the pixels it is to paint. Raises Refused when one picture cannot show it."""
    surface, settings = work.surface, PaintParameters()
    points, normals = work.points[place.in_region], work.normals[place.in_region]
    camera, radius = look_at(points, normals, size, settings)
    chosen = numpy.nonzero((work.base.image_of >= 0) & surface.shows)[0]
    own = numpy.zeros(len(surface.areas), dtype=bool)
    own[surface.owner[(place.inside | place.rim)[surface.patches["number"]]]] = True
    closeup = draw_near(camera, radius, (surface.corners[chosen] - surface.low) / surface.size,
                        own[chosen], settings)
    if closeup.find(points, normals)[2].mean() < settings.covered:
        raise Refused("No one picture shows it whole: it bends too far or lies in folds.")
    shown = closeup.triangle >= 0
    triangles = chosen[closeup.triangle[shown]]
    where = closeup.points() * surface.size + surface.low
    labels = surface.labels[triangles]
    known = surface.patches["key"]
    key = settled(where, keys(where, labels, surface.low, surface.size), known, surface.low,
                  surface.size)
    patch = numpy.minimum(numpy.searchsorted(known, key), len(known) - 1)
    there = known[patch] == key
    beside = numpy.nonzero(place.rim)[0]
    colours = work.base_means[beside]
    picture = prefilled(closeup, work.base.value(triangles, closeup.shares[shown]),
                        there & work.dirty[patch],
                        lambda dirty: spread_from_rim(dirty, work.middles[beside], colours,
                                                      work.parameters.soft),
                        numpy.median(colours, axis=0))
    mask = numpy.zeros((size, size), dtype=bool)
    mask[shown] = there & place.inside[patch]
    return closeup, {"picture": picture, "mask": mask}


def weigh_painting(work: SimpleNamespace, place: Place, source: FromPainting) -> dict:
    """How a painting fits what lies around the region, as a donor is judged."""
    patches = work.surface.patches
    beside = numpy.nonzero(place.rim)[0]
    there, good = source.beside(work.middles[beside])
    if good.sum() < 4:
        raise Refused("What lies around it cannot be seen in the picture.")
    around = patches["colour"][beside]
    apart = around[good] - lab(there[good])
    shade = numpy.median(apart, axis=0)
    values, seen = source.beside(work.points[place.in_region])
    return {"misfit": float(numpy.linalg.norm(apart - shade, axis=1).mean()),
            "shift": float(numpy.linalg.norm(shade)),
            "out_of_place": out_of_place(lab(values[seen]) + shade, around, work.parameters)}


def repair(job: dict) -> dict:
    work = prepared(job)
    surface, patches, parameters = work.surface, work.surface.patches, work.parameters
    layers, notes = {}, []
    for name in SCALARS:
        try:
            layer = scalar_layer(surface, name, work.everyone)
        except Refused as error:
            layer = None
            notes.append(f"{name} is not looked at: {error}")
        if layer is not None:
            layers[name] = (layer, patch_means(
                surface, layer.value(surface.owner, surface.shares)))
    clean, copies, done = {}, Copies(), []
    keep = {"known": patches["key"][work.region_of_patch >= 0]}
    for number in job["regions"]:
        inside = work.grown_regions[number]
        painting = job["paintings"].get(str(number))
        entry = {"id": number, "refused": None, "patches": int(inside.sum()),
                 "area": float(patches["area"][inside].sum()), "donor": None, "maps": [],
                 "method": "inpainting" if painting else "surface_clone", "fit": None}
        done.append(entry)
        try:
            place = place_of(work, number)
            if painting:
                painted = read_picture_file(painting["file"])
                closeup, _ = closeup_of(work, place, len(painted))
                if not numpy.allclose(closeup.camera.center, painting["center"], atol=1e-4):
                    raise Refused("Its close-up is not the one that was painted; paint it again.")
                source = FromPainting(closeup, painted)
                entry["fit"] = weigh_painting(work, place, source)
            else:
                if place.label not in clean:
                    clean[place.label] = CleanSurface(surface, place.label, work.dirty)
                donor = donor_of(work, place, clean[place.label])
                if donor is None:
                    raise Refused(NO_DONOR)
                entry["donor"] = {"center": (donor.place * surface.size + surface.low).tolist()}
                entry["fit"] = {"misfit": donor.misfit, "shift": donor.shift}
                source = FromSurface(clean[place.label], donor, work.base, work.base_means,
                                     parameters)
            entry["maps"].append({"input": "Base Color", "step": None, "repaired": True, **fill(
                work, work.base, work.base_means, source, place, copies)})
        except Refused as error:
            entry["refused"] = str(error)
            continue
        for name, (layer, means) in layers.items():
            here = means[work.region_of_patch == number].mean(axis=1)
            around = means[place.rim].mean(axis=1)
            here, around = here[numpy.isfinite(here)], around[numpy.isfinite(around)]
            if not len(here) or not len(around):
                continue
            step = float(abs(numpy.median(here) - numpy.median(around)))
            one = {"input": name, "step": step, "repaired": False}
            entry["maps"].append(one)
            if step > SCALAR_STEP:
                try:
                    one.update(repaired=True, **fill(
                        work, layer, means, FromRim(means.shape[1]) if painting else
                        FromSurface(clean[place.label], donor, layer, means, parameters),
                        place, copies))
                except Refused as error:
                    one.update(repaired=False, reason=str(error))
        keep[str(number)] = patches["key"][inside]
        keep[f"rim{number}"] = patches["key"][place.rim]
        keep[f"core{number}"] = patches["key"][work.region_of_patch == number]
    out, textures = Path(job["output_dir"]), []
    for number, image in enumerate(copies.new):
        name, changed = f"texture_{number}.png", copies.changed[image]
        made = write_copy(image, copies.new[image], out / name)
        for material in bpy.data.materials:
            for node in material.node_tree.nodes if material.node_tree else ():
                if node.type == "TEX_IMAGE" and node.image == image:
                    node.image = made
        numpy.savez_compressed(out / f"texture_{number}_changed.npz", changed=changed)
        textures.append({
            "image": image.name, "new_image": made.name, "file": name,
            "size": list(image.size), "channels": image.channels,
            "colorspace": image.colorspace_settings.name, "changed_texels": int(changed.sum()),
            "rest_sha256": rest_digest(copies.old[image], changed)})
    normal = sorted({node.image.name for slot in surface.target.material_slots
                     if principled(slot.material)
                     for node, _ in images_behind(principled(slot.material).inputs["Normal"])})
    if textures:
        numpy.savez_compressed(out / "patches.npz", **keep)
        bpy.ops.wm.save_as_mainfile(filepath=job["blend"], compress=True, copy=True)
    return {"status": "completed", "regions": done, "textures": textures, "notes": notes,
            "normal_maps": normal, "before": work.before, "images_before": work.images_before,
            "parameters": asdict(parameters)}


def check(job: dict) -> dict:
    bpy.ops.wm.open_mainfile(filepath=job["blend"])
    out, problems = Path(job["output_dir"]), []
    found, images = differences(job["before"], snapshot()), image_digests()
    replaced = {texture["image"] for texture in job["textures"]}
    expected = {name: digest for name, digest in job["images_before"].items()
                if name not in replaced}
    made = {texture["new_image"] for texture in job["textures"]}
    problems += [f"{name} is not as it was" for name in sorted(expected.keys() | images.keys())
                 if name not in made and expected.get(name) != images.get(name)]
    for texture in job["textures"]:
        image = bpy.data.images.get(texture["new_image"])
        if image is None or texture["new_image"] not in images or image.packed_file is None \
                or list(image.size) != texture["size"] \
                or image.colorspace_settings.name != texture["colorspace"] \
                or image.channels != texture["channels"]:
            problems.append(f"{texture['new_image']} is not in the copy as it was written")
            continue
        changed = numpy.load(out / texture["file"].replace(".png", "_changed.npz"))["changed"]
        if rest_digest(pixels_of(image), changed) != texture["rest_sha256"]:
            problems.append(f"{texture['new_image']} differs where nothing was repaired")
    if found or problems:
        return {"changed_beside_textures": found, "texture_problems": problems}
    surface = measure(job)
    regions, region_of_patch, _ = found_again(job, surface)
    patches, pairs = surface.patches, surface.pairs
    keep = numpy.load(out / "patches.npz")
    known = region_of_patch >= 0
    measured, wanted = [], {}
    for number in job["regions"]:
        inside, rim, core = (numpy.isin(patches["key"], keep[name])
                             for name in (str(number), f"rim{number}", f"core{number}"))
        colours = patches["colour"]

        def step(first, second, colours=colours):
            chosen = pairs[(first[pairs[:, 0]] & second[pairs[:, 1]])
                           | (second[pairs[:, 0]] & first[pairs[:, 1]])]
            return (float(numpy.linalg.norm(colours[chosen[:, 0]] - colours[chosen[:, 1]],
                                            axis=1).mean()) if len(chosen) >= 8 else None)
        around, across = step(rim, rim), step(inside, rim)
        fine = [float(numpy.median(patches["fine"][one])) if one.any() else None
                for one in (inside, rim)]
        measured.append({
            "id": number, "still_found": bool((known & core).sum() > SAME_REGION * core.sum()),
            # In steps of the material itself, of which one of L*a*b* is hardly seen.
            "seam": None if None in (around, across) else across / max(around, 1.0),
            "detail": None if None in fine else max(fine[0], 0.2) / max(fine[1], 0.2)})
        wanted[number] = keep[f"core{number}"]
    before = numpy.isin(patches["key"], keep["known"])
    result = {"changed_beside_textures": [], "texture_problems": [], "regions": measured,
              "new_regions": sum(not before[region_of_patch == index].any()
                                 for index in range(len(regions)))}
    draw(job, surface, wanted, result)
    return result


def draw(job: dict, surface: SimpleNamespace, wanted: dict, result: dict) -> None:
    """The copy from the views of the inspection's pictures, and each region before, before
    with a line around it, and after."""
    views, out = job["views"], Path(job["output_dir"])
    needed = sorted({view for view in job["best_view"].values() if view})
    for entry in result["regions"]:
        entry["picture"] = None
    if not needed:
        return
    directions = {view["name"]: view["direction"] for view in views["views"]}
    drawn = render_views({
        "object": job["object"], "directions": [[name, directions[name]] for name in needed],
        "size": views["size"], "samples": views["samples"], "opaque": "everything",
        "albedo": True, "output_dir": str(out / "views"),
        "frame": {"center": views["center"], "size": views["ortho_scale"]}})
    for view in drawn["views"]:
        name = view["name"]
        with gzip.open(out / "views" / view["files"]["faces"]) as stream:
            ids = numpy.load(stream)
        with gzip.open(out / "views" / view["files"]["depth"]) as stream:
            depth = numpy.load(stream)
        old, new = (read_picture(folder / "views" / f"{name}_albedo.png", views["size"])
                    for folder in (Path(job["inspection"]), out))
        _, toward, right, up = view_axes(view["direction"])
        points = places(depth, right, up, toward, drawn["center"], drawn["ortho_scale"])
        for entry in result["regions"]:
            if job["best_view"].get(str(entry["id"])) != name:
                continue
            inside = patches_shown(ids, points, surface.by_face, wanted[entry["id"]],
                                   surface.low, surface.size) >= 0
            if not inside.any():
                continue
            sheet = crop_with_outline(inside, old, new)
            file = f"repair_{entry['id']:03d}.png"
            pixels = numpy.ones((*sheet.shape[:2], 4), dtype=numpy.float32)
            pixels[..., :3] = sheet
            save_png(file, pixels, out / file)
            entry["picture"] = {"file": file, "view": name}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="not read: the job names the files")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    try:
        result = {"repair": repair, "check": check}[job["action"]](job)
    except (Refused, CannotCheck) as error:
        result = {"status": "refused", "reason": str(error)}
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
