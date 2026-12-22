"""Topology-only segmentation of one mesh: analyse it, smooth a labelling given
for it, measure the boundary before and after, and say whether a person must look.

No model takes part. Where the labels come from is the caller's business.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.inspection.topology import topology_stats, weld_by_position
from modularcharacter.core.segmentation.boundary import boundary_metrics, irregularity_change
from modularcharacter.core.segmentation.graph import FaceGraph, build_face_graph, component_summary
from modularcharacter.core.segmentation.labels import LABELS, UNKNOWN, label_counts
from modularcharacter.core.segmentation.refinement import RefinementParameters, refine_labels

LISTED_COMPONENTS = 20


@dataclass(frozen=True)
class ReviewThresholds:
    """When a labelling is not accepted without a person looking. Uncalibrated."""
    max_unknown_area_ratio: float = 0.02
    max_inferred_area_ratio: float = 0.05
    max_changed_area_ratio: float = 0.2
    max_conflicting_area_ratio: float = 0.02   # faces two views label differently
    max_silhouette_mismatch: float = 0.01      # of a view's pixels, render against face map

    def as_dict(self) -> dict:
        return asdict(self)


def analyze_mesh(mesh: Mapping, weld_tolerance: float) -> tuple[FaceGraph, dict]:
    """The face graph of a mesh and what its topology says about splitting it.

    `mesh` has `positions` and `polygons`. Raw topology joins faces through shared
    vertex indices; welded topology also joins faces whose edges lie in the same
    place. The vertices are not merged.
    """
    positions, polygons = mesh["positions"], mesh["polygons"]
    welded = weld_by_position(positions, weld_tolerance)
    graph = build_face_graph(positions, polygons, welded)
    components = component_summary(graph)
    total_area = sum(graph.areas)
    analysis = {
        "face_count": graph.face_count,
        "total_area": round(total_area, 6),
        "degenerate_face_count": sum(1 for area in graph.areas if area <= 0.0),
        "raw": topology_stats(polygons),
        "welded": {
            "tolerance": weld_tolerance,
            "vertex_count": len(set(welded)),
            "connected_component_count": len(components),
            "boundary_edge_count": graph.boundary_edge_count,
            "non_manifold_edge_count": graph.non_manifold_edge_count,
        },
        # Face pairs that touch only because welding joined a seam.
        "seam_link_count": sum(1 for link in graph.links if not link.raw),
        "single_connected_surface": len(components) == 1,
        "components": [{"face_count": entry["face_count"],
                        "area_ratio": round(entry["area"] / total_area, 6) if total_area else 0.0}
                       for entry in components[:LISTED_COMPONENTS]],
        "components_listed": min(len(components), LISTED_COMPONENTS),
    }
    return graph, analysis


def component_purity(graph: FaceGraph, labels: Sequence[str]) -> dict:
    """How far the labelling follows the mesh's own pieces.

    A component is pure when all its labelled faces have one label; such a piece
    can be separated without cutting anything. `mixed_area_ratio` is the share of
    the surface in components that hold more than one label.
    """
    numbers = graph.components()
    found: dict[int, dict[str, float]] = {}
    for face, number in enumerate(numbers):
        entry = found.setdefault(number, {})
        entry[labels[face]] = entry.get(labels[face], 0.0) + graph.areas[face]
    total = sum(graph.areas) or 1.0
    mixed = [entry for entry in found.values() if len(set(entry) - {UNKNOWN}) > 1]
    return {
        "component_count": len(found),
        "pure_component_count": len(found) - len(mixed),
        "mixed_component_count": len(mixed),
        "mixed_area_ratio": round(sum(sum(entry.values()) for entry in mixed) / total, 6),
        "separable_without_cutting": not mixed,
    }


def non_manifold_summary(graph: FaceGraph, labels: Sequence[str]) -> dict:
    """Where the edges that more than two faces share lie, by the labels of their faces.

    Such an edge inside one label goes into one part whole, as the source has it.
    One where two labels meet is where a separation has to choose, and where
    labels smoothed over the surface are least to be trusted. This describes;
    it does not excuse: the verdict does not depend on it.
    """
    within = dict.fromkeys(LABELS, 0)
    between = 0
    shells = set()
    numbers = graph.components()
    for faces in graph.non_manifold_edges:
        found = {labels[face] for face in faces}
        shells.add(numbers[faces[0]])
        if len(found) == 1:
            within[found.pop()] += 1
        else:
            between += 1
    return {"edge_count": len(graph.non_manifold_edges), "within_label": within,
            "between_labels": between, "shell_count": len(shells)}


def segment_mesh(
    graph: FaceGraph,
    labels: Sequence[str],
    probabilities: Sequence[Mapping[str, float] | None] | None = None,
    material_indices: Sequence[int] | None = None,
    parameters: RefinementParameters | None = None,
    thresholds: ReviewThresholds | None = None,
    held: Sequence[bool] | None = None,
) -> dict:
    """Refine a labelling of a mesh and report on it. `held` faces stay unknown.

    Returns `labels` (refined), `label_counts`, `components`, `refinement`,
    `boundary` and `review_reasons`. An empty list of reasons means the labelling
    held up; it does not mean the labels are right.
    """
    thresholds = thresholds or ReviewThresholds()
    result = refine_labels(graph, labels, probabilities, material_indices, parameters, held)
    refined, record = result["labels"], result["refinement"]
    before, after = boundary_metrics(graph, labels), boundary_metrics(graph, refined)
    counts_after = label_counts(refined, graph.areas)

    reasons = []
    if record["status"] == "no_labels":
        reasons.append("no_labelled_faces")
    if record["status"] == "kept_original":
        reasons.append("optimization_failed")
    if counts_after[UNKNOWN]["area_ratio"] > thresholds.max_unknown_area_ratio:
        reasons.append("unknown_area_too_large")
    if record["inferred_area_ratio"] > thresholds.max_inferred_area_ratio:
        reasons.append("too_much_inferred_without_evidence")
    if record["changed_area_ratio"] > thresholds.max_changed_area_ratio:
        reasons.append("labels_changed_too_much")
    if after["branch_point_count"] and len(after["edges_by_label_pair"]) == 1:
        # Two labels cannot meet in a branching line on a clean surface.
        reasons.append("boundary_branches")
    if graph.non_manifold_edge_count:
        reasons.append("non_manifold_edges")
    return {
        "labels": refined,
        "label_counts": {"before": label_counts(labels, graph.areas), "after": counts_after},
        "components": {"before": component_purity(graph, labels),
                       "after": component_purity(graph, refined)},
        "refinement": record,
        "non_manifold_edges": non_manifold_summary(graph, refined),
        "boundary": {"before": before, "after": after,
                     "irregularity_change": irregularity_change(before, after)},
        "review_thresholds": thresholds.as_dict(),
        "review_reasons": reasons,
    }


def evidence_review_reasons(views: Sequence[Mapping], summary: Mapping,
                            thresholds: ReviewThresholds | None = None) -> list[str]:
    """Why labels fused from views should not be accepted without a person looking."""
    thresholds = thresholds or ReviewThresholds()
    reasons = []
    if any(view["silhouette_mismatch"] > thresholds.max_silhouette_mismatch for view in views):
        # The picture a mask was drawn on and the face map do not show the same thing.
        reasons.append("face_map_mismatch")
    if summary["conflicting_area_ratio"] > thresholds.max_conflicting_area_ratio:
        reasons.append("views_disagree")
    return reasons
