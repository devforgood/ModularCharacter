"""The page a person reads to judge a run."""
from __future__ import annotations

from modularcharacter.core.review.page import review_page


def report(**changes) -> dict:
    return {
        "run_id": "run-0123456789abcdef", "status": "needs_review", "stopped_at": "validate",
        "tool": {"name": "modularcharacter", "version": "0.1.0"},
        "finished_at": "2026-12-24T00:00:00+00:00",
        "inputs": [{"file_name": "hero <1>.fbx", "sha256": "a" * 64}],
        "policy": {"approvals_used": [], "validation_approvals": []},
        "stages": [
            {"stage": "extract", "status": "passed", "findings": ["hero: 2 parts."]},
            {"stage": "validate", "status": "needs_review",
             "findings": ["seams: part-a has 8 open <boundary> edges."]},
            {"stage": "export", "status": "not_run", "findings": []}],
        "next_steps": ["Look at the findings & the review files."], **changes}


CHECKS = [
    {"check": "seams", "result": "needs_review", "findings": ["part-a has 8 open edges."],
     "rows": [{"mesh": "part-a", "origin": "source_mesh", "at_folds": 8}],
     "pictures": [{"title": "seams detail", "path": "review/validation/seams detail.png"}],
     "review_file": "C:/out/review/seams.blend", "approval": None,
     "command": 'modularcharacter approve "C:/out" --subject validation --check seams'},
    {"check": "intersections", "result": "needs_review", "findings": ["a and b intersect."],
     "approval": {"approval_id": "approval-1", "check": "intersections", "reviewer": "Kim",
                  "kind": "development", "approved_at": "2026-12-24"}, "command": None},
    {"check": "categories", "result": "needs_review", "findings": ["2 bodies."],
     "approval": None, "command": None},
    {"check": "materials", "result": "passed", "findings": []},
]


def test_the_page_says_where_the_run_stopped_and_what_to_do_next() -> None:
    page = review_page(report())
    assert page.startswith("<!DOCTYPE html>") and 'lang="ko"' in page
    assert "검증 단계에서 멈췄습니다" in page and "검토 필요" in page
    assert "Look at the findings &amp; the review files." in page
    # What the pipeline wrote is shown as text, never as markup.
    assert "hero &lt;1&gt;.fbx" in page and "open &lt;boundary&gt; edges" in page
    assert "<script" not in page
    done = review_page(report(status="completed", stopped_at=None, next_steps=[]))
    assert "모든 단계가 끝났습니다" in done and "멈췄습니다" not in done


def test_pictures_stand_with_the_stage_they_belong_to() -> None:
    page = review_page(report(), pictures={"extract": [
        {"title": "pose converted", "path": "review/pose converted.png"}]})
    extract, validate = page.index('id="extract"'), page.index('id="validate"')
    assert extract < page.index('src="review/pose%20converted.png"') < validate


def test_a_check_shows_its_findings_figures_pictures_and_the_command_to_approve() -> None:
    page = review_page(report(), checks=CHECKS)
    assert "열린 edge" in page and "<td>source_mesh</td>" in page and "<th>at_folds</th>" in page
    assert 'src="review/validation/seams%20detail.png"' in page
    assert "C:/out/review/seams.blend" in page
    assert "--subject validation --check seams" in page
    # An approved check shows who approved, and no command; one that cannot be approved says so.
    assert "이 검사는 승인되어 있습니다" in page and "검토자 Kim" in page
    assert "개발용 (승인 아님)" in page
    assert page.count("--subject validation --check") == 1
    assert "사람이 승인할 수 없습니다" in page
    assert "통과한 검사: materials" in page


def test_the_page_lists_the_approvals_a_run_rests_on() -> None:
    page = review_page(report(), approvals=[
        {"approval_id": "approval-9", "subject": "pose", "reviewer": "Lee", "kind": "human",
         "approved_at": "2026-12-23"}])
    assert "기대고 있는 승인" in page and "approval-9" in page and "검토자 Lee" in page
    assert "기대고 있는 승인" not in review_page(report())
