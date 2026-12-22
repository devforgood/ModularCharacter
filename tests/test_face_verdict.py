"""What a face repair comes to: what succeeds, what needs a person, what nobody can wave through."""
from __future__ import annotations

import copy

import pytest

from modularcharacter.core.face_repair.verdict import STATUSES, verdict
from modularcharacter.face_repair_run import read_denoise


def finding(name: str, where: str) -> dict:
    return {"kind": "artifact", "finding": name, "where": where}


def good() -> dict:
    """The reports of a repair in which everything measured is fine."""
    source = {"unchanged": True}
    return {
        "regions": {"status": "completed", "source": dict(source), "review_reasons": []},
        "diagnosis": {"findings": [finding("lacks_fine_detail", "eyes")], "not_judged": []},
        "repair": {"status": "needs_review", "ai_stage": "completed",
                   "review_reasons": ["painted_by_an_image_model"],
                   "models": [{"status": "approved"}],
                   "jobs": [{"name": "eyes", "parts": ["eyes"], "accepted": 0}]},
        "applied": {"status": "needs_review", "source": dict(source), "review_reasons": [],
                    "shown": {"shown_share": 0.95}, "preservation": {
                        "changed_beside_textures": [], "texture_problems": []}},
        "views": [{"view": "front", "moved": 0.01, "found_before": True, "found_after": True}],
        "again": {"findings": [], "not_judged": []}, "ai_mode": "required"}


def judge(change=lambda reports: None, reviewer: str | None = None) -> dict:
    reports = copy.deepcopy(good())
    change(reports)
    found = verdict(**reports, reviewer=reviewer)
    assert found["status"] in STATUSES
    return found


def test_a_painted_face_waits_for_a_person_however_good_the_numbers() -> None:
    assert judge()["status"] == "review_required"
    assert judge()["review_reasons"] == ["painted_by_an_image_model"]
    assert judge(reviewer="Kim")["status"] == "succeeded"


@pytest.mark.parametrize("change, expected", [
    (lambda r: r["applied"]["source"].update(unchanged=False), "source_changed"),
    (lambda r: r["regions"].update(status="unavailable"), "landmarker_unavailable"),
    (lambda r: r["regions"].update(status="failed"), "diagnosis_failed"),
    (lambda r: r["repair"].update(status="failed", ai_stage="blocked"), "model_not_allowed"),
    (lambda r: r["repair"].update(status="failed", ai_stage="failed"), "nothing_painted"),
    (lambda r: r["repair"].update(status="unavailable", ai_stage="unavailable"),
     "comfyui_unavailable"),
    (lambda r: r["applied"].update(status="failed", review_reasons=["not_applicable"]),
     "uv_ambiguous"),
    (lambda r: r["applied"].update(status="failed"), "not_applied"),
    (lambda r: r["applied"]["preservation"].update(changed_beside_textures=["weights Head"]),
     "asset_not_preserved"),
    (lambda r: r["applied"].update(review_reasons=["changed_beside_the_painting"]),
     "mask_leakage"),
    (lambda r: r["applied"].update(review_reasons=["painting_not_shown"]), "painting_not_shown"),
    (lambda r: r["views"][0].update(found_after=False, moved=None), "face_lost_front"),
    (lambda r: r["again"]["findings"].append(finding("lacks_fine_detail", "skin")),
     "new_artifacts"),
    (lambda r: r["again"]["findings"].append(finding("see_through", "Skin")), "new_artifacts")])
def test_no_person_can_accept_a_hard_failure(change, expected: str) -> None:
    for reviewer in (None, "Kim"):
        found = judge(change, reviewer)
        assert found["status"] == "failed" and found["hard_fails"] == [expected]


def test_a_trial_model_never_succeeds() -> None:
    found = judge(lambda r: r["repair"]["models"][0].update(status="pending"), "Kim")
    assert found["status"] == "review_required" and found["blocked_by"] == ["model_not_approved"]


@pytest.mark.parametrize("change", [
    lambda r: r["diagnosis"]["findings"].append(finding("metallic_skin", "Skin")),
    lambda r: r["repair"].update(ai_stage="partial"),
    lambda r: r["applied"].update(review_reasons=["detail_lost_in_texture"]),
    lambda r: r["again"]["findings"].append(finding("lacks_fine_detail", "eyes"))])
def test_a_repair_that_left_something_is_accepted_only_in_part(change) -> None:
    assert judge(change, "Kim")["status"] == "partially_succeeded"


def test_what_a_person_should_look_at_is_said_and_does_not_forbid() -> None:
    def moved(reports: dict) -> None:
        reports["views"] = [{"view": "front", "moved": 0.05, "found_before": True,
                             "found_after": True}]
        reports["again"] = None
    assert judge(moved)["review_reasons"] == ["painted_by_an_image_model", "face_moved_front",
                                              "copy_not_diagnosed"]
    assert judge(moved, "Kim")["status"] == "succeeded"
    blind = judge(lambda r: r.update(views=[]))
    assert "face_not_compared" in blind["review_reasons"]


def test_without_a_painting_nothing_is_claimed() -> None:
    def off(reports: dict) -> None:
        reports.update(repair=None, applied=None, views=[], again=None, ai_mode="off")
    assert judge(off)["status"] == "skipped" and judge(off, "Kim")["status"] == "skipped"

    def absent(reports: dict) -> None:
        reports["repair"].update(status="unavailable", ai_stage="unavailable")
        reports.update(applied=None, views=[], again=None, ai_mode="optional")
    assert judge(absent)["status"] == "skipped"


def test_a_sound_face_succeeds_and_one_with_wrong_settings_does_not() -> None:
    def sound(reports: dict) -> None:
        reports["diagnosis"]["findings"] = []
        reports.update(repair=None, applied=None, views=[], again=None)
    assert judge(sound)["status"] == "succeeded"

    def metal(reports: dict) -> None:
        sound(reports)
        reports["diagnosis"]["findings"] = [finding("metallic_skin", "Skin")]
    assert judge(metal)["status"] == "review_required"
    assert judge(metal)["review_reasons"] == ["artifacts_left"]
    assert judge(lambda r: r.update(diagnosis=None))["status"] == "review_required"


def test_how_freely_a_job_paints_is_given_by_job() -> None:
    assert read_denoise(["eyes=0.5", "lips=1"]) == {"eyes": 0.5, "lips": 1.0}
    for wrong in ("0.5", "eyes", "eyes=0", "nose=0.5", "eyes=x"):
        with pytest.raises(ValueError, match="--denoise"):
            read_denoise([wrong])
