"""Generated meshes with known face labels for the segmentation tests.

Plain data, so the same mesh is used by tests that run without Blender and by
tests/blender/make_segmentation_fixture.py, which turns it into a Blender object.
"""
from __future__ import annotations

import math
import random

RINGS, COLUMNS = 20, 24
SHORTS_TOP, SHIRT_HEM = 5, 12      # rings below 5 and from 12 up are clothing
STRAP_COLUMN = 5                   # a strap one quad wide joins shorts and shirt
QUAD_RINGS = (0, 1)                # left as quads; the rest is triangles


def tube(*, seam: bool = True, jitter: float = 0.2, seed: int = 7) -> dict:
    """An upright tube: a torso wearing shorts, a shirt and a strap between them,
    all one surface, with a separate small accessory beside it.

    With `seam` the tube is a strip whose first and last columns stand in the same
    place without sharing vertices, as at a UV seam. Returns positions, polygons,
    the true label of every face and each face's (ring, column), or None for the
    accessory.
    """
    rng = random.Random(seed)
    offsets = [[(rng.uniform(-jitter, jitter), rng.uniform(-jitter, jitter))
                for _ in range(COLUMNS)] for _ in range(RINGS + 1)]
    width = COLUMNS + 1 if seam else COLUMNS
    positions = []
    for ring in range(RINGS + 1):
        for column in range(width):
            turn, lift = offsets[ring][column % COLUMNS]
            angle = 2.0 * math.pi * (column % COLUMNS + turn) / COLUMNS
            edge = ring in (0, RINGS, SHORTS_TOP, SHIRT_HEM)   # garment edges run level
            height = 0.5 + (ring + (0.0 if edge else lift)) / RINGS
            positions.append((0.2 * math.cos(angle), 0.2 * math.sin(angle), height))
    polygons, where, truth = [], [], []
    for ring in range(RINGS):
        for column in range(COLUMNS):
            a = ring * width + column
            b = ring * width + (column + 1) % width
            c, d = b + width, a + width
            if ring in QUAD_RINGS:
                faces = [(a, b, c, d)]
            elif (ring + column) % 2:
                faces = [(a, b, c), (a, c, d)]
            else:
                faces = [(a, b, d), (b, c, d)]
            clothed = (ring < SHORTS_TOP or ring >= SHIRT_HEM or column == STRAP_COLUMN)
            for face in faces:
                polygons.append(face)
                where.append((ring, column))
                truth.append("clothing" if clothed else "body")
    # The accessory: an octahedron that shares nothing with the tube.
    first = len(positions)
    for x, y, z in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
        positions.append((0.4 + 0.03 * x, 0.03 * y, 1.0 + 0.03 * z))
    for a, b, c in ((0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4),
                    (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)):
        polygons.append((first + a, first + b, first + c))
        where.append(None)
        truth.append("accessory")
    return {"positions": positions, "polygons": polygons, "truth": truth, "where": where}


NOISE = ((8, 15), (16, 3), (2, 10), (17, 18), (9, 0))   # single wrong faces far from an edge
UNKNOWN_PATCH = ((15, 9), (15, 10), (16, 9))            # faces nothing is known about


def ragged(mesh: dict, *, chance: float = 0.3, seed: int = 11) -> list[str]:
    """The true labels as a careless labelling would give them: teeth along the
    garment edges, a few stray faces, a patch left unknown. The strap and the
    accessory are labelled right."""
    rng = random.Random(seed)
    labels = list(mesh["truth"])
    other = {"body": "clothing", "clothing": "body"}
    strayed = set()
    for face, spot in enumerate(mesh["where"]):
        if spot is None:
            continue
        ring, column = spot
        near_strap = abs(column - STRAP_COLUMN) <= 1
        if ring in (SHORTS_TOP - 1, SHORTS_TOP, SHIRT_HEM - 1, SHIRT_HEM) and not near_strap:
            if rng.random() < chance:
                labels[face] = other[labels[face]]
        elif spot in NOISE and spot not in strayed:
            strayed.add(spot)
            labels[face] = other[labels[face]]
        elif spot in UNKNOWN_PATCH:
            labels[face] = "unknown"
    return labels


def strap_faces(mesh: dict) -> list[int]:
    return [face for face, spot in enumerate(mesh["where"])
            if spot is not None and spot[1] == STRAP_COLUMN and SHORTS_TOP <= spot[0] < SHIRT_HEM]


SEED_RINGS = {2: "clothing", 8: "body", 16: "clothing"}   # one ring each of shorts, skin, shirt


def seeds(mesh: dict) -> list[str]:
    """What someone who painted three bands around the tube and the accessory would
    hand over: those faces with their true label, every other face unknown."""
    return [label if spot is None or (spot[0] in SEED_RINGS and spot[1] != STRAP_COLUMN)
            else "unknown"
            for label, spot in zip(mesh["truth"], mesh["where"], strict=True)]
