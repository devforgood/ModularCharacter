"""What a region that looks like the other material of a character comes to.

The search (adapters/blender/surface_patches.py) hands over places whose colour belongs
to the other label and is not at home where it lies. That alone is not enough: leather
straps, stitching and shadows do the same. Here the rest of the evidence is weighed, and
what does not agree is `ambiguous`, also with what pictures of the asset show. Nothing is ever confirmed: a person looks at all of it.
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
    min_pixels: int = 24          # of a region in a view, for the view to have a say
    max_apart: float = 10.0       # L*a*b* distance of what a view shows from the texture
    min_seen: float = 0.25        # of the region, in all views together
    min_agree: float = 0.75       # of the pixels of the views that have a say
    unknown_area: float = 0.05
    unmeasured_area: float = 0.02
    small: float = 0.01           # of the surface: more is not filled from beside it,
    large: float = 0.05           # nor is more than this painted by an image model
    max_shift: float = 20.0       # L*a*b*: a painting further off in shade is another material
    max_painted_misfit: float = 15.0    # and one that changed so much around it is redrawn
    max_out_of_place: float = 0.1       # of a painting: colours that are not found around it
    max_misfit: float = 10.0      # L*a*b*: a donor in surroundings less alike is looked at
    max_seam: float = 2.0         # times the change from patch to patch around the region
    detail: tuple[float, float] = (0.4, 2.5)    # times the detail around it


DEFAULTS = JudgeParameters()
NO_DONOR = "No clean place near it is large enough and like enough to copy from."


def weigh_views(views: Sequence[Mapping], seen: float,
                parameters: JudgeParameters = DEFAULTS) -> dict:
    """What the views come to: a verdict for each and `agree`, the share of the pixels with a
    say that are in views that agree. A view agrees when it shows the colour found in the
    texture, set off from what lies around it. None when no view has a say: a place that is
    hidden, or shown in a few pixels, is neither confirmed nor cleared by a picture."""
    entries, say = [], {"agrees": 0, "disagrees": 0}
    for view in views:
        verdict = "agrees"
        if view["pixels"] < parameters.min_pixels:
            verdict = "too_little"
        elif view["apart"] > parameters.max_apart or (
                view["step"] is not None and view["step"] < parameters.min_step):
            verdict = "disagrees"
        if verdict in say:
            say[verdict] += view["pixels"]
        entries.append({
            "view": view["view"], "pixels": view["pixels"], "apart": round(view["apart"], 2),
            "step": None if view["step"] is None else round(view["step"], 2),
            "verdict": verdict})
    total = sum(say.values())
    return {"seen": round(seen, 4), "agree": round(say["agrees"] / total, 4) if total else None,
            "by_view": entries}


def judge_region(region: Mapping, lies_on: str, parameters: JudgeParameters = DEFAULTS,
                 views: Mapping | None = None) -> dict:
    """`type`, `resembles`, `doubts` (why it is ambiguous) and a `score` from 0 to 1.
    `views` is what `weigh_views` returns; without it no picture was looked at."""
    resembles, kind = DIRECTIONS[lies_on]
    limit = max(parameters.rougher * region["other_fine"], parameters.fine_floor)
    doubts = [name for name, met in (
        # A change of shade in the material itself is as large.
        ("little_contrast", region["step"] < parameters.min_step),
        # A strap, a patch or a finger that was given the wrong label.
        ("a_piece_of_its_own", region["fills"] >= parameters.whole_piece),
        # Stitching and trim that only on average have the colour of the other material.
        ("not_its_detail", region["fine"] > limit),
        # Inside or under something: no picture speaks for it, and nobody would see it.
        ("hardly_seen", views is not None and (
            views["agree"] is None or views["seen"] < parameters.min_seen)),
        ("views_disagree", views is not None and views["agree"] is not None
         and views["agree"] < parameters.min_agree)) if met]
    if not doubts and region["touching"] >= parameters.touching:
        kind = "boundary_bleed"
    score = ((1.0 - ramp(region["step"], parameters.min_step / 2, 30.0))
             * ramp(region["at_home"], 0.0, 0.5)
             * ramp(region["fills"], 0.1, 1.0) * ramp(region["fine"], limit / 2, limit * 2))
    if views is not None:
        score *= views["agree"] or 0.0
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


def left_alone(region: Mapping, chosen: bool | None, parameters: JudgeParameters = DEFAULTS,
               *, painted: bool = False) -> list[str]:
    """Why a region of an inspection is not repaired; empty when it may be. `chosen` is
    whether a person asked for it by its number, None when nobody chose. A person can
    settle a doubt; no one can make texels that show in two places show in one. An image
    model that has `painted` it can fill more than a donor can."""
    found = list(region["unsafe_to_repair"])
    if chosen is False:
        found.append("not_chosen")
    if chosen is None and region["type"] == "ambiguous":
        found.append("ambiguous")
    if region["area_ratio"] > (parameters.large if painted else parameters.small):
        found.append("too_large")
    return found


def to_paint(region: Mapping, repair: Mapping, chosen: bool | None,
             parameters: JudgeParameters = DEFAULTS) -> bool:
    """Whether an image model is asked for a region: what `repair` had no donor for or found
    too large, or what a person chose. `repair` is what the repair said of the region."""
    if left_alone(region, chosen, parameters, painted=True):
        return False
    return bool(chosen) or repair["reasons"] in (["refused: " + NO_DONOR], ["too_large"])


def judge_painting(measured: Mapping, parameters: JudgeParameters = DEFAULTS) -> list[str]:
    """Why a painting is not used; empty when it may be laid on the surface."""
    return [name for name, met in (
        ("another_shade", measured["shift"] > parameters.max_shift),
        ("surroundings_changed", measured["misfit"] > parameters.max_painted_misfit),
        ("out_of_place", measured["out_of_place"] > parameters.max_out_of_place)) if met]


def judge_repair(measured: Mapping, parameters: JudgeParameters = DEFAULTS) -> list[str]:
    """What a person should look at in a region that was filled."""
    fewest, most = parameters.detail
    return [name for name, met in (
        ("still_found", measured["still_found"]),
        ("donor_unlike", measured["misfit"] > parameters.max_misfit),
        ("seam_visible", measured["seam"] is None or measured["seam"] > parameters.max_seam),
        ("detail_differs", measured["detail"] is None
         or not fewest <= measured["detail"] <= most)) if met]
