"""What of a diagnosed face to paint anew, and whether the result may stand.

Standard library only. An image model repairs what is missing from the picture: fine
detail. Metal skin, transparency and broken normal maps are settings, not pictures, and
are left to material refinement; nothing here pretends to have repaired them.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

EYES = [["eye_left", "iris_left", "eyebrow_left"], ["eye_right", "iris_right", "eyebrow_right"]]
# Job -> the parts it answers for, workflow, and the outlines it paints inside: one per
# group of regions. Brows and eyes are one job: apart, neither has room to be drawn.
JOBS = {
    "skin": {"parts": ("skin",), "workflow": "face_texture_cleanup",
             "groups": [["face_skin"]], "keep": [*EYES, ["lips"]]},
    "eyes": {"parts": ("eyes", "brows"), "workflow": "face_detail_restore",
             "groups": EYES, "keep": []},
    "lips": {"parts": ("lips",), "workflow": "face_texture_inpaint",
             "groups": [["lips"]], "keep": []},
}
# Fine detail inside the outline a job painted (texture_measures.fine_within). Below, it
# is as blurred as damaged faces; above, half more than the most detailed authored face,
# it is a pattern and no longer a face. See docs/FACE_REPAIR.md.
PAINTED_DETAIL = {"skin": (0.42, 2.6), "eyes": (1.0, 6.2), "lips": (0.57, 7.7)}
# With the parts somewhere else than the regions say, a repair paints over the wrong place.
REFUSED = ("face_not_found", "regions_out_of_place")
MAX_IRIS_CHANGE = 0.1   # of hue (face_patch.apart), a rule of thumb
MAX_DRIFT = 0.03        # mean way the landmarks moved, in widths of the face


class PlanError(ValueError):
    """The face cannot be repaired as it is."""


def plan_repair(diagnosis: Mapping, region_reasons: Sequence[str]) -> dict:
    """Jobs in the order they are painted, and the artifacts left to other tools."""
    refused = [reason for reason in region_reasons if reason in REFUSED]
    if refused:
        raise PlanError("The face's regions cannot be trusted: " + ", ".join(refused) + ".")
    lacking = {entry["where"] for entry in diagnosis["findings"]
               if entry["finding"] == "lacks_fine_detail"}
    jobs = [{"name": name, "parts": [part for part in job["parts"] if part in lacking],
             "workflow": job["workflow"], "groups": job["groups"], "keep": job["keep"]}
            for name, job in JOBS.items() if lacking & set(job["parts"])]
    return {"jobs": jobs, "left": [
        {"finding": entry["finding"], "where": entry["where"]} for entry in diagnosis["findings"]
        if entry["kind"] == "artifact" and entry["finding"] != "lacks_fine_detail"]}


def judge(name: str, fine: float | None) -> bool:
    """Whether what a job painted has as much fine detail as faces have. It keeps out what
    stayed blurred and what turned into a pattern; whether it is a good eye it cannot say."""
    low, high = PAINTED_DETAIL[name]
    return fine is not None and low <= fine <= high


def drift(before: Sequence[Sequence[float]] | None,
          after: Sequence[Sequence[float]] | None) -> dict:
    """How far the face's landmarks moved. `moved` is None when either picture shows the
    model no face, and then nothing is known."""
    if not before or not after or len(before) != len(after):
        return {"moved": None, "limit": MAX_DRIFT, "passed": None}
    width = max(point[0] for point in before) - min(point[0] for point in before)
    moved = sum(math.dist(a, b) for a, b in zip(before, after, strict=True)) / len(before)
    moved = moved / width if width > 0.0 else math.inf
    return {"moved": round(moved, 5), "limit": MAX_DRIFT, "passed": moved <= MAX_DRIFT}


MIN_SHOWN = 0.8         # of the painting, how much a new picture of the copy has to show
MIN_DETAIL_KEPT = 0.4   # of its fine detail
MAX_BESIDE = 1.0        # mean change, 0 to 255, where nothing was painted


def judge_applied(shown: Mapping) -> list[str]:
    """What a new picture of the asset with the painting in its texture says against it."""
    found = []
    if shown["shown_share"] is None or shown["shown_share"] < MIN_SHOWN:
        found.append("painting_not_shown")
    if shown["fine_shown"] is None or not shown["fine_painted"] \
            or shown["fine_shown"] < MIN_DETAIL_KEPT * shown["fine_painted"]:
        found.append("detail_lost_in_texture")
    if shown["beside"] > MAX_BESIDE:
        found.append("changed_beside_the_painting")
    return found
