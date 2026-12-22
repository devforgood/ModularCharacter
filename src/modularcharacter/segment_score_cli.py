"""`python -m modularcharacter segment-score`: score a segmentation against reference labels.

Reads a segmentation folder that `segment` wrote (face-features.json, the label
files and segmentation-report.json) and a reference label file, and writes
segmentation-score.json beside them. The reference is not shown to `segment`:
scoring happens after it, so a run cannot have used it. See docs/SEGMENTATION.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.segmentation.evaluation import BOUNDARY_RINGS, score_labels
from modularcharacter.core.segmentation.labels import LabelError, load_label_file

SCORE_NAME = "segmentation-score.json"
SCHEMA_VERSION = "1.0"
# What `segment` leaves, in the order labels pass through it.
STAGES = {"evidence": "labels-input.json", "refined": "labels-refined.json",
          "cut": "labels-segmented.json"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter segment-score", description=__doc__)
    parser.add_argument("segmentation", type=Path,
                        help="the folder `segment` wrote (holds segmentation-report.json)")
    parser.add_argument("--truth", type=Path, required=True,
                        help="reference labels for the same faces, in the label file format")
    parser.add_argument("--rings", type=int, default=BOUNDARY_RINGS,
                        help="how many faces away a boundary may lie and still count as found")
    parser.add_argument("--output", type=Path, help=f"default: <segmentation>/{SCORE_NAME}")
    return parser


def score_folder(folder: Path, truth_path: Path, rings: int = BOUNDARY_RINGS) -> dict:
    """The score document for one segmentation folder. Raises ValueError on bad input."""
    features_path = folder / "face-features.json"
    report_path = folder / "segmentation-report.json"
    if not features_path.is_file() or not report_path.is_file():
        raise ValueError(f"{folder} holds no segmentation with labels: face-features.json "
                         "and segmentation-report.json are written by `segment` when it "
                         "is given labels, masks or a model.")
    features = json.loads(features_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    count = features["face_count"]
    try:
        truth_data = json.loads(truth_path.read_text(encoding="utf-8"))
        truth = load_label_file(truth_path, count)
    except (OSError, json.JSONDecodeError, LabelError) as error:
        raise ValueError(f"Cannot use the reference {truth_path}: {error}") from error
    if truth["object"] not in (None, features["object"]):
        raise ValueError(f"The reference is for object {truth['object']!r}; the segmentation "
                         f"is of {features['object']!r}.")
    stages = {}
    for stage, name in STAGES.items():
        path = folder / name
        if not path.is_file():
            stages[stage] = None
            continue
        if stage == "cut":
            # Cutting adds faces; the reference describes the faces of the source.
            stages[stage] = {"file": name, "scored": False,
                             "reason": "the cut copy has other faces than the reference"}
            continue
        labels = load_label_file(path, count)["labels"]
        stages[stage] = {"file": name, "sha256": sha256_file(path), "scored": True,
                         **score_labels(features, labels, truth["labels"], rings=rings)}
    return {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tool": {"name": "modularcharacter", "version": __version__},
        "object": features["object"],
        "face_count": count,
        "asset_id": report.get("asset_id"),
        "source": report.get("source"),
        "reference": {"file": truth_path.name, "sha256": sha256_file(truth_path),
                      "provenance": truth_data.get("provenance")},
        "segmentation": {"method": report.get("method"), "status": report.get("status"),
                         "review_required": report.get("review_required"),
                         "review_reasons": report.get("review_reasons"),
                         "confidence": report.get("confidence"),
                         "band": (report.get("confidence_details") or {}).get("band"),
                         "model": report.get("model"),
                         "report_sha256": sha256_file(report_path)},
        "stages": stages,
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    folder = args.segmentation.expanduser().resolve()
    try:
        result = score_folder(folder, args.truth.expanduser().resolve(), args.rings)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    output = args.output or folder / SCORE_NAME
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for stage, entry in result["stages"].items():
        if entry and entry.get("scored"):
            print(f"{stage}: labelled {entry['labelled_area_ratio']}, wrong share "
                  f"{entry['wrong_share_of_labelled']}, mean IoU {entry['mean_iou']}, "
                  f"boundary F {entry['boundary']['f_score']}")
    print(output)
    return 0
