"""What a region that looks like the other material of a character comes to.

The search (adapters/blender/surface_patches.py) hands over places whose colour belongs
to the other label and is not at home where it lies. That alone is not enough: leather
straps, stitching and shadows do the same. Here the rest of the evidence is weighed, and
what does not agree is `ambiguous`. Nothing is ever confirmed: a person looks at all of it.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from modularcharacter.core.segmentation.confidence import ramp

# label the region lies on -> (label it looks like, kind)
DIRECTIONS = {"clothing": ("body", "skin_on_clothing"), "body": ("clothing", "clothing_on_skin")}


@dataclass(frozen=True)
class JudgeParameters:
    """Set with the search on four real characters; the scores are not calibrated."""
    min_step: float = 10.0        # L*a*b* distance to its own label around it
    whole_piece: float = 0.6      # of the pieces of mesh it lies on: a part of its own
    rougher: float = 3.0          # times the detail of what it looks like
    fine_floor: float = 3.0       # lightness: detail below this is never too rough
    touching: float = 0.1         # of what lies around it: it reaches over the border
    colours_alike: float = 0.5    # of the other label's surface
    unknown_area: float = 0.05
    unmeasured_area: float = 0.02


DEFAULTS = JudgeParameters()


def judge_region(region: Mapping, lies_on: str,
                 parameters: JudgeParameters = DEFAULTS) -> dict:
    """`type`, `resembles`, `doubts` (why it is ambiguous) and a `score` from 0 to 1."""
    resembles, kind = DIRECTIONS[lies_on]
    limit = max(parameters.rougher * region["other_fine"], parameters.fine_floor)
    doubts = [name for name, met in (
        # A change of shade in the material itself is as large.
        ("little_contrast", region["step"] < parameters.min_step),
        # A strap, a patch or a finger that was given the wrong label.
        ("a_piece_of_its_own", region["fills"] >= parameters.whole_piece),
        # Stitching and trim that only on average have the colour of the other material.
        ("not_its_detail", region["fine"] > limit)) if met]
    if not doubts and region["touching"] >= parameters.touching:
        kind = "boundary_bleed"
    score = ((1.0 - ramp(region["step"], parameters.min_step / 2, 30.0))
             * ramp(region["at_home"], 0.0, 0.5)
             * ramp(region["fills"], 0.1, 1.0) * ramp(region["fine"], limit / 2, limit * 2))
    return {"type": "ambiguous" if doubts else kind, "lies_on": lies_on, "resembles": resembles,
            "doubts": doubts, "score": round(score, 4)}


def review_reasons(regions: Sequence[Mapping], alike: Mapping[str, float], *,
                   unknown_area: float, unmeasured_area: float,
                   present: Mapping[str, bool],
                   parameters: JudgeParameters = DEFAULTS) -> list[str]:
    """Why a person has to look; empty only when everything could be judged and is clean."""
    kinds = {region["type"] for region in regions}
    return [name for name, met in (
        ("contamination_suspected", bool(kinds - {"ambiguous"})),
        ("ambiguous_regions", "ambiguous" in kinds),
        ("nothing_to_compare", not all(present.get(label) for label in DIRECTIONS)),
        ("colours_alike", any(share > parameters.colours_alike for share in alike.values())),
        ("labels_unknown", unknown_area > parameters.unknown_area),
        ("surface_not_measured", unmeasured_area > parameters.unmeasured_area)) if met]
