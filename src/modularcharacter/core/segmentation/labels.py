"""Face labels: what a labelling may say and how it is read from a file.

A labelling gives every face of one mesh object one of LABELS. It may also give
a probability per label for a face; a face without one has a hard label only.
`unknown` means there is no evidence for the face, not that it is a fourth kind
of thing.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

UNKNOWN = "unknown"
SEMANTIC_LABELS = ("body", "clothing", "accessory")
LABELS = (*SEMANTIC_LABELS, UNKNOWN)
LABEL_FILE_VERSION = "1.0"


class LabelError(ValueError):
    """A labelling does not fit the mesh or is not in the expected form."""


def check_labels(labels: Sequence[str], face_count: int) -> list[str]:
    if len(labels) != face_count:
        raise LabelError(f"The labelling has {len(labels)} faces; the mesh has {face_count}.")
    wrong = sorted({str(label) for label in labels if label not in LABELS})
    if wrong:
        raise LabelError(f"Unknown labels: {', '.join(wrong)}. Known: {', '.join(LABELS)}.")
    return list(labels)


def check_probabilities(
    probabilities: Sequence[Mapping[str, float] | None] | None, face_count: int
) -> list[dict[str, float] | None] | None:
    """Per-face probabilities over the semantic labels, each scaled to sum to 1.

    A face with no entry, or whose entries sum to nothing, has no evidence and
    comes back as None; it is not given a made-up 0 or 1.
    """
    if probabilities is None:
        return None
    if len(probabilities) != face_count:
        raise LabelError(f"There are probabilities for {len(probabilities)} faces; "
                         f"the mesh has {face_count}.")
    checked: list[dict[str, float] | None] = []
    for face, entry in enumerate(probabilities):
        if entry is None:
            checked.append(None)
            continue
        values = {}
        for label, value in entry.items():
            if label not in SEMANTIC_LABELS:
                raise LabelError(f"Face {face}: no probability can be given for '{label}'.")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise LabelError(f"Face {face}: the probability of {label} is not a number "
                                 "of 0 or more.")
            values[label] = float(value)
        total = sum(values.values())
        checked.append({label: value / total for label, value in values.items()}
                       if total > 0.0 else None)
    return checked


def labels_from_probabilities(probabilities: Sequence[Mapping[str, float] | None]) -> list[str]:
    """The likeliest label of each face; `unknown` where there is no evidence or a tie."""
    labels = []
    for entry in probabilities:
        if not entry:
            labels.append(UNKNOWN)
            continue
        ranked = sorted(entry.items(), key=lambda item: -item[1])
        tied = len(ranked) > 1 and ranked[0][1] == ranked[1][1]
        labels.append(UNKNOWN if tied else ranked[0][0])
    return labels


def parse_label_data(data: object, face_count: int) -> dict:
    """Read a labelling: {"labels": [...]} or {"faces": {label: [indices]}, "default": label},
    with optional "probabilities" and "object"."""
    if not isinstance(data, dict):
        raise LabelError("A label file holds one JSON object.")
    declared = data.get("face_count")
    if declared is not None and declared != face_count:
        raise LabelError(f"The label file is for a mesh of {declared} faces; "
                         f"this one has {face_count}.")
    probabilities = check_probabilities(data.get("probabilities"), face_count)
    if "labels" in data:
        if not isinstance(data["labels"], list):
            raise LabelError("'labels' must be a list with one label per face.")
        labels = check_labels(data["labels"], face_count)
    elif "faces" in data:
        if not isinstance(data["faces"], dict):
            raise LabelError("'faces' must map a label to a list of face indices.")
        labels = check_labels([data.get("default", UNKNOWN)] * face_count, face_count)
        seen: set[int] = set()
        for label, faces in data["faces"].items():
            if label not in LABELS:
                raise LabelError(f"Unknown label: {label}. Known: {', '.join(LABELS)}.")
            for face in faces:
                if isinstance(face, bool) or not isinstance(face, int) \
                        or not 0 <= face < face_count:
                    raise LabelError(f"Face index {face!r} of {label} is not in the mesh.")
                if face in seen:
                    raise LabelError(f"Face {face} is given two labels.")
                seen.add(face)
                labels[face] = label
    elif probabilities is not None:
        labels = labels_from_probabilities(probabilities)
    else:
        raise LabelError("The label file has none of 'labels', 'faces' and 'probabilities'.")
    name = data.get("object")
    if name is not None and not isinstance(name, str):
        raise LabelError("'object' must be the name of a mesh object.")
    return {"object": name, "labels": labels, "probabilities": probabilities}


def read_label_file(path: Path) -> object:
    """The content of a label file, not yet compared with a mesh."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise LabelError(f"Cannot read the label file {path}: {error}") from error


def load_label_file(path: Path, face_count: int) -> dict:
    return parse_label_data(read_label_file(path), face_count)


def label_counts(labels: Sequence[str], areas: Sequence[float]) -> dict[str, dict]:
    """Faces and share of the surface per label, every label listed."""
    total = sum(areas)
    counts = {label: {"face_count": 0, "area_ratio": 0.0} for label in LABELS}
    for label, area in zip(labels, areas, strict=True):
        counts[label]["face_count"] += 1
        counts[label]["area_ratio"] += area / total if total > 0.0 else 0.0
    for entry in counts.values():
        entry["area_ratio"] = round(entry["area_ratio"], 6)
    return counts


def label_iou(
    predicted: Sequence[str], truth: Sequence[str], areas: Sequence[float] | None = None
) -> dict[str, float | None]:
    """Intersection over union per label between two labellings of the same faces.

    Weighted by face area when `areas` is given, by face count otherwise. A label
    neither labelling uses gets None.
    """
    weights = areas if areas is not None else [1.0] * len(truth)
    both = dict.fromkeys(LABELS, 0.0)
    either = dict.fromkeys(LABELS, 0.0)
    for mine, theirs, weight in zip(predicted, truth, weights, strict=True):
        if mine == theirs:
            both[mine] += weight
            either[mine] += weight
        else:
            either[mine] += weight
            either[theirs] += weight
    return {label: (both[label] / either[label] if either[label] > 0.0 else None)
            for label in LABELS}
