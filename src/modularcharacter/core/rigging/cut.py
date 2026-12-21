"""Where to cut a mesh so that a piece of cloth comes free of what it is fused to.

Scanned and generated characters are often one surface: the lining of a skirt
runs on into the trousers, the side of a cape into a sleeve. Between two such
parts that move differently the faces stretch whatever their weights are. Cutting
gives each face to one side. Nothing moves and no face is added or removed; the
vertices along the cut exist twice, at one place. Standard library only.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

FREE_SHARE = 0.25  # cloth that follows its own bones less than this stays attached


def cloth_faces(
    faces: Sequence[Sequence[int]], cloth: Collection[int], own_share: Mapping[int, float],
) -> tuple[set[int], set[int]]:
    """Faces that go with the cloth, and all faces that a cut has to give to a side.

    `own_share` is how much of each cloth vertex's weight is on the cloth's own
    bones. A face between cloth and body goes where most of its corners are. Where
    the cloth is fastened its share is small and the faces are left alone.
    """
    ours, contested = set(), set()
    for number, face in enumerate(faces):
        inside = [index for index in face if index in cloth]
        if len(inside) == len(face):
            ours.add(number)
        elif inside and max(own_share.get(index, 0.0) for index in inside) > FREE_SHARE:
            contested.add(number)
            if 2 * len(inside) > len(face):
                ours.add(number)
    return ours, contested
