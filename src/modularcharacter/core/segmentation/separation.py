"""Planning the separation of one labelled mesh into one mesh per label.

Works on plain index data and runs without Blender. Nothing here moves or
closes anything: it says which faces go where, and which open edges each part
will have because of the separation as against the ones the source already had.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.inspection.topology import polygon_edges, weld_by_position
from modularcharacter.core.segmentation.labels import LABELS, UNKNOWN, check_labels

EXTRACTION_METHOD = "segmentation"
# Every label is also a part category of schemas/part.schema.json.
CATEGORY_OF_LABEL = {label: label for label in LABELS}
MATERIAL_SPLIT_WARNING = "Splitting by material opened "
LABEL_SPLIT_WARNING = "Separating by label opened "


def plan_separation(positions: Sequence[Sequence[float]], polygons: Sequence[Sequence[int]],
                    labels: Sequence[str], weld_tolerance: float) -> list[dict[str, Any]]:
    """One entry per label that has faces, in the order of `LABELS`.

    An edge counts once per place: vertices a format duplicated at a UV or
    normal seam are welded by position first. For a part, an edge with exactly
    one of its faces is open. It is `cut` when the mesh had other faces on that
    edge, which went to another part, and `source` when it was open already.
    """
    labels = check_labels(labels, len(polygons))
    mapping = weld_by_position([tuple(point) for point in positions], weld_tolerance)
    on_edge: dict[tuple[int, int], dict[str, int]] = {}
    for polygon, label in zip(polygons, labels, strict=True):
        for edge in set(polygon_edges([mapping[index] for index in polygon])):
            counts = on_edge.setdefault(edge, {})
            counts[label] = counts.get(label, 0) + 1
    parts = []
    for label in LABELS:
        faces = [index for index, found in enumerate(labels) if found == label]
        if not faces:
            continue
        cut = source = 0
        for counts in on_edge.values():
            if counts.get(label) == 1:
                if sum(counts.values()) > 1:
                    cut += 1
                else:
                    source += 1
        parts.append({
            "label": label, "faces": faces, "face_count": len(faces),
            "vertex_count": len({vertex for face in faces for vertex in polygons[face]}),
            "cut_boundary_edge_count": cut, "source_boundary_edge_count": source})
    return parts


def part_segmentation(*, label: str, method: str, model: str | None, source_object: str,
                      label_source: str, boundary_refinement: str, base: str,
                      source_boundary_edge_count: int, review_reasons: Sequence[str],
                      checks: Mapping[str, Mapping[str, Any]],
                      not_checked: Sequence[str],
                      confidence: float | None = None) -> dict[str, Any]:
    """The `segmentation` object of the record of a part that was cut out by label.

    The edges the separation opened are in the record's
    `geometry.cut_boundary_edge_count`, as for a split by material; they are not
    repeated here.
    """
    reasons = list(review_reasons)
    if label == UNKNOWN:
        reasons.append("unknown_label")
    return {
        "method": method, "model": model,
        # The score of the whole segmentation, not of this part alone.
        "confidence": confidence,
        "review_required": bool(reasons), "review_reasons": reasons,
        "mask_domain": "face", "label": label, "source_object": source_object,
        "label_source": label_source, "boundary_refinement": boundary_refinement,
        "base": base, "source_boundary_edge_count": source_boundary_edge_count,
        "preservation": {
            "result": "failed" if any(check["result"] == "failed"
                                      for check in checks.values()) else "passed",
            "checks": sorted(checks), "not_checked": list(not_checked)},
    }


def finish_part_record(record: dict[str, Any], segmentation: Mapping[str, Any]) -> dict[str, Any]:
    """Turn a record built as for an extracted part into that of a segmented one."""
    label = segmentation["label"]
    record["category"] = CATEGORY_OF_LABEL[label]
    record["category_source"] = {"method": EXTRACTION_METHOD, "rule": None}
    record["segmentation"] = dict(segmentation)
    record["warnings"] = [
        LABEL_SPLIT_WARNING + warning[len(MATERIAL_SPLIT_WARNING):]
        if warning.startswith(MATERIAL_SPLIT_WARNING) else warning
        for warning in record["warnings"]]
    return record
