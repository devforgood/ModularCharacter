"""Put a painting of a face into the textures of a copy of the asset, and check the copy.

Run inside Blender (src/modularcharacter/face_apply_run.py does that). Action "apply":
reads the asset, carries the difference between the close-up and its painting to the
texels that show it, writes each changed texture as a new PNG and a .blend that uses
them. Action "check", in a Blender of its own: opens the copy and compares everything
else with the asset, and the untouched texels bit by bit. Action "compare": how much of
the painting a new picture of the copy shows. The asset's file is only read.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_face_patch import read as read_picture  # noqa: E402
from blender_segment import world_triangles  # noqa: E402

from modularcharacter.adapters.blender.face_material import (  # noqa: E402
    images_behind, pixels_of, principled,
)
from modularcharacter.adapters.blender.face_project import (  # noqa: E402
    Camera, carry, enlarged,
)
from modularcharacter.adapters.blender.keep import (  # noqa: E402
    CannotCheck, differences, snapshot,
)
from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.adapters.blender.texture_measures import fine_within, smooth  # noqa: E402

MAX_TEXTURE = 8192
MAX_SHARED = 0.01     # of the texels to change, those another place shows too


class Refused(RuntimeError):
    """The painting cannot be put into this asset's textures; the message says why."""


def camera_of(view: dict) -> Camera:
    toward = Vector(view["direction"]).normalized()
    turn = (-toward).to_track_quat("-Z", "Y")
    return Camera(numpy.array(view["frame"]["center"], dtype=float),
                  numpy.array(turn @ Vector((1, 0, 0))), numpy.array(turn @ Vector((0, 1, 0))),
                  numpy.array(toward), float(view["frame"]["size"]), int(view["picture_size"]))


def base_image(material):
    """The image node that gives a material its colour, and the UV layer it reads: None
    for the active one. None when there is no such image."""
    shader = principled(material)
    if shader is None:
        return None
    behind = images_behind(shader.inputs["Base Color"])
    if len(behind) != 1 or behind[0][0].image.size[0] == 0:
        return None
    return with_layer(material, behind[0][0])


def with_layer(material, node):
    """An image node and the UV layer it reads: None for the active one."""
    link = node.inputs["Vector"].links[0] if node.inputs["Vector"].is_linked else None
    if link is not None and link.from_node.type != "UVMAP":
        raise Refused(f"{material.name}: its texture is moved by a {link.from_node.type} node.")
    return node, (link.from_node.uv_map or None) if link else None


def triangles_of(obj, image_of=base_image):
    """Per image: for each triangle its number and UV corners, by the object's materials.
    `image_of` gives a material's image node and UV layer."""
    mesh = obj.data
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles)
    loops, slots = numpy.empty(count * 3, dtype=int), numpy.empty(count, dtype=int)
    mesh.loop_triangles.foreach_get("loops", loops)
    mesh.loop_triangles.foreach_get("material_index", slots)
    found: dict = {}
    for slot, entry in enumerate(obj.material_slots):
        used = image_of(entry.material) if entry.material else None
        chosen = numpy.nonzero(slots == slot)[0]
        if used is None or not len(chosen):
            continue
        node, name = used
        layer = mesh.uv_layers.get(name) if name else next(
            (item for item in mesh.uv_layers if item.active_render), None)
        if layer is None:
            raise Refused(f"{obj.name}: {entry.material.name} has no UV layer to read.")
        flat = numpy.empty(len(mesh.loops) * 2)
        layer.data.foreach_get("uv", flat)
        corners = flat.reshape(-1, 2)[loops].reshape(-1, 3, 2)[chosen]
        found.setdefault(node.image, []).append((chosen, corners))
    return found


def rest_digest(pixels: numpy.ndarray, changed: numpy.ndarray) -> str:
    """Of the texels that were not to change, as the 8-bit numbers a file holds."""
    values = numpy.round(pixels * 255.0).astype(numpy.uint8)
    values[changed] = 0
    return hashlib.sha256(values.tobytes()).hexdigest()


def can_be_written(image) -> None:
    if image.is_float or image.depth > 32:
        raise Refused(f"{image.name} has more than 8 bits a channel; writing it back "
                      "would lose them.")
    if image.source == "TILED":
        raise Refused(f"{image.name} is a UDIM texture.")


def write_copy(image, pixels: numpy.ndarray, path: Path):
    """A new image with these pixels and the settings of `image`, as a PNG and packed."""
    height, width = pixels.shape[:2]
    made = bpy.data.images.new(f"{image.name}_repaired", width=width, height=height,
                               alpha=image.channels == 4)
    made.colorspace_settings.name = image.colorspace_settings.name
    made.alpha_mode = image.alpha_mode
    made.pixels.foreach_set(pixels.ravel())
    made.filepath_raw = str(path)
    made.file_format = "PNG"
    made.save()
    made.source = "FILE"
    made.reload()
    made.pack()
    return made


def apply(job: dict) -> dict:
    source = Path(job["source"])
    if source.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(source))
    else:
        load_source(source)
    before = snapshot()
    change = read_picture(job["painting"]) - read_picture(job["picture"])
    with gzip.open(job["depth"], "rb") as stream:
        depth = numpy.load(stream)
    camera = camera_of(job["view"])
    target = bpy.data.objects[job["object"]]
    positions, corners, _ = world_triangles(target)
    places = positions[corners]
    painted = triangles_of(target)
    everyone: dict = {}
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.polygons:
            continue
        points, triangles, _ = world_triangles(obj)
        sides = points[triangles]
        area = numpy.linalg.norm(numpy.cross(sides[:, 1] - sides[:, 0],
                                             sides[:, 2] - sides[:, 0]), axis=1)
        # Assets hide spare parts by drawing them together to a point: those show nothing.
        shows = area > 1e-12 * camera.width ** 2
        for image, parts in triangles_of(obj).items():
            everyone.setdefault(image, []).extend(uv[shows[chosen]] for chosen, uv in parts)
    out = Path(job["output_dir"])
    textures = []
    for number, (image, parts) in enumerate(painted.items()):
        width, height = (side * job["texture_scale"] for side in image.size)
        if max(width, height) > MAX_TEXTURE and job["texture_scale"] > 1:
            raise Refused(f"{image.name} would be {width} x {height}; {MAX_TEXTURE} is the most.")
        chosen = numpy.concatenate([part[0] for part in parts])
        size = numpy.array([width, height], dtype=float)
        carried = carry(change, depth, camera, places[chosen],
                        numpy.concatenate([part[1] for part in parts]) * size,
                        numpy.concatenate(everyone[image]) * size, (height, width))
        amount = int(carried["reached"].sum())
        if not amount:
            continue
        can_be_written(image)
        shared = float(carried["shared"].sum()) / amount
        if shared > MAX_SHARED:
            raise Refused(f"{shared:.0%} of the texels to change in {image.name} show in more "
                          "than one place, as on a mirrored face: the painting would appear "
                          "there too.")
        old = pixels_of(image)
        if job["texture_scale"] > 1:   # rounded as its file will be, to be compared later
            old = numpy.round(enlarged(old, job["texture_scale"]) * 255.0) / 255.0
            old = old.astype(numpy.float32)
        changed = carried["reached"] | carried["padded"]
        new = old.copy()
        wanted = old[changed][:, :3] + carried["add"][changed]
        new[changed, :3] = numpy.clip(wanted, 0.0, 1.0)
        name = f"texture_{number}.png"
        made = write_copy(image, new, out / name)
        for material in bpy.data.materials:
            shader = principled(material)
            if shader is None:
                continue
            for node, _ in images_behind(shader.inputs["Base Color"]):
                if node.image == image:
                    node.image = made
        numpy.savez_compressed(out / f"texture_{number}_changed.npz", changed=changed)
        textures.append({
            "image": image.name, "new_image": made.name, "file": name,
            "size": [width, height], "source_size": list(image.size), "channels": image.channels,
            "colorspace": image.colorspace_settings.name,
            "changed_texels": amount, "padded_texels": int(carried["padded"].sum()),
            "shared_ratio": round(shared, 6),
            "clipped_ratio": round(float(((wanted < 0) | (wanted > 1)).any(axis=1).mean()), 6),
            "pixels_per_texel": carried["pixels_per_texel"],
            "rest_sha256": rest_digest(old, changed)})
    if not textures:
        raise Refused("No texel of the face's texture shows the painted part.")
    bpy.ops.wm.save_as_mainfile(filepath=job["blend"], compress=True, copy=True)
    return {"status": "completed", "textures": textures, "before": before}


def check(job: dict) -> dict:
    bpy.ops.wm.open_mainfile(filepath=job["blend"])
    found = differences(job["before"], snapshot())
    touched = []
    for texture in job["textures"]:
        image = bpy.data.images.get(texture["new_image"])
        if image is None or list(image.size) != texture["size"] or image.packed_file is None \
                or image.colorspace_settings.name != texture["colorspace"] \
                or image.channels != texture["channels"]:
            touched.append(f"{texture['new_image']} is not in the copy as it was written")
            continue
        path = Path(job["output_dir"]) / texture["file"].replace(".png", "_changed.npz")
        changed = numpy.load(path)["changed"]
        if rest_digest(pixels_of(image), changed) != texture["rest_sha256"]:
            touched.append(f"{texture['new_image']} differs where nothing was painted")
        users = [node for material in bpy.data.materials if principled(material)
                 for node, _ in images_behind(principled(material).inputs["Base Color"])]
        if not any(node.image == image for node in users):
            touched.append(f"no material shows {texture['new_image']}")
        if any(node.image.name == texture["image"] for node in users):
            touched.append(f"a material still shows {texture['image']}")
    return {"changed_beside_textures": found, "texture_problems": touched}


def compare(job: dict) -> dict:
    before, wanted, shown = (read_picture(job[key]) for key in ("picture", "painting", "shown"))
    changed = (wanted != before).any(axis=2)
    # The painting as far as texels of this size can hold it; finer detail is judged apart.
    size = max(texture["pixels_per_texel"] for texture in job["textures"])

    def held(picture):
        return numpy.stack([smooth(picture[..., index], size) for index in range(3)], axis=2)
    before, wanted, shown = ({"fine": picture, "held": held(picture)}
                             for picture in (before, wanted, shown))

    def apart(first, second, where) -> float:
        return round(float(numpy.abs(first - second)[where].mean()) * 255.0, 4)
    asked, missing = (apart(first["held"], wanted["held"], changed)
                      for first in (before, shown))
    return {"asked": asked, "missing": missing,
            "shown_share": round(1.0 - missing / asked, 4) if asked else None,
            "beside": apart(shown["fine"], before["fine"], ~changed),
            "fine_before": fine_within(before["fine"] * 255.0, changed),
            "fine_painted": fine_within(wanted["fine"] * 255.0, changed),
            "fine_shown": fine_within(shown["fine"] * 255.0, changed)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="not read: the job names the files")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    try:
        result = {"apply": apply, "check": check, "compare": compare}[job["action"]](job)
    except (Refused, CannotCheck) as error:
        result = {"status": "refused", "reason": str(error)}
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
