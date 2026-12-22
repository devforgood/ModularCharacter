"""Draw masks over the view renders with a local SAM 2 model.

Not run inside Blender and not part of the package: it needs PyTorch, the `sam2`
package and a checkpoint, none of which the repository holds or requires. It is
started by `modularcharacter segment` with the Python of an environment that has
them; see docs/SEGMENTATION.md.

    python sam2_masks.py --job job.json --result result.json

SAM 2 does not know what clothing is. It is told where to look, in one of two
ways: points and boxes given per view, or faces of the mesh that someone has
labelled (seeds), which are turned into points wherever a view shows them. Every
region asked for becomes one mask file `<view>_<label>_<n>.png`, with the
model's own estimate of the mask's quality as its confidence in `masks.json`.
Nothing leaves this machine.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy

MAX_POINTS = 4            # positive points per seeded region
MAX_NEGATIVE_POINTS = 4   # points on seeds of other labels, per region
MIN_REGION_PIXELS = 12    # seed pixels a region needs to be asked about


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def face_map(path: Path) -> numpy.ndarray:
    """The face each pixel shows, top row first as in the picture."""
    with gzip.open(path, "rb") as stream:
        return numpy.load(stream)[::-1]


def regions(chosen: numpy.ndarray) -> list[numpy.ndarray]:
    """Connected groups of chosen pixels (4-neighbours), as arrays of (row, column)."""
    remaining = {(int(row), int(column)) for row, column in numpy.argwhere(chosen)}
    found = []
    while remaining:
        stack = [remaining.pop()]
        group = []
        while stack:
            row, column = stack.pop()
            group.append((row, column))
            for near in ((row + 1, column), (row - 1, column), (row, column + 1),
                         (row, column - 1)):
                if near in remaining:
                    remaining.remove(near)
                    stack.append(near)
        found.append(numpy.array(group))
    return sorted(found, key=len, reverse=True)


def spread_points(pixels: numpy.ndarray, count: int) -> list[list[int]]:
    """Up to `count` of the pixels, far from one another, the first near the middle.
    Returned as [x, y] in picture coordinates."""
    if not len(pixels):
        return []
    middle = numpy.median(pixels, axis=0)
    picked = [int(numpy.argmin(((pixels - middle) ** 2).sum(axis=1)))]
    distance = ((pixels - pixels[picked[0]]) ** 2).sum(axis=1)
    while len(picked) < min(count, len(pixels)):
        following = int(numpy.argmax(distance))
        if distance[following] == 0:
            break
        picked.append(following)
        distance = numpy.minimum(distance, ((pixels - pixels[following]) ** 2).sum(axis=1))
    return [[int(pixels[index][1]), int(pixels[index][0])] for index in picked]


def prompts_from_seeds(ids: numpy.ndarray, seeds: dict[str, list[int]]) -> list[dict]:
    """One prompt per connected patch of seed faces a view shows."""
    shown = {label: numpy.isin(ids, numpy.array(faces, dtype=ids.dtype))
             for label, faces in seeds.items() if faces}
    prompts = []
    for label, here in shown.items():
        against = numpy.concatenate([
            numpy.argwhere(other) for name, other in shown.items() if name != label
        ] or [numpy.empty((0, 2), dtype=numpy.int64)])
        negative = spread_points(against, MAX_NEGATIVE_POINTS)
        for group in regions(here):
            if len(group) < MIN_REGION_PIXELS:
                continue
            prompts.append({
                "label": label, "source": "seeds", "seed_pixel_count": int(len(group)),
                "points": [[x, y, 1] for x, y in spread_points(group, MAX_POINTS)]
                + [[x, y, 0] for x, y in negative],
                "box": None})
    return prompts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    job = json.loads(args.job.read_text(encoding="utf-8"))

    import torch
    from PIL import Image
    import sam2
    from sam2.build_sam import build_sam2
    from sam2.sam2_image_predictor import SAM2ImagePredictor

    device = job.get("device") or "auto"
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    if device == "cuda" and not torch.cuda.is_available():
        raise SystemExit("CUDA was asked for and PyTorch cannot use it here.")
    checkpoint = Path(job["checkpoint"])
    started = time.perf_counter()
    predictor = SAM2ImagePredictor(build_sam2(job["config"], str(checkpoint), device=device))
    view_dir, out_dir, size = Path(job["view_dir"]), Path(job["output_dir"]), job["size"]
    out_dir.mkdir(parents=True, exist_ok=True)

    confidences, masks, skipped = {}, [], []
    for view in job["views"]:
        picture = numpy.array(Image.open(view_dir / f"{view}_color.png").convert("RGB"))
        if picture.shape[:2] != (size, size):
            raise SystemExit(f"The render of {view} is not {size}x{size}.")
        if job.get("seeds") is not None:
            prompts = prompts_from_seeds(face_map(view_dir / f"{view}_faces.npy.gz"),
                                         job["seeds"])
        else:
            prompts = [{**prompt, "source": "prompts"}
                       for prompt in job["prompts"].get(view, [])]
        if not prompts:
            skipped.append(view)
            continue
        with torch.inference_mode():
            predictor.set_image(picture)
            for number, prompt in enumerate(prompts):
                points = numpy.array([point[:2] for point in prompt["points"]],
                                     dtype=numpy.float32).reshape(-1, 2)
                kinds = numpy.array([point[2] for point in prompt["points"]], dtype=numpy.int32)
                box = (numpy.array(prompt["box"], dtype=numpy.float32)
                       if prompt.get("box") else None)
                # One point alone is ambiguous: let the model offer several and take its best.
                several = len(points) == 1 and box is None
                found, scores, _ = predictor.predict(
                    point_coords=points if len(points) else None,
                    point_labels=kinds if len(points) else None,
                    box=box, multimask_output=several)
                best = int(numpy.argmax(scores))
                mask = found[best] > 0
                name = f"{view}_{prompt['label']}_{number:02d}.png"
                Image.fromarray((mask * 255).astype(numpy.uint8), mode="L").save(out_dir / name)
                confidences[name] = round(float(min(1.0, max(0.0, scores[best]))), 4)
                masks.append({"file": name, "view": view, "label": prompt["label"],
                              "source": prompt["source"], "points": prompt["points"],
                              "box": prompt.get("box"),
                              "seed_pixel_count": prompt.get("seed_pixel_count"),
                              "score": confidences[name], "pixel_count": int(mask.sum())})
    (out_dir / "masks.json").write_text(json.dumps(confidences, indent=2), encoding="utf-8")
    args.result.write_text(json.dumps({
        "adapter": "sam2", "config": job["config"],
        "checkpoint": {"file_name": checkpoint.name, "sha256": sha256_file(checkpoint),
                       "size_bytes": checkpoint.stat().st_size},
        "versions": {"python": sys.version.split()[0], "torch": torch.__version__,
                     "sam2": getattr(sam2, "__version__", None), "numpy": numpy.__version__},
        "device": device,
        "device_name": torch.cuda.get_device_name(0) if device == "cuda" else None,
        "seconds": round(time.perf_counter() - started, 2),
        "views_without_prompts": skipped, "masks": masks,
    }), encoding="utf-8")
    print(f"SAM 2 masks: {len(masks)} in {out_dir}")


if __name__ == "__main__":
    main()
