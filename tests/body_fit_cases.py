"""A tube that stands for a body: the torso at its low end, the arm at its high end, and the
arm off the template by SHIFT."""
from __future__ import annotations

import math

RINGS, SIDES = 25, 12
SHIFT = (0.02, 0.0, 0.03)
TEMPLATE_SHA = "c" * 64
PLACES = {"torso": [(0, 0), (0, 4), (0, 8), (4, 2), (8, 0), (8, 6)],
          "arm": [(20, 0), (20, 4), (24, 8), (24, 2)]}


def template_points() -> list[tuple[float, float, float]]:
    return [(0.15 * math.cos(2 * math.pi * side / SIDES),
             0.15 * math.sin(2 * math.pi * side / SIDES), 0.1 * ring)
            for ring in range(RINGS) for side in range(SIDES)] + [
                (0.0, 0.0, 0.0), (0.0, 0.0, 0.1 * (RINGS - 1))]


def source_points() -> list[tuple[float, float, float]]:
    return [tuple(value - move for value, move in zip(point, SHIFT, strict=True))
            if index >= 14 * SIDES and index != RINGS * SIDES else point
            for index, point in enumerate(template_points())]


def polygons() -> list[tuple[int, ...]]:
    found = [(ring * SIDES + side, ring * SIDES + (side + 1) % SIDES,
              (ring + 1) * SIDES + (side + 1) % SIDES, (ring + 1) * SIDES + side)
             for ring in range(RINGS - 1) for side in range(SIDES)]
    low, high, last = RINGS * SIDES, RINGS * SIDES + 1, (RINGS - 1) * SIDES
    return found + [face for side in range(SIDES) for face in (
        (low, (side + 1) % SIDES, side), (high, last + side, last + (side + 1) % SIDES))]


def triangles() -> list[tuple[int, int, int]]:
    return [(face[0], face[i], face[i + 1]) for face in polygons()
            for i in range(1, len(face) - 1)]


def edges(faces) -> list[tuple[int, int]]:
    return sorted({tuple(sorted(pair)) for face in faces
                   for pair in zip(face, (*face[1:], face[0]), strict=True)})


def profile() -> dict:
    points = template_points()
    return {
        "schema_version": "1.0", "template_id": "tube", "template_version": "1",
        "asset": {"asset_id": "tube-template", "sha256": TEMPLATE_SHA},
        "coordinate_system": "blender_z_up_neg_y_forward", "unit_scale": 0.01,
        "canonical_orientation": {"up_axis": "Z", "forward_axis": "-Y", "handedness": "right"},
        "regions": [{"region_id": name, "surface_area": 1.0, "face_indices": [],
                     "vertex_indices": []} for name in ("arm", "torso", "head")],
        # In centimetres, as unit_scale says.
        "landmarks": [{"landmark_id": f"{name}-{number}", "name": f"{name} {number}",
                       "position": [value * 100 for value in points[ring * SIDES + side]],
                       "confidence": 1.0, "region_ids": [name]}
                      for name, places in PLACES.items()
                      for number, (ring, side) in enumerate(places)]}


def request() -> dict:
    return {
        "schema_version": "1.0",
        "landmarks": {f"{name}-{number}": {"vertex_index": ring * SIDES + side, "confidence": 1.0}
                      for name, places in PLACES.items()
                      for number, (ring, side) in enumerate(places)},
        "region_adjacency": [["torso", "arm"]],
        "limits": {"falloff_radius": 1.1, "max_displacement": 0.05,
                   "max_residual_spread": 0.005, "max_rms_error": 0.005}}


def assessment(source_sha256: str, arm: str = "partial") -> dict:
    def region(name: str, status: str) -> dict:
        return {"region_id": name, "status": status, "expected_area": 1.0, "observed_area": 0.5,
                "clothing_occluded_area": 0.0, "intentionally_internal_area": 0.0,
                "unexplained_missing_area": 0.5, "coverage_ratio": 0.5, "confidence": 1.0,
                "evidence": [{"kind": "manual_annotation", "source": "test"}]}
    return {"schema_version": "1.0",
            "source": {"asset_id": "asset-tube", "sha256": source_sha256},
            "reference": {"kind": "body_template", "id": "tube", "sha256": TEMPLATE_SHA},
            "regions": [region("torso", "complete"), region("arm", arm)],
            "summary": {"region_count": 2, "review_required": True, "review_reasons": []}}
