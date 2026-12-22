"""Labels for faces no view decided, taken from the shell they belong to.

A character is often built of shells: pieces of surface that share no edge with
one another, such as a boot, a shoulder plate or a cape. Cameras see the outside
of a shell and not the side that lies against the body, so part of almost every
shell gets no evidence from any view. When what the views show of a shell is
nearly all labelled, and labelled alike, the rest of that shell is taken to be
the same thing.

This is an inference from the mesh's structure, not an observation. It is off
unless asked for, says how much it labelled, and never touches a face the views
decided. A shell that holds two things, such as a body with clothes modelled
into its surface, does not qualify; neither does one of which only a part was
masked.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.segmentation.labels import UNKNOWN

LISTED_SHELLS = 20
OUTCOMES = ("supported", "nothing_to_support", "not_observed_enough", "not_decided_enough",
            "labels_disagree")


@dataclass(frozen=True)
class ShellParameters:
    """Uncalibrated; set on one generated mesh and looked at on one real character."""
    min_observed_share: float = 0.3   # of the shell's area, the share some view shows
    min_decided_share: float = 0.8    # of what is shown, the share the views gave a label
    min_agreement: float = 0.95       # of what has a label, the share with the same label

    def problems(self) -> list[str]:
        return [f"{name} must be above 0 and at most 1" for name, value in asdict(self).items()
                if not 0.0 < value <= 1.0]

    def as_dict(self) -> dict:
        return asdict(self)


def shell_evidence(fused: Mapping, components: Sequence[int], areas: Sequence[float],
                   parameters: ShellParameters | None = None) -> dict:
    """Extend fused labels to the undecided faces of shells the views agree on.

    `fused` is what `fuse_views` returns; `components` gives the shell of every
    face. Returns `labels` and `probabilities` in the same form, `supported` (the
    faces labelled here) and `summary`. A face labelled here gets the shell's
    agreement as the probability of its label.
    """
    parameters = parameters or ShellParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    labels, probabilities = list(fused["labels"]), list(fused["probabilities"])
    if not len(labels) == len(probabilities) == len(components) == len(areas):
        raise ValueError("Labels, probabilities, components and areas must cover the same faces.")
    members: dict[int, list[int]] = {}
    for face, number in enumerate(components):
        members.setdefault(number, []).append(face)
    total = sum(areas) or 1.0
    supported: list[int] = []
    unobserved_supported = 0
    shells = []
    for faces in members.values():
        area = sum(areas[face] for face in faces)
        observed = sum(areas[face] for face in faces if probabilities[face] is not None)
        by_label: dict[str, float] = {}
        for face in faces:
            if labels[face] != UNKNOWN:
                by_label[labels[face]] = by_label.get(labels[face], 0.0) + areas[face]
        decided = sum(by_label.values())
        best = max(sorted(by_label), key=by_label.get) if by_label else None
        agreement = by_label[best] / decided if decided else 0.0
        open_faces = [face for face in faces if labels[face] == UNKNOWN]
        if not open_faces:
            outcome = "nothing_to_support"
        elif not area or observed < parameters.min_observed_share * area:
            outcome = "not_observed_enough"
        elif decided < parameters.min_decided_share * observed:
            outcome = "not_decided_enough"
        elif agreement < parameters.min_agreement:
            outcome = "labels_disagree"
        else:
            outcome = "supported"
            for face in open_faces:
                unobserved_supported += probabilities[face] is None
                labels[face] = best
                probabilities[face] = {best: round(agreement, 6)}
            supported.extend(open_faces)
        shells.append({
            "face_count": len(faces), "area_ratio": round(area / total, 6),
            "observed_share": round(observed / area, 6) if area else 0.0,
            "decided_share": round(decided / observed, 6) if observed else 0.0,
            "agreement": round(agreement, 6), "label": best, "outcome": outcome,
            "supported_face_count": len(open_faces) if outcome == "supported" else 0})
    shells.sort(key=lambda shell: (-shell["area_ratio"], -shell["face_count"]))
    supported.sort()
    return {
        "labels": labels, "probabilities": probabilities, "supported": supported,
        "summary": {
            "parameters": parameters.as_dict(),
            "shell_count": len(shells),
            "shells_by_outcome": {name: sum(shell["outcome"] == name for shell in shells)
                                  for name in OUTCOMES},
            "supported_face_count": len(supported),
            "supported_area_ratio": round(sum(areas[face] for face in supported) / total, 6),
            "supported_unobserved_face_count": unobserved_supported,
            "supported_undecided_face_count": len(supported) - unobserved_supported,
            "shells": shells[:LISTED_SHELLS], "shells_listed": min(len(shells), LISTED_SHELLS),
        },
    }
