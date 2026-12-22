"""Labels for faces no view decided, taken from the shell they belong to.

A character is often built of shells: pieces of surface that share no edge with
one another, such as a boot, a shoulder plate or a cape. Cameras see the outside
of a shell and not the side that lies against the body, so part of almost every
shell gets no evidence from any view. When what the views show of a shell is
nearly all labelled, and labelled alike, the rest of that shell is taken to be
the same thing.

Shells are also a quick way for a person to say what is what: a character of
fourteen thousand faces may be sixty shells, and `labels_from_shells` turns a
label per shell into a label per face.

`shell_evidence` is an inference from the mesh's structure, not an observation. It is off
unless asked for, says how much it labelled, and never touches a face the views
decided. A shell that holds two things, such as a body with clothes modelled
into its surface, does not qualify; neither does one of which only a part was
masked.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.segmentation.labels import LABELS, UNKNOWN, LabelError

SHELL_LABEL_FILE_VERSION = "1.1"   # 1.1 adds "unit"; a file without it is of welded shells
# What a shell is: "welded" pieces join where their vertices lie at the same positions,
# "raw" pieces only where the mesh's faces share vertices.
SHELL_UNITS = ("welded", "raw")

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


def list_shells(components: Sequence[int], areas: Sequence[float],
                centers: Sequence[Sequence[float]] | None = None,
                groups: Sequence[str | None] | None = None) -> list[dict]:
    """Every shell with its number, size, where it lies and the vertex group most of
    its area is weighted to. A shell's number is that of `components`: shells are
    numbered in the order of their first face, so it holds for one mesh only."""
    total = sum(areas) or 1.0
    found: dict[int, dict] = {}
    for face, number in enumerate(components):
        entry = found.setdefault(number, {"faces": 0, "area": 0.0, "sum": [0.0, 0.0, 0.0],
                                          "groups": {}})
        entry["faces"] += 1
        entry["area"] += areas[face]
        if centers is not None:
            for axis in range(3):
                entry["sum"][axis] += centers[face][axis] * areas[face]
        if groups is not None and groups[face] is not None:
            entry["groups"][groups[face]] = entry["groups"].get(groups[face], 0.0) + areas[face]
    return [{
        "shell": number, "face_count": entry["faces"],
        "area_ratio": round(entry["area"] / total, 6),
        "center": ([round(value / entry["area"], 6) for value in entry["sum"]]
                   if centers is not None and entry["area"] else None),
        "dominant_vertex_group": (max(sorted(entry["groups"]), key=entry["groups"].get)
                                  if entry["groups"] else None),
    } for number, entry in sorted(found.items())]


def shell_label_template(object_name: str, components: Sequence[int],
                         unit: str = "welded") -> dict:
    """A shell label file with every shell unknown, for a person to fill in."""
    return {"schema_version": SHELL_LABEL_FILE_VERSION, "object": object_name,
            "unit": unit,
            "face_count": len(components), "shell_count": len(set(components)),
            "shells": {str(number): UNKNOWN for number in sorted(set(components))}}


def labels_from_shells(data: object, components: Sequence[int],
                       unit: str = "welded") -> dict:
    """A label per face from a label per shell.

    `{"shells": {"0": "body", "3": "clothing"}}`, with optional `face_count` and
    `shell_count` that must be those of this mesh. A shell not named, or named
    `unknown`, leaves its faces unknown: a shell that holds two things cannot
    be labelled this way. Returns `labels` and `labelled_shell_count`.
    """
    if not isinstance(data, dict) or not isinstance(data.get("shells"), dict):
        raise LabelError('A shell label file holds {"shells": {"<number>": "<label>"}}.')
    if data.get("unit", "welded") != unit:
        raise LabelError(f"The shell label file numbers {data.get('unit', 'welded')} shells; "
                         f"this run uses {unit} shells (--shell-unit).")
    numbers = set(components)
    for key, expected in (("face_count", len(components)), ("shell_count", len(numbers))):
        if data.get(key) is not None and data[key] != expected:
            raise LabelError(f"The shell label file is for a mesh with {key} {data[key]}; "
                             f"this one has {expected}.")
    by_shell: dict[int, str] = {}
    for key, label in data["shells"].items():
        if not isinstance(key, str) or not key.isdecimal() or int(key) not in numbers:
            raise LabelError(f"There is no shell {key!r}; shells are numbered 0 to "
                             f"{len(numbers) - 1}.")
        if label not in LABELS:
            raise LabelError(f"Shell {key}: unknown label {label!r}. "
                             f"Known: {', '.join(LABELS)}.")
        if int(key) in by_shell:
            raise LabelError(f"Shell {int(key)} is given twice.")
        by_shell[int(key)] = label
    labelled = sum(label != UNKNOWN for label in by_shell.values())
    if not labelled:
        raise LabelError("The shell label file labels no shell.")
    return {"labels": [by_shell.get(number, UNKNOWN) for number in components],
            "labelled_shell_count": labelled}


VOTE_OUTCOMES = ("decided", "not_enough_evidence", "labels_disagree")


@dataclass(frozen=True)
class VoteParameters:
    """Set on four real characters scored against their authors' objects (2026-12-22,
    docs/SEGMENTATION.md): with these, at most 2.2 % of what a vote labelled was wrong on
    each; the earlier 0.05 and 0.8 got up to 24 % wrong. Chosen for few wrong labels: a
    shell left unknown goes to a person, a wrong one passes unnoticed."""
    min_decided_share: float = 0.2    # of the shell's area, the share the views gave a label
    min_agreement: float = 0.99       # of that, the share with the same label

    def problems(self) -> list[str]:
        return [f"{name} must be above 0 and at most 1" for name, value in asdict(self).items()
                if not 0.0 < value <= 1.0]

    def as_dict(self) -> dict:
        return asdict(self)


def shell_vote(fused: Mapping, components: Sequence[int], areas: Sequence[float],
               parameters: VoteParameters | None = None) -> dict:
    """One label per shell, decided by what the views say of it.

    For a mesh of which someone has said that every shell is one thing. A shell
    gets the label most of its labelled area has, when enough of it is labelled
    and the labels agree; then all its faces have that label, also the few the
    views labelled otherwise. Any other shell is left unknown as a whole: half a
    label on a thing that is one thing is no label.

    Returns `labels`, `probabilities`, `by_shell` (the label of every shell,
    `unknown` where none was decided) and `summary`.
    """
    parameters = parameters or VoteParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    given = list(fused["labels"])
    if not len(given) == len(fused["probabilities"]) == len(components) == len(areas):
        raise ValueError("Labels, probabilities, components and areas must cover the same faces.")
    members: dict[int, list[int]] = {}
    for face, number in enumerate(components):
        members.setdefault(number, []).append(face)
    total = sum(areas) or 1.0
    labels = [UNKNOWN] * len(given)
    probabilities: list[dict[str, float] | None] = [None] * len(given)
    by_shell: dict[int, str] = {}
    shells, overruled, dropped = [], [], []
    for number, faces in sorted(members.items()):
        area = sum(areas[face] for face in faces)
        by_label: dict[str, float] = {}
        for face in faces:
            if given[face] != UNKNOWN:
                by_label[given[face]] = by_label.get(given[face], 0.0) + areas[face]
        decided = sum(by_label.values())
        best = max(sorted(by_label), key=by_label.get) if by_label else None
        agreement = by_label[best] / decided if decided else 0.0
        if not decided or not area or decided < parameters.min_decided_share * area:
            outcome = "not_enough_evidence"
        elif agreement < parameters.min_agreement:
            outcome = "labels_disagree"
        else:
            outcome = "decided"
        by_shell[number] = best if outcome == "decided" else UNKNOWN
        for face in faces:
            if outcome == "decided":
                labels[face] = best
                probabilities[face] = {best: round(agreement, 6)}
                if given[face] not in (UNKNOWN, best):
                    overruled.append(face)
            elif given[face] != UNKNOWN:
                dropped.append(face)
        shells.append({
            "shell": number, "face_count": len(faces), "area_ratio": round(area / total, 6),
            "decided_share": round(decided / area, 6) if area else 0.0,
            "agreement": round(agreement, 6), "label": best, "outcome": outcome})

    def share(faces) -> float:
        return round(sum(areas[face] for face in faces) / total, 6)

    won = [shell for shell in shells if shell["outcome"] == "decided"]
    listed = sorted(shells, key=lambda shell: (-shell["area_ratio"], shell["shell"]))
    return {
        "labels": labels, "probabilities": probabilities, "by_shell": by_shell,
        "summary": {
            "parameters": parameters.as_dict(),
            "shell_count": len(shells),
            "shells_by_outcome": {name: sum(shell["outcome"] == name for shell in shells)
                                  for name in VOTE_OUTCOMES},
            "decided_area_ratio": round(sum(shell["area_ratio"] for shell in won), 6),
            # Faces the views labelled otherwise than their shell was decided.
            "overruled_face_count": len(overruled), "overruled_area_ratio": share(overruled),
            # Faces the views labelled in a shell that was left unknown.
            "dropped_face_count": len(dropped), "dropped_area_ratio": share(dropped),
            "shells": listed[:LISTED_SHELLS], "shells_listed": min(len(shells), LISTED_SHELLS),
        },
    }

