"""Blender background-mode renders of a character file from the front, side and back.

Normally started by `python tools/render_views.py`; see docs/VALIDATION.md.

Each file is imported into an empty scene and drawn with the Workbench engine
and an orthographic camera fitted to its meshes, textures on and unlit. The pictures are for a person to compare stages by eye; nothing reads
them back. Rendering needs a display driver, which a headless server may lack.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import (  # noqa: E402
    import_asset,
    reset_to_empty_scene,
)

# name -> direction the camera looks from, for a character facing -Y with Z up
VIEWS = (("front", Vector((0.0, -1.0, 0.0))), ("side", Vector((1.0, 0.0, 0.0))),
         ("back", Vector((0.0, 1.0, 0.0))))


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def bounds_of(meshes) -> tuple[Vector, Vector]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []
    for obj in meshes:
        evaluated = obj.evaluated_get(depsgraph)
        points += [evaluated.matrix_world @ vertex.co for vertex in evaluated.data.vertices]
    low = Vector(min(point[axis] for point in points) for axis in range(3))
    high = Vector(max(point[axis] for point in points) for axis in range(3))
    return low, high


def marked_bounds(meshes, attribute: str):
    """Box around the vertices a review file marks as over the limit (pure red), or None."""
    points = []
    for obj in meshes:
        colours = obj.data.color_attributes.get(attribute)
        if colours is None or colours.domain != "POINT":
            continue
        flat = numpy.empty(len(obj.data.vertices) * 4, dtype=numpy.float32)
        colours.data.foreach_get("color", flat)
        flat = flat.reshape(-1, 4)
        for index in numpy.nonzero((flat[:, 1] < 0.01) & (flat[:, 2] < 0.01))[0]:
            points.append(obj.matrix_world @ obj.data.vertices[int(index)].co)
    if not points:
        return None
    return (Vector(min(point[axis] for point in points) for axis in range(3)),
            Vector(max(point[axis] for point in points) for axis in range(3)))


def plain_scene(scene, width: int, height: int) -> None:
    """Settings under which a picture depends on what is drawn and on nothing else."""
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.film_transparent = False
    scene.render.dither_intensity = 0.0  # keep the background one exact colour
    scene.world = scene.world or bpy.data.worlds.new("ReviewWorld")
    scene.world.use_nodes = False
    scene.world.color = (0.35, 0.35, 0.35)
    # A .blend brings the settings of its own scene. Nothing of them may change what is
    # drawn: a compositor made for another picture painted this one white.
    scene.render.use_compositing = scene.render.use_sequencer = False
    scene.render.use_border = scene.render.use_freestyle = False
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.view_settings.exposure, scene.view_settings.gamma = 0.0, 1.0
    scene.view_settings.use_curve_mapping = False
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"


def drawn(scene, path: Path) -> numpy.ndarray:
    """Draw the scene into a file and return its pixels (height, width, 4)."""
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    if not path.is_file():
        raise RuntimeError(f"Blender did not write {path.name}.")
    image = bpy.data.images.load(str(path))
    width, height = image.size
    pixels = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels.reshape(height, width, 4)


def save_picture(pixels: numpy.ndarray, path: Path) -> None:
    height, width = pixels.shape[:2]
    sheet = bpy.data.images.new("Sheet", width=width, height=height, alpha=True)
    sheet.pixels.foreach_set(pixels.ravel())
    sheet.filepath_raw = str(path)
    sheet.file_format = "PNG"
    sheet.save()
    bpy.data.images.remove(sheet)


def render_file(source: Path, stem: str, out_dir: Path, width: int, height: int,
                attribute: str | None = None) -> dict:
    if source.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(source))
    else:
        reset_to_empty_scene()
        import_asset(source)
    scene = bpy.context.scene
    meshes = [obj for obj in scene.objects if obj.type == "MESH" and obj.data.polygons]
    if not meshes:
        raise RuntimeError(f"{source.name} has no meshes to draw.")
    for obj in scene.objects:  # bones and helpers would hide the surface
        obj.hide_render = obj not in meshes
    low, high = bounds_of(meshes)
    center, size = (low + high) / 2, high - low
    distance = max(size) * 4 + 1.0

    camera_data = bpy.data.cameras.new("ReviewCamera")
    camera_data.type = "ORTHO"
    camera_data.clip_end = distance * 4
    camera = bpy.data.objects.new("ReviewCamera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    plain_scene(scene, width, height)
    scene.display.shading.light = "FLAT"  # the texture as stored, no lighting to read into
    coloured = [obj for obj in meshes
                if attribute and obj.data.color_attributes.get(attribute) is not None]
    for obj in coloured:
        obj.data.color_attributes.active_color = obj.data.color_attributes[attribute]
    scene.display.shading.color_type = "VERTEX" if coloured else "TEXTURE"
    if coloured:  # a mostly white mesh needs light to show its shape
        scene.display.shading.light = "STUDIO"
        scene.display.shading.show_cavity = True

    def draw(label: str, middle: Vector, extent: Vector) -> tuple[dict, list]:
        # One scale for all three views, so that they can be compared. ortho_scale spans
        # the longer side of the picture; fit the widest extent and the height with a margin.
        across = max(extent.x, extent.y)
        camera_data.ortho_scale = 1.08 * (
            max(across, extent.z * width / height) if width >= height
            else max(extent.z, across * height / width))
        names, shots = {}, []
        for name, direction in VIEWS:
            camera.location = middle + direction * distance
            camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
            path = out_dir / f"{label}_{name}.png"
            shots.append(drawn(scene, path))
            names[name] = path.name
        save_picture(numpy.concatenate(shots, axis=1), out_dir / f"{label}.png")
        return names, shots

    files, tiles = draw(stem, center, size)
    detail = None
    marked = marked_bounds(coloured, attribute) if coloured else None
    if marked is not None:  # a second sheet, close on what the file marks as over the limit
        near = max(max(marked[1] - marked[0]) * 1.5, max(size) * 0.08)
        detail_files, _ = draw(f"{stem}_detail", (marked[0] + marked[1]) / 2,
                               Vector((near, near, near * height / width)))
        detail = {"sheet": f"{stem}_detail.png", "views": detail_files,
                  "bounds": {"min": [round(v, 6) for v in marked[0]],
                             "max": [round(v, 6) for v in marked[1]]}}
    covered = [float((tile[:, :, :3] != tile[0, 0, :3]).any(axis=2).mean()) for tile in tiles]
    return {
        "source": str(source), "sheet": f"{stem}.png", "views": files,
        "color_attribute": attribute if coloured else None,
        "detail": detail,
        "meshes": sorted(obj.name for obj in meshes),
        "bounds": {"min": [round(v, 6) for v in low], "max": [round(v, 6) for v in high]},
        # Share of each picture that is not background: 0 means nothing was drawn.
        "coverage": {name: round(value, 4)
                     for (name, _), value in zip(VIEWS, covered, strict=True)},
    }


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    out_dir = Path(job["output_dir"])
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = [render_file(Path(entry["file"]), entry["stem"], out_dir,
                            job["width"], job["height"],
                            entry.get("color_attribute", job.get("color_attribute")))
                for entry in job["files"]]
    result = {"blender": {"version": bpy.app.version_string}, "files": rendered}
    args.result.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Rendered {len(rendered)} files from {len(VIEWS)} directions.")


if __name__ == "__main__":
    main()
