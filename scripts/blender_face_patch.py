"""Cut what a repair job paints out of the close-up of a face, or put it back.

Run inside Blender for its NumPy and image files (src/modularcharacter/face_repair_run.py
does that); no asset is opened. Job "prepare": {"picture", "original", "faces", "regions", "groups",
"keep", "size", "grain", "image", "mask"}; writes the cut-out, grained where it is to be
painted, and its mask at the size the model paints. Job "composite": also {"painted", "result"}; lays the painting over the picture
through the mask, writes it, reads it back and checks that nothing outside the mask
changed, and measures what was painted. Job "sheet": {"rows", "result"}; pictures side by
side in one picture.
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

from modularcharacter.adapters.blender.face_material import pixels_of  # noqa: E402
from modularcharacter.adapters.blender.face_patch import (  # noqa: E402
    apart, covered, grained, hue, like_skin, paint_mask, put_back, resized, window,
)
from modularcharacter.adapters.blender.texture_measures import fine_within  # noqa: E402


def read(path: str) -> numpy.ndarray:
    image = bpy.data.images.load(path)
    image.colorspace_settings.name = "Non-Color"    # the numbers in the file, as they are
    if image.size[0] == 0:
        raise SystemExit(f"Not a readable image: {Path(path).name}")
    values = pixels_of(image)
    if image.channels == 4 and float(values[..., 3].min()) < 1.0:
        raise SystemExit(f"{Path(path).name} is transparent in places.")
    bpy.data.images.remove(image)
    return values[..., :3].astype(float)


def write(path: str, values: numpy.ndarray) -> None:
    height, width = values.shape[:2]
    image = bpy.data.images.new(Path(path).stem, width=width, height=height, alpha=False)
    image.colorspace_settings.name = "Non-Color"
    pixels = numpy.ones((height, width, 4), dtype=numpy.float32)
    pixels[..., :3] = values if values.ndim == 3 else values[..., None]
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def colour(picture: numpy.ndarray, mask: numpy.ndarray) -> list[int]:
    return [int(round(value * 255.0)) for value in numpy.median(picture[mask > 0.5], axis=0)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="not read: the job names the pictures")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    if job["action"] == "sheet":
        rows = [numpy.concatenate([read(path) for path in row], axis=1)
                for row in reversed(job["rows"])]     # rows run from the bottom
        write(job["result"], numpy.concatenate(rows, axis=0))
        args.output.write_text("{}", encoding="utf-8")
        return
    picture = read(job["picture"])
    with gzip.open(job["faces"], "rb") as stream:
        ids = numpy.load(stream)
    names = numpy.array([*("" if name == "unknown" else name for name in job["regions"]), "", ""])
    regions = names[ids]
    with_eyes = any(name.startswith("eye") for group in job["groups"] for name in group)
    hidden = [group for group in job["groups"] if with_eyes and covered(
        read(job["original"]), regions, group)]
    mask = paint_mask(regions, ids >= 0, [group for group in job["groups"]
                                          if group not in hidden], job["keep"])
    if job["keep"]:   # the skin: whatever else lies in its outline is not to be painted
        mask = numpy.where(like_skin(read(job["original"]), regions), mask, 0.0)
    result = {"covered": [group[0] for group in hidden], "painted_share": 0.0}
    if not mask.any():
        args.output.write_text(json.dumps(result), encoding="utf-8")
        return
    left, first, side = window(mask)
    result |= {"painted_share": round(float((mask > 0).mean()), 6),
              "window": {"left": left, "bottom": first, "side": side}}
    if job["action"] == "prepare":
        square = (slice(first, first + side), slice(left, left + side))
        small = resized(mask[square], job["size"])
        write(job["image"], grained(resized(picture[square], job["size"]), small, job["grain"]))
        write(job["mask"], small)
    else:
        painted = read(job["painted"])
        if painted.shape[0] != painted.shape[1]:
            raise SystemExit("The painted picture is not square.")
        write(job["result"], put_back(picture, painted, mask, (left, first, side)))
        stored = read(job["result"])
        change = numpy.abs(stored - picture).max(axis=2)
        result.update(
            painted_size=list(painted.shape[1::-1]),
            max_change_outside_mask=round(float(change[mask == 0.0].max()), 6),
            mean_change_inside_mask=round(float(change[mask > 0.0].mean()), 6),
            fine_before=fine_within(picture * 255.0, mask > 0.5),
            fine_after=fine_within(stored * 255.0, mask > 0.5),
            iris_hue_change=apart(*(hue(shown, numpy.isin(regions, (
                "iris_left", "iris_right")) & (mask > 0.5)) for shown in (picture, stored)))
            if with_eyes else None,
            colour_before=colour(picture, mask), colour_after=colour(stored, mask))
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
