"""Draw the masks a perfect or a careless segmenter would give for rendered views.

Usage: blender --background --python make_view_masks.py -- <views dir> <labels.json>
       <out dir> [--noise N] [--only view,view] [--lie view] [--size N]

For each view, reads the face map `segment --render-views` wrote and paints, per
label other than body, the pixels whose face has that label. `--noise N` moves
the mask's edge by flipping N-pixel blocks along it at random; `--lie VIEW` paints
that view's clothing mask over the body instead; `--size` writes pictures of
another size.
"""
from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

import bpy
import numpy


def save(path: Path, inside: numpy.ndarray) -> None:
    height, width = inside.shape
    image = bpy.data.images.new(path.stem, width=width, height=height, alpha=True)
    pixels = numpy.zeros((height, width, 4), dtype=numpy.float32)
    pixels[:, :, 3] = 1.0
    pixels[inside, :3] = 1.0
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("views", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--noise", type=int, default=0)
    parser.add_argument("--only", default="")
    parser.add_argument("--lie", default="")
    parser.add_argument("--size", type=int)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    labels = numpy.array(json.loads(args.labels.read_text(encoding="utf-8"))["labels"])
    args.output.mkdir(parents=True, exist_ok=True)
    rng = numpy.random.default_rng(5)
    wanted = set(filter(None, args.only.split(",")))
    for path in sorted(args.views.glob("*_faces.npy.gz")):
        view = path.name[:-len("_faces.npy.gz")]
        if wanted and view not in wanted:
            continue
        with gzip.open(path, "rb") as stream:
            ids = numpy.load(stream)
        seen = ids >= 0
        of_pixel = numpy.where(seen, labels[numpy.clip(ids, 0, None)], "")
        for label in ("clothing", "accessory"):
            inside = of_pixel == label
            if label == "clothing" and view == args.lie:
                inside = of_pixel == "body"
            if args.noise and label == "clothing":
                block = args.noise
                edge = inside ^ numpy.roll(inside, block, axis=0)
                for y, x in zip(*numpy.nonzero(edge), strict=True):
                    if rng.random() < 0.08:
                        inside[max(y - block, 0):y + block, max(x - block, 0):x + block] = \
                            rng.random() < 0.5
            if args.size:
                inside = numpy.zeros((args.size, args.size), dtype=bool)
            if inside.any() or label == "clothing":
                save(args.output / f"{view}_{label}.png", inside)
    print(f"Masks: {args.output}")


if __name__ == "__main__":
    main()
