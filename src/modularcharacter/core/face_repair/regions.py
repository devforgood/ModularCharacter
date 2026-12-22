"""Canonical face regions on a mesh, from landmarks found in renders of the head.

Standard library only. The renders, the pixel-to-face maps and the landmark
model run elsewhere (scripts/blender_face.py, scripts/blender_segment.py,
scripts/face_landmarks.py); this module places the head, and fuses what the
views say about each face of the mesh into one region per face.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

REGIONS = ("face_skin", "eyebrow_left", "eyebrow_right", "eye_left", "eye_right",
           "iris_left", "iris_right", "lips")
UNKNOWN = "unknown"
# Head views: front, both sides and both three-quarter views. Left is the character's left.
FACE_VIEWS = ("front", "front_left", "front_right", "left", "right")
HEAD_DEPTH = 0.165           # centre of the view below the top, as a share of the height
CROWN = 0.13                 # what lies above this is head or worn on it, not a raised arm
HEAD_FRAME = 0.3             # side of the square a view shows, as a share of the height


def head_frame_from_top(points: Sequence[Sequence[float]]) -> dict | None:
    """Where to look for the head without a rig: 16.5 % of the height below the top,
    above it the middle of the vertices of the top 13 % (arms held out in T-pose lie
    lower), in a view 30 % of the height wide. Loose on purpose: ears, a hat or a
    crest raise the top."""
    if not points:
        return None
    top = max(point[2] for point in points)
    height = top - min(point[2] for point in points)
    if height <= 0.0:
        return None
    crown = [point for point in points if point[2] >= top - CROWN * height]
    x, y = (sorted(point[axis] for point in crown)[len(crown) // 2] for axis in (0, 1))
    return {"center": [x, y, top - HEAD_DEPTH * height],
            "size": HEAD_FRAME * height, "height": height, "method": "top_of_mesh"}


@dataclass(frozen=True)
class RegionParameters:
    """Uncalibrated."""
    fill_rounds: int = 3           # how many faces deep a hole nobody saw is filled
    min_visible_pixels: int = 4    # in all views with a face together; fewer is no observation
    min_share: float = 0.5         # of those pixels, the share inside the region's masks
    min_faces: int = 3             # a region of fewer mesh faces counts as not found
    max_conflict_ratio: float = 0.1   # of the labelled faces, those two views name differently

    def problems(self) -> list[str]:
        found = []
        if self.min_visible_pixels < 1 or self.min_faces < 1:
            found.append("min_visible_pixels and min_faces must be at least 1")
        if not 0.0 < self.min_share <= 1.0 or not 0.0 <= self.max_conflict_ratio <= 1.0:
            found.append("min_share and max_conflict_ratio must be shares between 0 and 1")
        if self.fill_rounds < 0:
            found.append("fill_rounds must not be negative")
        return found

    def as_dict(self) -> dict:
        return asdict(self)


def fuse_regions(face_count: int, views: Sequence[Mapping],
                 parameters: RegionParameters | None = None) -> dict:
    """One region per mesh face, from what every view in which a face was found shows.

    `views` hold `name`, `detected`, `visible` ([face, pixels] pairs) and `masks`
    ({region, faces: [face, pixels] pairs}). A view without a detected face says
    nothing, and a view that does not show a mesh face says nothing about it:
    neither counts against a region. Returns `labels`, `shares` (of a face's
    visible pixels, those in its region) and `conflicts`, the faces two views
    each give, by their own majority, to different regions, and `unseen`, the faces
    with too few pixels to say anything.
    """
    parameters = parameters or RegionParameters()
    if parameters.problems():
        raise ValueError("; ".join(parameters.problems()))
    seen = [0] * face_count
    votes: list[dict[str, int]] = [{} for _ in range(face_count)]
    choices: list[set[str]] = [set() for _ in range(face_count)]
    for view in views:
        if not view["detected"]:
            continue
        visible = dict(view["visible"])
        for face, pixels in visible.items():
            seen[face] += pixels
        here: dict[int, dict[str, int]] = {}
        for mask in view["masks"]:
            if mask["region"] not in REGIONS:
                raise ValueError(f"Unknown face region: {mask['region']}")
            for face, pixels in mask["faces"]:
                votes[face][mask["region"]] = votes[face].get(mask["region"], 0) + pixels
                here.setdefault(face, {})[mask["region"]] = pixels
        for face, counted in here.items():
            best = max(sorted(counted), key=counted.get)
            if (visible.get(face, 0) >= parameters.min_visible_pixels
                    and counted[best] >= parameters.min_share * visible[face]):
                choices[face].add(best)
    labels, shares = [UNKNOWN] * face_count, [0.0] * face_count
    for face, counted in enumerate(votes):
        if not counted or seen[face] < parameters.min_visible_pixels:
            continue
        best = max(sorted(counted), key=counted.get)
        share = min(1.0, counted[best] / seen[face])
        if share >= parameters.min_share:
            labels[face], shares[face] = best, share
    return {"labels": labels, "shares": shares,
            "conflicts": [face for face, found in enumerate(choices) if len(found) > 1],
            "unseen": [count < parameters.min_visible_pixels for count in seen]}


def fill_unseen(fused: Mapping, polygons: Sequence[Sequence[int]], rounds: int = 3) -> dict:
    """Give a face no view showed the region that most of the faces around it have.

    On a dense mesh many faces are smaller than a pixel. Only those are filled, from
    faces that share an edge, a few faces deep; a face that was seen keeps its answer,
    also when that is `unknown`. Returns the result with `filled`, the faces changed.
    """
    around: dict[tuple[int, int], list[int]] = {}
    for face, polygon in enumerate(polygons):
        for first, second in zip(polygon, (*polygon[1:], polygon[0]), strict=True):
            around.setdefault((min(first, second), max(first, second)), []).append(face)
    beside: list[set[int]] = [set() for _ in polygons]
    for faces in around.values():
        for face in faces:
            beside[face].update(other for other in faces if other != face)
    labels, shares, filled = list(fused["labels"]), list(fused["shares"]), []
    for _ in range(rounds):
        found = {}
        for face, unseen in enumerate(fused["unseen"]):
            if not unseen or labels[face] != UNKNOWN or not beside[face]:
                continue
            counts: dict[str, int] = {}
            for other in beside[face]:
                counts[labels[other]] = counts.get(labels[other], 0) + 1
            best = max(sorted(counts), key=counts.get)
            if best != UNKNOWN and counts[best] * 2 > len(beside[face]):
                found[face] = best
        if not found:
            break
        for face, label in found.items():
            labels[face] = label
        filled += found
    return {**fused, "labels": labels, "shares": shares, "filled": sorted(filled)}


def summarize_regions(fused: Mapping, areas: Sequence[float],
                      centers: Sequence[Sequence[float]], views: Sequence[Mapping],
                      parameters: RegionParameters | None = None) -> dict:
    """What was found of every region, and why a person should look.

    Where the regions lie on the mesh is checked against anatomy, which does not
    depend on the landmark model: the character's left is +X of its right when it
    faces -Y, and brows lie above eyes above lips. A face "found" on armour fails it.
    """
    parameters = parameters or RegionParameters()
    labels = fused["labels"]
    detected = [view for view in views if view["detected"]]
    regions, middle = {}, {}
    for region in REGIONS:
        faces = [face for face, label in enumerate(labels) if label == region]
        area = sum(areas[face] for face in faces)
        if faces and area > 0.0:
            middle[region] = tuple(sum(centers[face][axis] * areas[face] for face in faces) / area
                                   for axis in range(3))
        members = set(faces)
        regions[region] = {
            "face_count": len(faces), "area": round(area, 8),
            "center": [round(value, 6) for value in middle[region]] if region in middle else None,
            "agreement": agreement(faces, fused, areas),
            "views": [view["name"] for view in detected if any(
                mask["region"] == region and any(face in members for face, _ in mask["faces"])
                for mask in view["masks"])]}
    reasons = []
    if not detected:
        reasons.append("face_not_found")
    else:
        if not any(view["name"] == "front" for view in detected):
            reasons.append("face_not_found_in_front")
        if len(detected) < 2:
            reasons.append("face_found_in_one_view")
        if any(entry["face_count"] < parameters.min_faces for entry in regions.values()):
            reasons.append("region_missing")
        if misplaced(middle):
            reasons.append("regions_out_of_place")
        labelled = sum(label != UNKNOWN for label in labels)
        if labelled and len(fused["conflicts"]) > parameters.max_conflict_ratio * labelled:
            reasons.append("views_disagree")
    return {"parameters": parameters.as_dict(), "regions": regions,
            "missing": [name for name, entry in regions.items()
                        if entry["face_count"] < parameters.min_faces],
            "misplaced": misplaced(middle),
            "labelled_face_count": sum(label != UNKNOWN for label in labels),
            "filled_face_count": len(fused.get("filled", ())),
            "conflicting_face_count": len(fused["conflicts"]),
            "detected_views": [view["name"] for view in detected],
            "review_reasons": reasons}


def agreement(faces: Sequence[int], fused: Mapping, areas: Sequence[float]) -> float | None:
    """Area mean of the shares of the faces some view showed."""
    filled = set(fused.get("filled", ()))
    seen = [face for face in faces if face not in filled]
    area = sum(areas[face] for face in seen)
    return (round(sum(fused["shares"][face] * areas[face] for face in seen) / area, 6)
            if area > 0.0 else None)


def misplaced(middle: Mapping[str, Sequence[float]]) -> list[str]:
    """The pairs of regions that do not lie to each other as in a face."""
    found = []
    for part in ("eyebrow", "eye", "iris"):
        left, right = middle.get(f"{part}_left"), middle.get(f"{part}_right")
        if left and right and left[0] <= right[0]:
            found.append(f"{part}_left is not on the left of {part}_right")
    for side in ("left", "right"):
        for upper, lower in ((f"eyebrow_{side}", f"eye_{side}"), (f"eye_{side}", "lips")):
            if upper in middle and lower in middle and middle[upper][2] <= middle[lower][2]:
                found.append(f"{upper} is not above {lower}")
    return found
