"""Score a labelling of a mesh's faces against reference labels.

The reference is whatever a person or the asset's author decided the faces are;
see docs/SEGMENTATION.md ("정답 라벨과 채점"). Every measure is by surface area,
so a dense patch of small faces counts no more than a coarse one of the same
size. Faces the reference leaves `unknown` are not scored.

Inputs are the plain lists `segment` writes to face-features.json (area,
component, links) and two label lists; nothing here needs Blender.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Sequence

from modularcharacter.core.segmentation.labels import LABELS, SEMANTIC_LABELS, UNKNOWN

SCORE_VERSION = "1.0"
BOUNDARY_RINGS = 2   # a boundary within this many faces of the reference's counts as found


def _boundary(links: Sequence[Sequence], labels: Sequence[str]) -> list[int]:
    """Indices of links whose two faces carry different labels, neither unknown."""
    found = []
    for index, link in enumerate(links):
        first, second = labels[link[0]], labels[link[1]]
        if first != second and UNKNOWN not in (first, second):
            found.append(index)
    return found


def _rings(face_count: int, neighbours: Sequence[Sequence[int]], start: set[int],
           limit: int) -> list[int | None]:
    """Faces' distance in steps over the face graph from any face in `start`, up to `limit`."""
    distance: list[int | None] = [None] * face_count
    queue = deque()
    for face in start:
        distance[face] = 0
        queue.append(face)
    while queue:
        face = queue.popleft()
        step = distance[face]
        if step >= limit:
            continue
        for other in neighbours[face]:
            if distance[other] is None:
                distance[other] = step + 1
                queue.append(other)
    return distance


def _ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 6) if whole > 0.0 else None


def score_labels(features: Mapping, predicted: Sequence[str], truth: Sequence[str],
                 *, rings: int = BOUNDARY_RINGS) -> dict:
    """Compare `predicted` with `truth`, face by face, by area.

    Returns per-label precision, recall and IoU; the share of the scored surface
    that got a label and how much of that is wrong; an area confusion matrix;
    boundary precision and recall by length, where a boundary edge counts as
    matched when it lies within `rings` faces of a boundary edge of the other
    labelling; and how many of the mesh's shells (connected pieces) each
    labelling keeps in one label and gets entirely right.
    """
    areas = [float(value) for value in features["area"]]
    count = len(areas)
    if len(predicted) != count or len(truth) != count:
        raise ValueError(f"The mesh has {count} faces; the labellings have "
                         f"{len(predicted)} and {len(truth)}.")
    scored = [label != UNKNOWN for label in truth]
    scored_area = sum(area for area, keep in zip(areas, scored, strict=True) if keep)
    confusion = {label: dict.fromkeys(LABELS, 0.0) for label in SEMANTIC_LABELS}
    for mine, theirs, area, keep in zip(predicted, truth, areas, scored, strict=True):
        if keep:
            confusion[theirs][mine] += area
    labelled = sum(area for row in confusion.values()
                   for label, area in row.items() if label != UNKNOWN)
    correct = sum(confusion[label][label] for label in SEMANTIC_LABELS)
    per_label = {}
    for label in SEMANTIC_LABELS:
        true_area = sum(confusion[label].values())
        given = sum(confusion[other][label] for other in SEMANTIC_LABELS)
        hit = confusion[label][label]
        union = true_area + given - hit
        per_label[label] = {
            "reference_area_ratio": _ratio(true_area, scored_area),
            "precision": _ratio(hit, given), "recall": _ratio(hit, true_area),
            "iou": _ratio(hit, union),
        }
    present = [entry["iou"] for label, entry in per_label.items()
               if (entry["reference_area_ratio"] or 0.0) > 0.0]

    links = features["links"]
    neighbours: list[list[int]] = [[] for _ in range(count)]
    for link in links:
        neighbours[link[0]].append(link[1])
        neighbours[link[1]].append(link[0])
    # Only where the reference has an opinion on both sides.
    def judged(index: int) -> bool:
        return scored[links[index][0]] and scored[links[index][1]]
    mine = [index for index in _boundary(links, predicted) if judged(index)]
    theirs = [index for index in _boundary(links, truth) if judged(index)]
    near_theirs = _rings(count, neighbours, {face for index in theirs for face in links[index][:2]},
                         rings)
    near_mine = _rings(count, neighbours, {face for index in mine for face in links[index][:2]},
                       rings)

    def length(indices, near=None) -> float:
        return sum(float(links[index][2]) for index in indices
                   if near is None or (near[links[index][0]] is not None
                                       and near[links[index][1]] is not None))
    boundary_precision = _ratio(length(mine, near_theirs), length(mine))
    boundary_recall = _ratio(length(theirs, near_mine), length(theirs))
    f_score = None
    if boundary_precision and boundary_recall:
        f_score = round(2 * boundary_precision * boundary_recall
                        / (boundary_precision + boundary_recall), 6)

    shells: dict[int, dict] = {}
    for face, number in enumerate(features["component"]):
        entry = shells.setdefault(number, {"truth": set(), "right": True, "wrong": False,
                                           "area": 0.0})
        if not scored[face]:
            continue
        entry["truth"].add(truth[face])
        entry["area"] += areas[face]
        if predicted[face] != truth[face]:
            entry["right"] = False
            entry["wrong"] = entry["wrong"] or predicted[face] != UNKNOWN
    judged_shells = [entry for entry in shells.values() if entry["truth"]]
    return {
        "score_version": SCORE_VERSION,
        "face_count": count,
        "scored_area_ratio": _ratio(scored_area, sum(areas)),
        "labelled_area_ratio": _ratio(labelled, scored_area),
        "unknown_area_ratio": _ratio(scored_area - labelled, scored_area),
        "wrong_area_ratio": _ratio(labelled - correct, scored_area),
        "wrong_share_of_labelled": _ratio(labelled - correct, labelled),
        "accuracy": _ratio(correct, scored_area),
        "mean_iou": round(sum(value or 0.0 for value in present) / len(present), 6)
        if present else None,
        "labels": per_label,
        "confusion_area_ratio": {label: {other: round(area / scored_area, 6) if scored_area
                                          else 0.0 for other, area in row.items()}
                                 for label, row in confusion.items()},
        "boundary": {"rings": rings,
                     "reference_length": round(length(theirs), 6),
                     "predicted_length": round(length(mine), 6),
                     "precision": boundary_precision, "recall": boundary_recall,
                     "f_score": f_score},
        "shells": {
            "count": len(judged_shells),
            "mixed_in_reference": sum(1 for entry in judged_shells if len(entry["truth"]) > 1),
            "entirely_right": sum(1 for entry in judged_shells if entry["right"]),
            "entirely_right_area_ratio": _ratio(
                sum(entry["area"] for entry in judged_shells if entry["right"]), scored_area),
            "with_a_wrong_label": sum(1 for entry in judged_shells if entry["wrong"]),
        },
    }
