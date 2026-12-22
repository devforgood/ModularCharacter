"""What a whole face repair came to, from what each of its stages found.

Standard library only. Nothing measured here can tell a good eye from an ugly one, so a
painted face never succeeds by itself: a person has to say so. And some things a person
cannot say away: they are `hard_fails`, or, for a trial, `blocked_by`.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

STATUSES = ("succeeded", "partially_succeeded", "review_required", "failed", "skipped")
MAX_VIEW_DRIFT = 0.03       # as plan.MAX_DRIFT, in each view of the lit face


def lacking(diagnosis: Mapping | None) -> set[str]:
    return {entry["where"] for entry in (diagnosis or {}).get("findings", ())
            if entry["finding"] == "lacks_fine_detail"}


def other_artifacts(diagnosis: Mapping | None) -> set[tuple[str, str]]:
    return {(entry["finding"], entry["where"]) for entry in (diagnosis or {}).get("findings", ())
            if entry["kind"] == "artifact" and entry["finding"] != "lacks_fine_detail"}


def verdict(regions: Mapping, diagnosis: Mapping | None, repair: Mapping | None,
            applied: Mapping | None, views: Sequence[Mapping], again: Mapping | None,
            ai_mode: str, reviewer: str | None = None) -> dict:
    """`status`, `hard_fails`, `blocked_by` and `review_reasons`.

    `regions`, `diagnosis`, `repair` and `applied` are the stages' reports, None when a
    stage did not run; `views` compares the face before and after, view by view; `again`
    is the diagnosis of the repaired copy.
    """
    hard, blocked, review = [], [], []

    def result(status: str) -> dict:
        return {"status": status, "hard_fails": hard, "blocked_by": blocked,
                "review_reasons": review}
    if regions["source"]["unchanged"] is False or (applied and applied["source"][
            "unchanged"] is False):
        hard.append("source_changed")
    if regions["status"] == "unavailable":
        hard.append("landmarker_unavailable")
    elif regions["status"] == "failed":
        hard.append("diagnosis_failed")
    if hard:
        return result("failed")
    review += regions["review_reasons"]
    if diagnosis is None:
        return result("review_required")
    left = other_artifacts(diagnosis)
    if left:
        review.append("artifacts_left")
    if diagnosis["not_judged"]:
        review.append("parts_not_judged")
    wanted = lacking(diagnosis)
    if not wanted:       # nothing for an image model to do
        return result("succeeded" if not review else
                      "partially_succeeded" if reviewer else "review_required")
    if repair is None or (repair["status"] == "unavailable" and ai_mode == "optional"):
        review.append("not_painted")
        return result("skipped")
    if repair["status"] in ("failed", "unavailable"):
        hard.append({"blocked": "model_not_allowed", "unavailable": "comfyui_unavailable"}.get(
            repair["ai_stage"], "nothing_painted"))
        return result("failed")
    review += [reason for reason in repair["review_reasons"] if reason not in (
        "regions_need_review", "artifacts_left", "model_not_approved")]
    if any(model["status"] != "approved" for model in repair["models"]):
        blocked.append("model_not_approved")
    if applied is None or applied["status"] == "failed":
        hard.append("uv_ambiguous" if applied and "not_applicable" in applied["review_reasons"]
                    else "not_applied")
        return result("failed")
    shown = applied["shown"]
    kept = applied["preservation"]
    if kept["changed_beside_textures"] or kept["texture_problems"]:
        hard.append("asset_not_preserved")
    if "changed_beside_the_painting" in applied["review_reasons"]:
        hard.append("mask_leakage")
    if shown["shown_share"] is None or "painting_not_shown" in applied["review_reasons"]:
        hard.append("painting_not_shown")
    if "detail_lost_in_texture" in applied["review_reasons"]:
        review.append("detail_lost_in_texture")
    for view in views:
        if view["found_before"] and not view["found_after"]:
            hard.append(f"face_lost_{view['view']}")
        elif view["moved"] is not None and view["moved"] > MAX_VIEW_DRIFT:
            review.append(f"face_moved_{view['view']}")
    if not any(view["moved"] is not None for view in views):
        review.append("face_not_compared")
    if again is None:
        review.append("copy_not_diagnosed")
    else:
        still = lacking(again)
        painted = {part for job in repair["jobs"] if job["accepted"] is not None
                   for part in job["parts"]}
        if still & painted:
            review.append("detail_still_lacking")
        if painted & set(again["not_judged"]):
            review.append("painted_part_not_judged")
        if other_artifacts(again) - left or still - wanted:
            hard.append("new_artifacts")
    review = list(dict.fromkeys(review))
    if hard:
        return result("failed")
    if reviewer is None or blocked:
        return result("review_required")
    whole = not left and repair["ai_stage"] == "completed" and not (
        {"detail_still_lacking", "detail_lost_in_texture"} & set(review))
    return result("succeeded" if whole else "partially_succeeded")
