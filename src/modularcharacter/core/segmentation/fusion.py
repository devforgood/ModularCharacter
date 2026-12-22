"""Turning what several views say about a face into one probability per label.

A view gives, for each face it shows, how many pixels show it and how many of
those lie inside each mask. A face a view does not show gets no vote from that
view, for or against. Nothing is filled in for a face no view shows.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.segmentation.labels import SEMANTIC_LABELS, UNKNOWN

# name -> direction the camera looks from, for a character facing -Y with Z up
_D = math.sqrt(0.5)
DIRECTIONS = {
    "front": (0.0, -1.0, 0.0), "back": (0.0, 1.0, 0.0),
    "left": (1.0, 0.0, 0.0), "right": (-1.0, 0.0, 0.0),
    "front_left": (_D, -_D, 0.0), "front_right": (-_D, -_D, 0.0),
    "back_left": (_D, _D, 0.0), "back_right": (-_D, _D, 0.0),
    "top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0),
}
VIEW_SETS = {4: ("front", "back", "left", "right"),
             8: tuple(name for name in DIRECTIONS if name not in ("top", "bottom")),
             10: tuple(DIRECTIONS)}


def view_directions(count: int) -> list[tuple[str, tuple[float, float, float]]]:
    if count not in VIEW_SETS:
        raise ValueError(f"views must be one of {', '.join(map(str, VIEW_SETS))}")
    return [(name, DIRECTIONS[name]) for name in VIEW_SETS[count]]


@dataclass(frozen=True)
class FusionParameters:
    # What a visible pixel outside every mask says. With masks for the clothes
    # only, the rest of the character is body; `unknown` makes it say nothing.
    unmasked_label: str = "body"
    min_visible_pixels: int = 4      # in all views together; fewer is not an observation
    min_view_pixels: int = 4         # for a view to have an opinion of its own on a face
    min_probability: float = 0.5     # the best label needs this share of what was seen
    min_margin: float = 0.2          # and this lead over the next

    def problems(self) -> list[str]:
        found = []
        if self.unmasked_label not in (*SEMANTIC_LABELS, UNKNOWN):
            found.append("unmasked_label must be a label")
        if self.min_visible_pixels < 1 or self.min_view_pixels < 1:
            found.append("min_visible_pixels and min_view_pixels must be at least 1")
        if not 0.0 < self.min_probability <= 1.0 or not 0.0 <= self.min_margin <= 1.0:
            found.append("min_probability and min_margin must be between 0 and 1")
        return found

    def as_dict(self) -> dict:
        return asdict(self)


def fuse_views(face_count: int, views: Sequence[Mapping], areas: Sequence[float] | None = None,
               parameters: FusionParameters | None = None) -> dict:
    """Per-face probabilities and labels from the evidence of several views.

    Each view has `visible`, pairs of (face, pixels), and `masks`, each with a
    `label`, a `confidence` from 0 to 1 and `faces`, pairs of (face, pixels inside).

        P(face = label) = votes for the label / pixels that show the face

    where a mask pixel votes with the mask's confidence and, when
    `unmasked_label` is a label, a visible pixel outside every mask votes for it.

    Returns `labels`, `probabilities` (None for a face not observed; the entries
    of an observed face need not sum to 1), `conflicting`, the faces on which two
    views each hold a different label, and `summary`.
    """
    parameters = parameters or FusionParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    weights = list(areas) if areas is not None else [1.0] * face_count
    seen = [0] * face_count
    votes: list[dict[str, float]] = [{} for _ in range(face_count)]
    opinions: list[set[str]] = [set() for _ in range(face_count)]
    per_view = []
    for view in views:
        visible = {int(face): int(count) for face, count in view["visible"]}
        if any(not 0 <= face < face_count for face in visible):
            raise ValueError(f"View {view.get('name')} shows a face the mesh does not have.")
        here: dict[int, dict[str, float]] = {face: {} for face in visible}
        masked = dict.fromkeys(visible, 0)
        for mask in view.get("masks", ()):
            label, confidence = mask["label"], float(mask["confidence"])
            if label not in SEMANTIC_LABELS:
                raise ValueError(f"A mask cannot be for '{label}'.")
            if not 0.0 <= confidence <= 1.0:
                raise ValueError("A mask's confidence must be between 0 and 1.")
            for face, count in mask["faces"]:
                face = int(face)
                if face not in visible:   # a mask cannot see what its view does not show
                    raise ValueError(f"View {view.get('name')}: a mask covers face {face}, "
                                     "which the view does not show.")
                count = min(int(count), visible[face])
                here[face][label] = here[face].get(label, 0.0) + confidence * count
                masked[face] = max(masked[face], count)
        if parameters.unmasked_label in SEMANTIC_LABELS:
            for face, count in visible.items():
                if count > masked[face]:
                    label = parameters.unmasked_label
                    here[face][label] = here[face].get(label, 0.0) + count - masked[face]
        tally = dict.fromkeys(SEMANTIC_LABELS, 0)
        for face, count in visible.items():
            seen[face] += count
            for label, amount in here[face].items():
                votes[face][label] = votes[face].get(label, 0.0) + amount
            best = _decide({label: min(1.0, amount / count)
                            for label, amount in here[face].items()}, parameters)
            if best != UNKNOWN:
                tally[best] += 1
                if count >= parameters.min_view_pixels:
                    opinions[face].add(best)
        per_view.append({"name": view.get("name"), "visible_face_count": len(visible),
                         "mask_count": len(view.get("masks", ())),
                         "faces_by_label": tally})

    labels: list[str] = []
    probabilities: list[dict[str, float] | None] = []
    for face in range(face_count):
        if seen[face] < parameters.min_visible_pixels:
            labels.append(UNKNOWN)
            probabilities.append(None)
            continue
        chances = {label: round(min(1.0, amount / seen[face]), 6)
                   for label, amount in sorted(votes[face].items()) if amount > 0.0}
        probabilities.append(chances)
        labels.append(_decide(chances, parameters))
    conflicting = [face for face in range(face_count) if len(opinions[face]) > 1]
    total = sum(weights) or 1.0

    def share(faces) -> float:
        return round(sum(weights[face] for face in faces) / total, 6)

    unobserved = [face for face in range(face_count) if probabilities[face] is None]
    undecided = [face for face in range(face_count)
                 if probabilities[face] is not None and labels[face] == UNKNOWN]
    return {
        "labels": labels, "probabilities": probabilities, "conflicting": conflicting,
        "summary": {
            "parameters": parameters.as_dict(),
            "view_count": len(views),
            "views": per_view,
            "observed_face_count": face_count - len(unobserved),
            "unobserved_face_count": len(unobserved),
            "unobserved_area_ratio": share(unobserved),
            "undecided_face_count": len(undecided),
            "undecided_area_ratio": share(undecided),
            "conflicting_face_count": len(conflicting),
            "conflicting_area_ratio": share(conflicting),
        },
    }


def _decide(chances: Mapping[str, float], parameters: FusionParameters) -> str:
    ranked = sorted(chances.items(), key=lambda item: (-item[1], item[0]))
    if not ranked or ranked[0][1] < parameters.min_probability:
        return UNKNOWN
    if len(ranked) > 1 and ranked[0][1] - ranked[1][1] < parameters.min_margin:
        return UNKNOWN
    return ranked[0][0]


def refinement_evidence(fused: Mapping) -> list[dict[str, float] | None]:
    """The fused probabilities in the form label refinement takes.

    A face that was not seen, or seen and not decided, is passed on as no
    evidence. For a decided face, the share of it that no label claimed is
    spread evenly over the labels: it says nothing for any of them.
    """
    evidence: list[dict[str, float] | None] = []
    for label, entry in zip(fused["labels"], fused["probabilities"], strict=True):
        if label == UNKNOWN or not entry:
            evidence.append(None)
            continue
        spare = max(0.0, 1.0 - sum(entry.values())) / len(SEMANTIC_LABELS)
        evidence.append({name: entry.get(name, 0.0) + spare for name in SEMANTIC_LABELS
                         if entry.get(name, 0.0) + spare > 0.0})
    return evidence
