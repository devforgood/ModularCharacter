"""Draw masks over the view renders with a local SAM 2 model.

Not run inside Blender and not part of the package: it needs PyTorch, the `sam2`
package and a checkpoint, none of which the repository holds or requires. It is
started by `modularcharacter segment` with the Python of an environment that has
them; see docs/SEGMENTATION.md.

    python sam2_masks.py --job job.json --result result.json

SAM 2 does not know what clothing is. It is told where to look, in one of three
ways: points and boxes given per view; faces of the mesh that someone has
labelled (seeds), which are turned into points wherever a view shows them; or
words ("boots", "gloves"), each standing for a label, which a local Grounding
DINO model turns into boxes (it needs the `transformers` package and a model
folder, read from disk only). Every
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

try:
    import numpy
except ImportError:   # the tests of the functions that only judge boxes run without it
    numpy = None

MAX_POINTS = 4            # positive points per seeded region
MAX_NEGATIVE_POINTS = 4   # points on seeds of other labels, per region
MIN_REGION_PIXELS = 12    # seed pixels a region needs to be asked about
DUPLICATE_OVERLAP = 0.7   # boxes of one phrase overlapping this much (IoU) are one thing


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


def overlap(first: list[float], second: list[float]) -> float:
    """Intersection over union of two boxes [x0, y0, x1, y1]."""
    width = min(first[2], second[2]) - max(first[0], second[0])
    height = min(first[3], second[3]) - max(first[1], second[1])
    if width <= 0 or height <= 0:
        return 0.0
    shared = width * height
    return shared / ((first[2] - first[0]) * (first[3] - first[1])
                     + (second[2] - second[0]) * (second[3] - second[1]) - shared)


def judge_detections(found: list[dict], phrases: dict[str, str], figure: list[int] | None,
                     max_fraction: float, rules: dict[str, dict] | None = None) -> list[dict]:
    """Decide which of the boxes a detector found are asked of SAM 2.

    `found` holds {phrase, score, box}; `figure` is the box around everything the
    view shows of the mesh. A box is dropped when its words are not one of the
    phrases asked for, when it shows nothing of the mesh, when it takes in most
    of the figure (a word that matched the whole character says nothing about a
    part of it), or when a better box of the same phrase covers the same place.
    Every box is returned, with `label` and `dropped` (a reason or None).

    `rules` holds what a person wrote for a phrase: `max_box`, the widest and
    tallest its box may be as shares of the figure's box; `zone`, where the middle
    of its box may lie between the figure's top (0) and bottom (1); `single`, that
    only its best box in the view is used. A phrase without rules is judged as before.
    """
    rules = rules or {}
    judged = []
    for item in sorted(found, key=lambda item: -item["score"]):
        box = item["box"]
        entry = {"phrase": item["phrase"], "label": phrases.get(item["phrase"]),
                 "score": round(float(item["score"]), 4),
                 "box": [round(float(value), 1) for value in box], "dropped": None}
        if entry["label"] is None:
            entry["dropped"] = "not_a_phrase_asked_for"
        elif figure is None or overlap(box, figure) == 0.0:
            entry["dropped"] = "off_the_mesh"
        elif ((box[2] - box[0]) * (box[3] - box[1])
              > max_fraction * (figure[2] - figure[0]) * (figure[3] - figure[1])):
            entry["dropped"] = "covers_the_figure"
        elif (reason := against_its_rules(box, figure, rules.get(entry["phrase"]) or {})):
            entry["dropped"] = reason
        elif any(kept["dropped"] is None and kept["phrase"] == entry["phrase"]
                 and overlap(kept["box"], box) > DUPLICATE_OVERLAP for kept in judged):
            entry["dropped"] = "duplicate"
        elif (rules.get(entry["phrase"]) or {}).get("single") and any(
                kept["dropped"] is None and kept["phrase"] == entry["phrase"] for kept in judged):
            entry["dropped"] = "not_the_best_of_one"      # boxes come best first
        judged.append(entry)
    return judged


def against_its_rules(box: list[float], figure: list[int], rule: dict) -> str | None:
    """The reason a box cannot be what its phrase names, by the rules given for it."""
    width, height = figure[2] - figure[0], figure[3] - figure[1]
    if "max_box" in rule and (box[2] - box[0] > rule["max_box"][0] * width
                              or box[3] - box[1] > rule["max_box"][1] * height):
        return "too_large_for_its_part"
    if "zone" in rule:
        middle = ((box[1] + box[3]) / 2 - figure[1]) / height
        if not rule["zone"][0] <= middle <= rule["zone"][1]:
            return "outside_its_zone"
    return None


def merged(found: list[dict]) -> list[dict]:
    """The boxes of several queries as one list: of two boxes of one phrase in the
    same place, the better one. Asking for a word alone finds what asking for all
    words at once missed, and finds again what it did not."""
    kept: list[dict] = []
    for item in sorted(found, key=lambda item: -item["score"]):
        if not any(other["phrase"] == item["phrase"]
                   and overlap(other["box"], item["box"]) > DUPLICATE_OVERLAP for other in kept):
            kept.append(item)
    return kept


class Detector:
    """Grounding DINO, read from a folder on this machine; nothing is downloaded."""

    def __init__(self, settings: dict, device: str) -> None:
        import os
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        import transformers
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        self.settings, self.device = settings, device
        self.version = transformers.__version__
        self.directory = Path(settings["model_dir"])
        self.processor = AutoProcessor.from_pretrained(self.directory, local_files_only=True)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(
            self.directory, local_files_only=True).to(device).eval()
        self.text = " ".join(f"{phrase}." for phrase in settings["phrases"])
        self.rules = settings.get("rules") or {}
        # All words at once, and with the rule for it each word alone as well.
        self.texts = [self.text] + ([f"{phrase}." for phrase in settings["phrases"]]
                                    if self.rules.get("query_each_phrase") else [])

    def files(self) -> list[dict]:
        return [{"file_name": path.name, "sha256": sha256_file(path),
                 "size_bytes": path.stat().st_size}
                for path in sorted(self.directory.iterdir())
                if path.suffix in (".safetensors", ".bin") or path.name == "config.json"]

    def detect(self, picture, ids: numpy.ndarray) -> list[dict]:
        import torch
        from PIL import Image
        image = Image.fromarray(picture)
        threshold = self.settings["threshold"]
        size = picture.shape[0]
        found = []
        for text in self.texts:
            inputs = self.processor(images=image, text=text, return_tensors="pt").to(self.device)
            with torch.no_grad():
                output = self.model(**inputs)
            result = self.processor.post_process_grounded_object_detection(
                output, inputs.input_ids, threshold=threshold, text_threshold=threshold,
                target_sizes=[image.size[::-1]])[0]
            words = result["text_labels"] if "text_labels" in result else result["labels"]
            found += [{"phrase": str(phrase).strip(), "score": score,
                       "box": [min(max(value, 0.0), float(size)) for value in box]}
                      for score, phrase, box in zip(result["scores"].tolist(), words,
                                                    result["boxes"].tolist(), strict=True)]
        found = [item for item in found
                 if item["box"][2] - item["box"][0] >= 1 and item["box"][3] - item["box"][1] >= 1]
        if len(self.texts) > 1:
            found = merged(found)
        rows, columns = numpy.nonzero(ids >= 0)
        figure = ([int(columns.min()), int(rows.min()), int(columns.max()) + 1,
                   int(rows.max()) + 1] if len(rows) else None)
        return judge_detections(found, self.settings["phrases"], figure,
                                self.settings["max_figure_fraction"],
                                self.rules.get("phrases"))


SKIN_CONFIDENCE = 0.5       # weight of a colour mask's vote; uncalibrated
SKIN_MIN_SAMPLE = 500       # pixels of the sample masks needed to learn a colour from
SKIN_MIN_LUMA = 20.0        # darker pixels have no reliable chroma


def chroma(picture: numpy.ndarray) -> tuple[numpy.ndarray, numpy.ndarray]:
    """Luma and (Cb, Cr) of an RGB picture, BT.601, 0 to 255."""
    rgb = picture.astype(numpy.float64)
    luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    cb = 128.0 - 0.168736 * rgb[..., 0] - 0.331264 * rgb[..., 1] + 0.5 * rgb[..., 2]
    cr = 128.0 + 0.5 * rgb[..., 0] - 0.418688 * rgb[..., 1] - 0.081312 * rgb[..., 2]
    return luma, numpy.stack([cb, cr], axis=-1)


def fit_colour(samples: numpy.ndarray, threshold: float) -> tuple[numpy.ndarray, numpy.ndarray]:
    """Mean and covariance of the bulk of `samples` (N x 2): start at the median and
    refit on the samples within `threshold` (squared Mahalanobis distance), so eyes,
    lips and stray hair in a face mask do not widen the colour."""
    mean = numpy.median(samples, axis=0)
    spread = numpy.median(numpy.abs(samples - mean), axis=0) * 1.4826 + 1.0
    covariance = numpy.diag(spread ** 2)
    for _ in range(4):
        inside = distance(samples, mean, covariance) < threshold
        if inside.sum() < 10:
            break
        mean = samples[inside].mean(axis=0)
        covariance = numpy.cov(samples[inside].T) + numpy.eye(2)
    return mean, covariance


def distance(values: numpy.ndarray, mean: numpy.ndarray, covariance: numpy.ndarray):
    inverse = numpy.linalg.inv(covariance)
    offset = values - mean
    return numpy.einsum("...i,ij,...j->...", offset, inverse, offset)


def joined_to(known: numpy.ndarray, candidates: numpy.ndarray) -> numpy.ndarray:
    """The candidate pixels that touch `known` or reach it through other candidates
    (4-neighbours)."""
    reached = candidates & known
    edge = known.copy()
    while True:
        grown = numpy.zeros(edge.shape, dtype=bool)
        grown[1:] |= edge[:-1]
        grown[:-1] |= edge[1:]
        grown[:, 1:] |= edge[:, :-1]
        grown[:, :-1] |= edge[:, 1:]
        fresh = grown & candidates & ~reached
        if not fresh.any():
            return reached
        reached |= fresh
        edge = fresh


def skin_colour(settings: dict, drawn: dict, pictures: dict, maps: dict):
    """Masks of the pixels whose colour is that of this character's own skin.

    The sample is what the masks drawn for `settings["phrases"]` (body words such as
    face and hand) cover on the mesh, less anything another label's mask covers in
    that view. A pixel of a view joins the view's mask when its chroma is within
    `settings["threshold"]` of the sample's and no mask of another label covers it.
    With `settings["adjacent"]`, a pixel also has to be joined, through pixels of
    that colour, to a mask of one of the phrases in its view: skin-coloured cloth
    that touches no skin found by a word is left out, and so is all skin in a view
    where no such word was found.
    Returns (masks as {view: bool array}, summary).
    """
    phrases = set(settings["phrases"])
    threshold = float(settings["threshold"])
    samples = []
    for view, found in drawn.items():
        others = numpy.zeros(maps[view].shape, dtype=bool)
        for entry in found:
            if entry["label"] != "body":
                others |= entry["mask"]
        luma, colour = chroma(pictures[view])
        for entry in found:
            if entry["label"] == "body" and entry["phrase"] in phrases:
                chosen = entry["mask"] & ~others & (maps[view] >= 0) & (luma > SKIN_MIN_LUMA)
                samples.append(colour[chosen])
    sample = numpy.concatenate(samples) if samples else numpy.empty((0, 2))
    summary = {"phrases": sorted(phrases), "threshold": threshold,
               "sample_pixel_count": int(len(sample)), "confidence": SKIN_CONFIDENCE,
               "colour_space": "YCbCr (BT.601) chroma", "mean": None, "covariance": None,
               "status": "too_few_samples", "masks": 0,
               "adjacent": bool(settings.get("adjacent")), "pixels_not_adjacent": 0}
    if len(sample) < SKIN_MIN_SAMPLE:
        return {}, summary
    mean, covariance = fit_colour(sample, threshold)
    summary.update(mean=[round(float(value), 3) for value in mean],
                   covariance=[[round(float(value), 3) for value in row] for row in covariance],
                   status="completed")
    masks = {}
    for view, found in drawn.items():
        luma, colour = chroma(pictures[view])
        others = numpy.zeros(maps[view].shape, dtype=bool)
        for entry in found:
            if entry["label"] != "body":
                others |= entry["mask"]
        near = distance(colour, mean, covariance) < threshold
        masks[view] = near & (maps[view] >= 0) & ~others & (luma > SKIN_MIN_LUMA)
        if settings.get("adjacent"):
            known = numpy.zeros(maps[view].shape, dtype=bool)
            for entry in found:
                if entry["label"] == "body" and entry["phrase"] in phrases:
                    known |= entry["mask"]
            joined = joined_to(known, masks[view])
            summary["pixels_not_adjacent"] += int((masks[view] & ~joined).sum())
            masks[view] = joined
    summary["masks"] = sum(1 for mask in masks.values() if mask.any())
    return masks, summary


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
    detector = Detector(job["grounding"], device) if job.get("grounding") else None
    detections = []

    confidences, masks, skipped = {}, [], []
    drawn, pictures, maps = {}, {}, {}   # kept for the skin colour step
    for view in job["views"]:
        picture = numpy.array(Image.open(view_dir / f"{view}_color.png").convert("RGB"))
        pictures[view] = picture
        maps[view] = face_map(view_dir / f"{view}_faces.npy.gz")
        drawn[view] = []
        if picture.shape[:2] != (size, size):
            raise SystemExit(f"The render of {view} is not {size}x{size}.")
        # Every way of saying where to look that was given; what they ask for adds up.
        prompts = []
        if detector:
            judged = detector.detect(picture, face_map(view_dir / f"{view}_faces.npy.gz"))
            detections.extend({"view": view, **entry} for entry in judged)
            prompts += [{"label": entry["label"], "source": "text", "points": [],
                         "box": entry["box"], "phrase": entry["phrase"],
                         "detection_score": entry["score"]}
                        for entry in judged if entry["dropped"] is None]
        if job.get("seeds") is not None:
            prompts += prompts_from_seeds(face_map(view_dir / f"{view}_faces.npy.gz"),
                                          job["seeds"])
        if job.get("prompts") is not None:
            prompts += [{**prompt, "source": "prompts"}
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
                # The confidence is SAM 2's estimate of the mask. A detector's score for
                # the box is kept beside it and not mixed in: it is no probability, and
                # right boxes score about 0.4 to 0.7.
                score = round(float(min(1.0, max(0.0, scores[best]))), 4)
                drawn[view].append({"label": prompt["label"], "phrase": prompt.get("phrase"),
                                    "mask": mask})
                confidences[name] = score
                masks.append({"file": name, "view": view, "label": prompt["label"],
                              "source": prompt["source"], "points": prompt["points"],
                              "box": prompt.get("box"),
                              "seed_pixel_count": prompt.get("seed_pixel_count"),
                              "phrase": prompt.get("phrase"),
                              "detection_score": prompt.get("detection_score"),
                              "score": score, "pixel_count": int(mask.sum())})
    skin = None
    if job.get("skin_colour"):
        found, skin = skin_colour(job["skin_colour"], drawn, pictures, maps)
        for view, mask in found.items():
            if not mask.any():
                continue
            name = f"{view}_body_skin.png"
            Image.fromarray((mask * 255).astype(numpy.uint8), mode="L").save(out_dir / name)
            confidences[name] = SKIN_CONFIDENCE
            masks.append({"file": name, "view": view, "label": "body", "source": "skin_colour",
                          "points": [], "box": None, "seed_pixel_count": None, "phrase": None,
                          "detection_score": None, "score": SKIN_CONFIDENCE,
                          "pixel_count": int(mask.sum())})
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
        "views_without_prompts": skipped, "masks": masks, "skin_colour": skin,
        "grounding": None if not detector else {
            "adapter": "grounding_dino", "model": detector.directory.name,
            "files": detector.files(), "transformers": detector.version,
            "text": detector.text, "threshold": job["grounding"]["threshold"],
            "max_figure_fraction": job["grounding"]["max_figure_fraction"],
            "texts": detector.texts, "rules": job["grounding"].get("rules"),
            "detections": detections},
    }), encoding="utf-8")
    print(f"SAM 2 masks: {len(masks)} in {out_dir}")


if __name__ == "__main__":
    main()
