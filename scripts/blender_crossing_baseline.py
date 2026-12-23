"""Blender background-mode measurement of where an asset's own parts cut into each other.

Run by `extract` and by `segment --separate` after the part files are written:

    blender --background --python scripts/blender_crossing_baseline.py -- \
        --job job.json --result result.json

The part files are read as `assemble` reads them and measured as `validate` measures
an assembly, so that the two can be compared: what the parts of one asset do to each
other before anything is assembled is the baseline of that asset.

When the parts were cut from a copy whose pose the pipeline converted, the job may
name the asset as it was given and that copy (`before`: `original`, `copy`). The
parts are then measured a second time with every vertex where the original has it,
which tells what the conversion added to a crossing from what the asset had. That
needs every vertex of every part to be a vertex of the copy; otherwise it is not
done, and the result says why.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.crossing import (  # noqa: E402
    Solid,
    measure_crossings,
    rest_positions,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    load_part_file,
    reset_to_empty_scene,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


# A part's vertex is the copy's when it is this close to it, as a share of the copy's
# height: file formats move a vertex by far less, and vertices are rarely this close.
SAME_VERTEX = 1e-4


class NotComparable(Exception):
    """Why the parts could not be measured as they were before the conversion."""


def meshes_of(path: Path) -> dict[str, numpy.ndarray]:
    """The rest positions of every mesh in a file, by object name."""
    reset_to_empty_scene()
    return {obj.name: rest_positions(obj) for obj in load_part_file(path)
            if obj.type == "MESH" and obj.data.polygons}


def positions_before(before: dict):
    """A function from a part's vertex positions to the positions the same vertices
    have in the asset as it was given. Leaves the scene empty."""
    original, copy = (meshes_of(Path(before[key])) for key in ("original", "copy"))
    reset_to_empty_scene()
    if {name: len(points) for name, points in original.items()} != {
            name: len(points) for name, points in copy.items()}:
        raise NotComparable("the converted copy does not have the meshes and vertices "
                            "of the asset as it was given")
    names = sorted(copy)
    here = numpy.concatenate([copy[name] for name in names])
    there = numpy.concatenate([original[name] for name in names])
    limit = SAME_VERTEX * float(here[:, 2].max() - here[:, 2].min())
    tree = KDTree(len(here))
    for index, point in enumerate(here):
        tree.insert(Vector(point), index)
    tree.balance()

    def moved(part_id: str, points: numpy.ndarray) -> numpy.ndarray:
        found = numpy.empty_like(points)
        for index, point in enumerate(points):
            near = [entry[1] for entry in tree.find_range(Vector(point), limit)]
            if not near:
                raise NotComparable(f"{part_id} has a vertex the converted copy does not "
                                    "have: it was changed after the conversion")
            places = there[near]
            if float(numpy.abs(places - places[0]).max()) > limit:
                raise NotComparable(f"{part_id} has a vertex where the converted copy has "
                                    "several that the asset as it was given has apart")
            found[index] = places[0]
        return found
    return moved


def as_before(solid: Solid, points: numpy.ndarray) -> Solid:
    """The same triangles with their corners elsewhere."""
    other = object.__new__(Solid)
    other.obj, other.triangles, other.points = solid.obj, solid.triangles, points
    other.tree = BVHTree.FromPolygons([Vector(point) for point in points],
                                      solid.triangles, all_triangles=True)
    return other


def compare_with_before(solids: list, earlier: list, found: list[dict]) -> None:
    """Add to every crossing what the same two parts did before the conversion, and
    how much of the crossing is on triangles that did not cross then."""
    then = {(pair["a"], pair["b"]): pair for pair in measure_crossings(earlier)[0]}
    by_name = {solid.obj.name: index for index, solid in enumerate(solids)}
    for pair in found:
        if not pair["face_pairs"]:
            continue
        first, second = by_name[pair["a"]], by_name[pair["b"]]
        was = then[(pair["a"], pair["b"])]
        pair["before_conversion"] = {"face_pairs": was["face_pairs"], **{
            side: {key: was[side][key] for key in ("faces", "area", "max_distance")}
            for side in ("in_a", "in_b") if side in was}}
        now_pairs = solids[first].tree.overlap(solids[second].tree)
        old_pairs = earlier[first].tree.overlap(earlier[second].tree)
        added = {}
        for side, column, solid in (("in_a", 0, solids[first]), ("in_b", 1, solids[second])):
            new = {entry[column] for entry in now_pairs} - {entry[column] for entry in old_pairs}
            areas = solid.areas()
            added[side] = {"faces": len(new),
                           "area": round(float(sum(areas[face] for face in new)), 6)}
        pair["added_by_conversion"] = added


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    before, moved = None, None
    if job.get("before"):
        try:
            moved = positions_before(job["before"])
            before = {"status": "measured", "reason": None}
        except (NotComparable, RuntimeError, OSError) as error:
            before = {"status": "not_measured", "reason": str(error)}
    reset_to_empty_scene()
    solids = []
    for part in job["parts"]:
        meshes = [obj for obj in load_part_file(Path(part["file"]))
                  if obj.type == "MESH" and obj.data.polygons]
        if len(meshes) != 1:
            raise RuntimeError(f"{part['part_id']}: expected one mesh in the part file, "
                               f"found {len(meshes)}.")
        meshes[0].name = part["part_id"]
        solids.append(Solid(meshes[0]))
    found, _ = measure_crossings(solids)
    if moved is not None:
        try:
            compare_with_before(
                solids, [as_before(solid, moved(solid.obj.name, solid.points))
                         for solid in solids], found)
        except NotComparable as error:
            before = {"status": "not_measured", "reason": str(error)}
    args.result.write_text(json.dumps({
        "blender": {"version": bpy.app.version_string},
        **({"before_conversion": before} if before else {}),
        "pair_count": len(found),
        "pairs": [pair for pair in found if pair["face_pairs"]],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Measured {len(found)} pairs of {len(solids)} parts.")


if __name__ == "__main__":
    main()
