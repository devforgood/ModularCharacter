"""Blender background-mode pictures of a converted garment, for the person who reviews it.

Started by `python -m modularcharacter convert` after the garment was written and
measured; see docs/CONVERSION.md. Reads the review file of the conversion and the part
file the garment was made from, puts both on their skeletons through the same poses, and
writes one sheet per question. Nothing reads the pictures back and none decides anything.
Drawing needs a display driver, which a headless server may lack.
"""
from __future__ import annotations

import argparse
import colorsys
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "src"), str(Path(__file__).parent)]

from blender_render_views import (  # noqa: E402
    VIEWS,
    drawn,
    plain_scene,
    save_picture,
)
from modularcharacter.adapters.blender.posing import (  # noqa: E402
    bend,
    bends_of,
    edge_factors,
    edge_lengths,
    edges_of,
    planned_poses,
    rest_again,
    take_pose,
    world_positions,
)
from modularcharacter.adapters.blender.review import (  # noqa: E402
    review_object,
    vertex_factors,
)
from modularcharacter.adapters.blender.scene import load_part_file  # noqa: E402

FRONT, SIDE, BACK = (direction for _, direction in VIEWS)
ASLANT = Vector((0.45, -1.0, 0.3)).normalized()     # what stands out forwards shows too
MARGIN = 1.1


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def bounds(points: numpy.ndarray) -> tuple[numpy.ndarray, float]:
    """The middle of some points and the longest side of the box around them."""
    low, high = points.min(axis=0), points.max(axis=0)
    return (low + high) / 2, float((high - low).max())


class Drawing:
    """One camera and one scene in which only what is named is drawn."""

    def __init__(self, out: Path, width: int, height: int) -> None:
        self.out, self.width, self.height = out, width, height
        self.scene = bpy.context.scene
        plain_scene(self.scene, width, height)
        shading = self.scene.display.shading
        shading.light, shading.show_cavity = "STUDIO", True   # a spike shows by its shade
        self.camera = bpy.data.cameras.new("ReviewCamera")
        self.camera.type = "ORTHO"
        self.eye = bpy.data.objects.new("ReviewCamera", self.camera)
        self.scene.collection.objects.link(self.eye)
        self.scene.camera = self.eye

    def cell(self, objects, middle, extent: float, direction: Vector,
             coloured: bool = False) -> numpy.ndarray:
        """`objects` seen from `direction`, with `extent` around `middle` in the picture."""
        for obj in self.scene.objects:
            obj.hide_render = obj not in objects
        self.scene.display.shading.color_type = "VERTEX" if coloured else "TEXTURE"
        away = extent * 4 + 1.0
        self.camera.clip_end = away * 4
        self.camera.ortho_scale = MARGIN * extent * max(self.width, self.height) / min(
            self.width, self.height)
        self.eye.location = Vector(middle) + direction * away
        self.eye.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
        path = self.out / ".cell.png"
        try:
            return drawn(self.scene, path)
        finally:
            path.unlink(missing_ok=True)

    def nothing(self) -> numpy.ndarray:
        """A cell for a pose one of the skeletons cannot take."""
        return numpy.zeros((self.height, self.width, 4), dtype=numpy.float32)


def coloured_copy(name: str, obj, points: numpy.ndarray, colours: numpy.ndarray):
    """A copy of the faces of `obj` at world `points` that shows a colour per vertex."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([tuple(point) for point in points], [],
                     [tuple(polygon.vertices) for polygon in obj.data.polygons])
    mesh.update()
    attribute = mesh.color_attributes.new("shown", "FLOAT_COLOR", "POINT")
    attribute.data.foreach_set("color", numpy.asarray(colours, dtype=numpy.float32).ravel())
    mesh.color_attributes.active_color = attribute
    copy = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(copy)
    return copy


def strongest_bones(obj, armature) -> list[str | None]:
    """For each vertex the deform bone with the most weight, the first by name of equals."""
    deform = {bone.name for bone in armature.data.bones if bone.use_deform}
    names = {group.index: group.name for group in obj.vertex_groups if group.name in deform}
    return [min(((-g.weight, names[g.group]) for g in vertex.groups
                 if g.group in names and g.weight > 0), default=(0, None))[1]
            for vertex in obj.data.vertices]


def bone_colours(names: list[str]) -> dict[str, tuple]:
    """A colour for each bone, neighbours in the list far apart in hue."""
    return {name: (*colorsys.hsv_to_rgb((index * 0.61803) % 1.0, 0.55 + 0.4 * (index % 2),
                                        1.0 - 0.3 * (index % 3) / 2), 1.0)
            for index, name in enumerate(names)}


def three_views(drawing: Drawing, objects, points, coloured: bool = False) -> numpy.ndarray:
    middle, extent = bounds(points)
    return numpy.concatenate([drawing.cell(objects, middle, extent, direction, coloured)
                              for direction in (FRONT, SIDE, BACK)], axis=1)


def rows(cells: list[list[numpy.ndarray]]) -> numpy.ndarray:
    """One picture of several rows, the first on top. Pixels are stored from the bottom."""
    return numpy.concatenate([numpy.concatenate(row, axis=1) for row in reversed(cells)], axis=0)


def pose_sheet(drawing: Drawing, author, own, garment, body, armature) -> tuple | None:
    """For every compound pose the garment as its author made it, the converted one, and
    the converted one on the body, each filling its cell as the others do."""
    poses = planned_poses(armature)
    if poses["status"] != "measured":
        return None
    theirs = {pose["name"]: pose for pose in planned_poses(own).get("poses") or []}
    sizes = [bounds(world_positions(obj, evaluated=True))[1] for obj in (author, garment)]
    columns = []
    for pose in poses["poses"]:
        take_pose(armature, pose)
        now = bounds(world_positions(garment, evaluated=True))
        before = None
        if pose["name"] in theirs:
            take_pose(own, theirs[pose["name"]])
            before = bounds(world_positions(author, evaluated=True))
        # In shares of how large each is at rest, so that one scale fits both.
        share = max(now[1] / sizes[1], before[1] / sizes[0] if before else 0.0)
        column = [drawing.cell([author], before[0], share * sizes[0], ASLANT)
                  if before else drawing.nothing(),
                  drawing.cell([garment], now[0], share * sizes[1], ASLANT),
                  drawing.cell([garment, body], now[0], share * sizes[1], ASLANT)]
        columns.append(column)
        rest_again(armature)
        rest_again(own)
    names = ", ".join(pose["name"] for pose in poses["poses"])
    return rows([list(row) for row in zip(*columns, strict=True)]), names


def bend_sheet(drawing: Drawing, author, own, garment, armature, job: dict):
    """The bend the converted garment tears most in: the author's and the converted one,
    whole and close to where edges changed too much, coloured by the change."""
    shown = []
    theirs = [job["bend"]] if job["mapping"] is None else [
        bone for bone, other in job["mapping"].items() if other == job["bend"]]
    for obj, rig, labels in ((author, own, theirs), (garment, armature, [job["bend"]])):
        rest = world_positions(obj, evaluated=True)
        pairs = edges_of(obj)
        turns = bends_of(rig, [obj])
        turned = next((turns[label] for label in labels if label in turns), None) or [
            rig.pose.bones[label] for label in labels[:1] if label in rig.pose.bones]
        bend(rig, turned, job["bend_degrees"])
        bent = world_positions(obj, evaluated=True)
        rest_again(rig)
        factors = vertex_factors(pairs.tolist(), edge_factors(
            edge_lengths(rest, pairs), edge_lengths(bent, pairs)).tolist(), len(rest))
        copy = review_object(f"{obj.name}_bent", obj, bent.tolist(), factors, job["limit"])
        bpy.context.scene.collection.objects.link(copy)
        shown.append((copy, bent, numpy.array(factors), bounds(bent)))
    over = shown[1][2] > job["limit"]
    close = [bounds(points[over]) if over.any() else whole for _, points, _, whole in shown]
    share = max(1.5 * near[1] / whole[1] for near, (*_, whole) in zip(close, shown, strict=True))
    share = min(1.0, max(share, 0.2))
    return rows([
        [drawing.cell([copy], whole[0], whole[1], ASLANT, True) for copy, *_, whole in shown],
        [drawing.cell([copy], near[0], share * whole[1], ASLANT, True)
         for near, (copy, *_, whole) in zip(close, shown, strict=True)]])


def draw(job: dict) -> list[dict]:
    out = Path(job["output_dir"])
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=job["review"])
    garment, body = (bpy.data.objects[job[key]] for key in ("part_id", "body_part_id"))
    marks = bpy.data.objects["transfer_distance"]
    armature = next(obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE")
    added = load_part_file(Path(job["source"]))
    [author] = [obj for obj in added if obj.type == "MESH"]
    [own] = [obj for obj in added if obj.type == "ARMATURE"]
    for rig in (armature, own):
        rest_again(rig)
    drawing, sheets = Drawing(out, job["width"], job["height"]), []

    def keep(stem: str, picture: numpy.ndarray, shows: str) -> None:
        blank = bool((picture[:, :, :3] == picture[0, 0, :3]).all())
        path = out / f"{stem}.png"
        save_picture(picture, path)
        sheets.append({"file": path.name, "shows": shows, "blank": blank})

    at_rest = world_positions(garment, evaluated=True)
    keep("conversion_rest", three_views(drawing, [garment, body], at_rest),
         "The garment on the reference body, from the front, the side and the back.")

    colours = marks.data.color_attributes
    apart = world_positions(marks, evaluated=False)
    colours.active_color = colours["transfer_distance"]
    keep("conversion_distance", three_views(drawing, [marks], apart, True),
         "How far each vertex was from the body its weights were taken from: white near, "
         "yellow at the inner mark, red beyond the outer one.")
    flat = numpy.empty(len(marks.data.vertices) * 4, dtype=numpy.float32)
    colours["changes"].data.foreach_get("color", flat)
    if (flat < 0.99).any():
        colours.active_color = colours["changes"]
        keep("conversion_changes", three_views(drawing, [marks], apart, True),
             "What follows something else than the author's: red, the opposite side; "
             "magenta, a leg instead of an arm or the other way; yellow, a limb instead of "
             "the trunk or the other way; blue, a piece that followed one bone and bends now; "
             "green, a vertex of a bone the target does not have.")

    bones = [strongest_bones(author, own), strongest_bones(garment, armature)]
    if job["mapping"] is not None:      # a bone and the one that answers to it in one colour
        bones[0] = [job["mapping"].get(name) for name in bones[0]]
    palette = {None: (0.0, 0.0, 0.0, 1.0),
               **bone_colours(sorted({name for found in bones for name in found if name}))}
    cells = []
    for obj, found in zip((author, garment), bones, strict=True):
        points = world_positions(obj, evaluated=True)
        copy = coloured_copy(f"{obj.name}_bones", obj, points,
                             numpy.array([palette[name] for name in found]))
        middle, extent = bounds(points)
        cells += [drawing.cell([copy], middle, extent, direction, True)
                  for direction in (FRONT, BACK)]
    keep("conversion_bones", rows([cells]),
         "Coloured by the bone each vertex follows most, a bone in one colour throughout: "
         "with the author's weights, front and back, then with the transferred ones."
         + ("" if job["mapping"] is None else " A bone of the garment has the colour of the "
            "target's that answers to it, and black where none does."))

    if (posed := pose_sheet(drawing, author, own, garment, body, armature)) is not None:
        keep("conversion_poses", posed[0],
             f"The poses {posed[1]}, from left to right. Top: the garment as its author made "
             "it, on its own skeleton. Middle: the converted one. Bottom: on the body.")
    if job["bend"]:
        keep("conversion_bend", bend_sheet(drawing, author, own, garment, armature, job),
             f"{job['bend']} turned by {job['bend_degrees']:g} degrees, where the converted "
             "garment tears most. Left: with the author's weights; right: with the transferred "
             "ones" + ("" if job["mapping"] is None or job["bend"] in job["mapping"].values()
                       else " (no bone of the garment's skeleton answers to it, so nothing is "
                            "turned there)") + "; below, close. White: edges as long as at rest; red: changed too much.")
    return sheets


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    sheets = draw(job)
    args.result.write_text(json.dumps({"pictures": sheets}, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    print(f"Drew {len(sheets)} pictures.")


if __name__ == "__main__":
    main()
