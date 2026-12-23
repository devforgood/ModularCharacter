"""What an object's scale and a skeleton's roots say before an engine reads them.

Measured and reported, never corrected: a mirrored mesh or a skeleton with two roots
is what the source holds. Standard library only.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

UNIFORM_TOLERANCE = 1e-4  # axes may differ by this share of the largest and count as one scale


def scale_findings(scale: Sequence[float]) -> list[str]:
    """`mirrored` and `non_uniform`, as far as they hold for an object's scale.

    Mirrored is an odd number of negative axes: the faces turn inside out once the
    scale is applied, which an FBX exporter does. Two negative axes are a rotation.
    """
    found = []
    if sum(1 for value in scale if value < 0) % 2:
        found.append("mirrored")
    sizes = [abs(value) for value in scale]
    if max(sizes) - min(sizes) > UNIFORM_TOLERANCE * max(sizes):
        found.append("non_uniform")
    return found


def root_bones(bones: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """The bones without a parent: all of them, and those left with deform bones only.

    An export with deform bones only keeps a deform bone and every bone above it, so a
    root with no deform bone under it is not written.
    """
    parents = {bone["name"]: bone["parent"] for bone in bones}
    kept: set[str] = set()
    for bone in bones:
        name = bone["name"] if bone["use_deform"] else None
        while name is not None and name not in kept:
            kept.add(name)
            name = parents[name]
    roots = sorted(name for name, parent in parents.items() if parent is None)
    return {"root_bones": roots, "deform_root_bones": [name for name in roots if name in kept]}
