"""Conservative UV-space evidence aggregation for texture contamination."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass
import math
from typing import Iterable

SEMANTIC_LABELS = frozenset({"skin", "clothing"})
REPORT_VERSION = "1.0"


@dataclass(frozen=True)
class EvidenceObservation:
    """One visible view's semantic observation mapped to a source UV texel."""
    view_id: str
    source_face_id: int
    material_id: str
    u: float
    v: float
    surface_label: str
    appearance_label: str
    confidence: float
    visible: bool = True
    mapping_valid: bool = True


@dataclass(frozen=True)
class DetectionParameters:
    min_independent_views: int = 2
    min_confidence: float = 0.7

    def validate(self) -> None:
        if self.min_independent_views < 1:
            raise ValueError("min_independent_views must be at least 1")
        if not math.isfinite(self.min_confidence) or not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError("min_confidence must be between 0 and 1")


def _validate_observation(item: EvidenceObservation) -> None:
    if not item.view_id or not item.material_id:
        raise ValueError("view_id and material_id must not be empty")
    if item.source_face_id < 0:
        raise ValueError("source_face_id must not be negative")
    if not math.isfinite(item.u) or not math.isfinite(item.v):
        raise ValueError("UV coordinates must be finite")
    if not 0.0 <= item.u <= 1.0 or not 0.0 <= item.v <= 1.0:
        raise ValueError("UV coordinates outside the supported 0..1 tile")
    if not math.isfinite(item.confidence) or not 0.0 <= item.confidence <= 1.0:
        raise ValueError("confidence must be between 0 and 1")
    if item.surface_label not in (*SEMANTIC_LABELS, "unknown"):
        raise ValueError(f"unsupported surface label: {item.surface_label}")
    if item.appearance_label not in (*SEMANTIC_LABELS, "unknown"):
        raise ValueError(f"unsupported appearance label: {item.appearance_label}")


def _texel_key(item: EvidenceObservation, width: int, height: int) -> tuple[str, int, int]:
    x = min(width - 1, int(item.u * width))
    y = min(height - 1, int((1.0 - item.v) * height))
    return item.material_id, x, y


def analyze_evidence(
    observations: Iterable[EvidenceObservation],
    width: int,
    height: int,
    parameters: DetectionParameters = DetectionParameters(),
) -> dict:
    """Aggregate explicit semantic evidence; every finding requires human review."""
    parameters.validate()
    if width < 1 or height < 1:
        raise ValueError("texture width and height must be positive")

    grouped: dict[tuple[str, int, int], list[EvidenceObservation]] = defaultdict(list)
    ignored_invisible = 0
    for item in observations:
        _validate_observation(item)
        if not item.visible:
            ignored_invisible += 1
            continue
        grouped[_texel_key(item, width, height)].append(item)

    findings = []
    ambiguous = 0
    insufficient_views = 0
    for (material_id, x, y), samples in sorted(grouped.items()):
        faces = sorted({sample.source_face_id for sample in samples})
        surfaces = {sample.surface_label for sample in samples}
        appearances = {sample.appearance_label for sample in samples}
        views = sorted({sample.view_id for sample in samples})
        invalid_mapping = any(not sample.mapping_valid for sample in samples)
        if (invalid_mapping or len(surfaces) != 1 or len(appearances) != 1
                or "unknown" in surfaces or "unknown" in appearances):
            ambiguous += 1
            continue
        surface = next(iter(surfaces))
        appearance = next(iter(appearances))
        if surface == appearance:
            continue
        if len(views) < parameters.min_independent_views:
            insufficient_views += 1
            continue
        confidence = sum(sample.confidence for sample in samples) / len(samples)
        if confidence < parameters.min_confidence:
            ambiguous += 1
            continue
        direction = "skin_on_clothing" if surface == "clothing" else "clothing_on_skin"
        findings.append({
            "type": direction,
            "material_id": material_id,
            "uv_texel": [x, y],
            "source_face_ids": faces,
            "view_ids": views,
            "surface_label": surface,
            "appearance_label": appearance,
            "confidence": round(confidence, 6),
            "status": "review_required",
        })

    return {
        "schema_version": REPORT_VERSION,
        "texture_size": [width, height],
        "parameters": asdict(parameters),
        "summary": {
            "observations": sum(len(items) for items in grouped.values()),
            "uv_texels_examined": len(grouped),
            "findings": len(findings),
            "ambiguous_texels": ambiguous,
            "insufficient_view_texels": insufficient_views,
            "invisible_observations_ignored": ignored_invisible,
        },
        "findings": findings,
        "status": "review_required" if findings or ambiguous or insufficient_views else "completed",
        "automatic_approval": False,
    }
