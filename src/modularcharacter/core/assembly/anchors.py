"""Anchors: where a part without skin weights is attached (docs/ASSEMBLY.md).

A skinned part is placed by its binding to the shared skeleton. A rigid part, such
as a helmet, a scabbard or a buckle, has no such binding, and nothing in its file
says where it belongs. An anchor is a person's statement of that: one bone of the
target skeleton, and the transform that takes the part's own coordinates there.
Nothing here derives, completes or corrects one from the shape or name of a part.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import multiply

ANCHORS_SCHEMA_VERSION = "1.0"
BONE_ANCHOR = "bone"
SPACES = ("bone", "scene")
# The axes of a transform may miss right angles by this much (the cosine between
# them): numbers typed with three decimals pass, a sheared transform does not.
SHEAR_TOLERANCE = 1e-3
_DOCUMENT_KEYS = {"schema_version", "target_skeleton_profile_id", "anchors"}
_ANCHOR_KEYS = {"part_id", "bone", "space", "transform", "note"}
_REQUIRED_KEYS = _ANCHOR_KEYS - {"note"}

Matrix = Sequence[Sequence[float]]


class AnchorError(ValueError):
    """An anchor file that cannot be used as it is."""


def _column(matrix: Matrix, column: int) -> list[float]:
    return [matrix[row][column] for row in range(3)]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _cross(a: Sequence[float], b: Sequence[float]) -> list[float]:
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(vector: Sequence[float]) -> list[float]:
    length = math.sqrt(_dot(vector, vector))
    return [value / length for value in vector]


def _without(vector: Sequence[float], axis: Sequence[float]) -> list[float]:
    """`vector` less its share along the unit vector `axis`."""
    share = _dot(vector, axis)
    return [value - share * along for value, along in zip(vector, axis, strict=True)]


def _from_columns(columns: Sequence[Sequence[float]], origin: Sequence[float]) -> list[list[float]]:
    return [[columns[0][row], columns[1][row], columns[2][row], origin[row]]
            for row in range(3)] + [[0.0, 0.0, 0.0, 1.0]]


def transform_problem(matrix: Any) -> str | None:
    """Why a value is no transform an object can have; None when it is one.

    An object can be moved, turned and scaled. It cannot be sheared, and a mirrored
    one would come out with its faces inside out.
    """
    if not (isinstance(matrix, list) and len(matrix) == 4
            and all(isinstance(row, list) and len(row) == 4 for row in matrix)):
        return "is not four rows of four numbers"
    if not all(isinstance(value, (int, float)) and not isinstance(value, bool)
               and math.isfinite(value) for row in matrix for value in row):
        return "holds something that is not a finite number"
    if list(matrix[3]) != [0, 0, 0, 1]:
        return "does not end in the row 0, 0, 0, 1 (rows first, translation last in each row)"
    axes = [_column(matrix, column) for column in range(3)]
    if min(math.sqrt(_dot(axis, axis)) for axis in axes) < 1e-9:
        return "flattens the part: one of its axes has no length"
    x, y, z = map(_unit, axes)
    if max(abs(_dot(x, y)), abs(_dot(y, z)), abs(_dot(z, x))) > SHEAR_TOLERANCE:
        return "is sheared: its axes are not at right angles"
    if _dot(_cross(x, y), z) < 0:
        return "mirrors the part"
    return None


def parse_anchors(document: Any, target_profile_id: str) -> dict[str, dict[str, Any]]:
    """The anchors of an anchor file (schemas/attachment-anchors.schema.json), by part ID.

    Everything has to be said and nothing may be said that is not understood: a
    misspelt entry must not become a default. The file names the skeleton its bones
    are of, because the same bone name rests elsewhere in another one.
    """
    if not isinstance(document, Mapping):
        raise AnchorError("it is not a JSON object")
    if document.get("schema_version") != ANCHORS_SCHEMA_VERSION:
        raise AnchorError(f"schema_version is {document.get('schema_version')!r}, "
                          f"expected {ANCHORS_SCHEMA_VERSION!r}")
    if unknown := sorted(set(document) - _DOCUMENT_KEYS):
        raise AnchorError("unknown entries " + ", ".join(unknown))
    if document.get("target_skeleton_profile_id") != target_profile_id:
        raise AnchorError(f"it is for skeleton {document.get('target_skeleton_profile_id')}, "
                          f"and the target is {target_profile_id}")
    listed = document.get("anchors")
    if not isinstance(listed, list) or not listed:
        raise AnchorError("it lists no anchors")
    anchors: dict[str, dict[str, Any]] = {}
    for number, anchor in enumerate(listed, 1):
        if not isinstance(anchor, Mapping):
            raise AnchorError(f"anchor {number} is not a JSON object")
        if missing := sorted(_REQUIRED_KEYS - set(anchor)):
            raise AnchorError(f"anchor {number} does not say " + ", ".join(missing))
        if unknown := sorted(set(anchor) - _ANCHOR_KEYS):
            raise AnchorError(f"anchor {number} has unknown entries " + ", ".join(unknown))
        for key in ("part_id", "bone"):
            if not isinstance(anchor[key], str) or not anchor[key]:
                raise AnchorError(f"anchor {number}: {key} is not a name")
        if anchor["space"] not in SPACES:
            raise AnchorError(f"anchor {number}: space is {anchor['space']!r}, "
                              "expected bone or scene")
        if not isinstance(anchor.get("note"), (str, type(None))):
            raise AnchorError(f"anchor {number}: note is not a text")
        if problem := transform_problem(anchor["transform"]):
            raise AnchorError(f"anchor {number}: transform {problem}")
        if anchor["part_id"] in anchors:
            raise AnchorError(f"{anchor['part_id']} has more than one anchor")
        anchors[anchor["part_id"]] = {
            "bone": anchor["bone"], "space": anchor["space"],
            "transform": [[float(value) for value in row] for row in anchor["transform"]],
            "note": anchor.get("note")}
    return anchors


def bone_frame(rest: Matrix) -> list[list[float]]:
    """The space an anchor with space `bone` is given in: the bone's origin at rest and
    its axes, unit length and at right angles, in scene units.

    Y runs along the bone, as in Blender; X is the bone's own as far as it is at right
    angles to Y, and Z follows from the two. The scale a rig is stored at (centimetres
    under an armature at 0.01) is in the length of the axes and so changes nothing.
    """
    y = _unit(_column(rest, 1))
    x = _unit(_without(_column(rest, 0), y))
    return _from_columns([x, y, _cross(x, y)], _column(rest, 3))


def scene_transform(anchor: Mapping[str, Any], rest_matrices: Mapping[str, Matrix]
                    ) -> list[list[float]]:
    """Where the anchor puts the part's own coordinates in the scene, at rest.

    `rest_matrices` has the scene-space rest transforms of the skeleton's deform bones.
    What `SHEAR_TOLERANCE` let pass is taken out, so that an object can have the result.
    """
    given = anchor["transform"]
    axes = [_column(given, column) for column in range(3)]
    lengths = [math.sqrt(_dot(axis, axis)) for axis in axes]
    x = _unit(axes[0])
    y = _unit(_without(axes[1], x))
    columns = [[value * length for value in axis]
               for axis, length in zip((x, y, _cross(x, y)), lengths, strict=True)]
    matrix = _from_columns(columns, _column(given, 3))
    if anchor["space"] == "bone":
        matrix = multiply(bone_frame(rest_matrices[anchor["bone"]]), matrix)
    return [[round(value, 9) + 0.0 for value in row] for row in matrix]
