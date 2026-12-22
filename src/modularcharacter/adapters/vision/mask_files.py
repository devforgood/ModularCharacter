"""Masks a person, or any tool outside this repository, has drawn over the view renders.

A mask is a PNG the size of the render, white where the label applies, named
`<view>_<label>.png` or `<view>_<label>_<anything>.png`. An optional `masks.json`
in the same directory gives a confidence from 0 to 1 per file name; a file not
listed there counts in full.
"""
from __future__ import annotations

import json
import struct
from collections.abc import Sequence
from pathlib import Path

from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.labels import SEMANTIC_LABELS

ADAPTER = "mask_files"
CONFIDENCE_FILE = "masks.json"
_PNG = b"\x89PNG\r\n\x1a\n"


class MaskError(ValueError):
    """The masks cannot be used as they are."""


def png_size(path: Path) -> tuple[int, int]:
    with path.open("rb") as stream:
        head = stream.read(24)
    if len(head) < 24 or head[:8] != _PNG or head[12:16] != b"IHDR":
        raise MaskError(f"{path.name} is not a PNG file.")
    return struct.unpack(">II", head[16:24])


def parse_name(name: str, views: Sequence[str]) -> tuple[str, str]:
    """The view and label a mask file name gives. View names may hold underscores."""
    stem = name[:-4]
    for view in sorted(views, key=len, reverse=True):
        if stem.startswith(view + "_"):
            label = stem[len(view) + 1:].split("_")[0]
            if label in SEMANTIC_LABELS:
                return view, label
            raise MaskError(f"{name}: '{label}' is not a label a mask can have. "
                            f"Known: {', '.join(SEMANTIC_LABELS)}.")
    raise MaskError(f"{name}: the name does not start with a rendered view. "
                    f"Views: {', '.join(views)}.")


def load_masks(directory: Path, views: Sequence[str], size: int) -> list[dict]:
    """Every mask in a directory, checked against the views that are rendered.

    Raises MaskError when there is none or when any cannot be used: a mask that
    is silently left out would look like evidence that the label is absent.
    """
    if not directory.is_dir():
        raise MaskError(f"Mask directory not found: {directory}")
    confidences: dict = {}
    listed = directory / CONFIDENCE_FILE
    if listed.is_file():
        try:
            confidences = json.loads(listed.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise MaskError(f"Cannot read {listed}: {error}") from error
        if not isinstance(confidences, dict):
            raise MaskError(f"{CONFIDENCE_FILE} must map file names to a confidence.")
    masks = []
    for path in sorted(directory.glob("*.png")):
        view, label = parse_name(path.name, views)
        if png_size(path) != (size, size):
            width, height = png_size(path)
            raise MaskError(f"{path.name} is {width}x{height}; the views are {size}x{size}.")
        confidence = confidences.get(path.name, 1.0)
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) \
                or not 0.0 <= confidence <= 1.0:
            raise MaskError(f"{CONFIDENCE_FILE}: the confidence of {path.name} must be a "
                            "number from 0 to 1.")
        masks.append({"file": path.name, "path": str(path), "view": view, "label": label,
                      "confidence": float(confidence), "sha256": sha256_file(path)})
    unused = sorted(set(confidences) - {mask["file"] for mask in masks})
    if unused:
        raise MaskError(f"{CONFIDENCE_FILE} names files that are not there: {', '.join(unused)}.")
    if not masks:
        raise MaskError(f"No mask PNG files in {directory}.")
    return masks
