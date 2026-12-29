"""The page a person reads to judge a run: one HTML file, no server, no script.

It shows what a run report says, with the pictures drawn for review beside the
findings they belong to, the approvals that stand, and the commands a person can
give next. It decides nothing and records nothing: an approval is written by
`approve`, and the page only tells what there is to look at.

The words of the page are Korean; findings are shown as the pipeline wrote them.
"""
from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

PAGE_NAME = "review.html"
STATUS_WORDS = {"passed": "통과", "completed": "완료", "needs_review": "검토 필요",
                "failed": "실패", "not_run": "실행 안 됨", "skipped": "건너뜀",
                "cancelled": "취소됨"}
STAGE_WORDS = {"materials": "머티리얼 정제", "extract": "추출", "segment": "분할", "convert": "의상 변환",
               "plan": "계획 (호환성 게이트)", "assemble": "조립", "validate": "검증",
               "export": "내보내기"}
CHECK_WORDS = {"seams": "열린 edge", "intersections": "파츠 간 교차",
               "pose_deformation": "포즈 변형 (찢어짐)",
               "bone_influences": "정점당 뼈 개수 (8개 초과)",
               "engine_import": "Unreal 가져오기 (루트 뼈, 거울상 메시)",
               "garment_slots": "같은 자리의 옷 (다른 자산끼리)"}
KIND_WORDS = {"human": "사람", "delegated": "위임", "development": "개발용 (승인 아님)",
              "unrecorded": "기록 없음"}

STYLE = """
body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:0;background:#f4f5f7;color:#1c1e21}
main{max-width:1100px;margin:0 auto;padding:24px}
h1{font-size:22px;margin:0 0 4px} h2{font-size:18px;margin:28px 0 8px} h3{font-size:15px;margin:0}
.meta{color:#5a6068;font-size:13px}
.card{background:#fff;border:1px solid #d9dce1;border-radius:8px;padding:14px 16px;margin:10px 0}
.badge{display:inline-block;border-radius:10px;padding:1px 9px;font-size:12px;font-weight:600}
.passed,.completed{background:#dcf3e1;color:#14622b} .needs_review{background:#fff0c2;color:#7a5200}
.failed{background:#fbdada;color:#8c1414} .cancelled{background:#e3e8f6;color:#2a3f7a}
.not_run,.skipped{background:#e7e9ec;color:#5a6068}
ul{margin:6px 0;padding-left:20px} li{margin:3px 0;font-size:13.5px;overflow-wrap:anywhere}
code,pre{font-family:Consolas,monospace;font-size:12.5px}
pre{background:#1f2329;color:#e8eaed;padding:10px 12px;border-radius:6px;white-space:pre-wrap;
overflow-wrap:anywhere;margin:6px 0}
figure{margin:8px 0} figure img{max-width:100%;border:1px solid #d9dce1;border-radius:6px}
figcaption{font-size:12.5px;color:#5a6068;margin-top:2px}
table{border-collapse:collapse;font-size:13px;margin:6px 0} td,th{border:1px solid #d9dce1;
padding:3px 8px;text-align:left} th{background:#f0f1f3}
.note{font-size:12.5px;color:#5a6068}
"""


def _text(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _badge(status: str) -> str:
    return (f'<span class="badge {_text(status)}">'
            f'{_text(STATUS_WORDS.get(status, status))}</span>')


def _list(items: Sequence[Any]) -> str:
    return "<ul>" + "".join(f"<li>{_text(item)}</li>" for item in items) + "</ul>" if items else ""


def _pictures(pictures: Sequence[Mapping[str, Any]]) -> str:
    return "".join(
        f'<figure><a href="{quote(picture["path"])}"><img src="{quote(picture["path"])}" '
        f'alt="{_text(picture["title"])}"></a><figcaption>{_text(picture["title"])} '
        f'<code>{_text(picture["path"])}</code></figcaption></figure>'
        for picture in pictures)


def _approval(approval: Mapping[str, Any]) -> str:
    what = approval.get("check") or approval.get("subject")
    return (f"<li><code>{_text(approval.get('approval_id'))}</code> "
            f"{_text(CHECK_WORDS.get(what, what))} · 검토자 {_text(approval.get('reviewer'))} · "
            f"{_text(KIND_WORDS.get(approval.get('kind'), approval.get('kind')))} · "
            f"{_text(approval.get('approved_at'))}</li>")


def _check(check: Mapping[str, Any]) -> str:
    name = check["check"]
    parts = [f'<div class="card"><h3>{_text(CHECK_WORDS.get(name, name))} '
             f'<code>{_text(name)}</code> {_badge(check["result"])}</h3>',
             _list(check.get("findings") or [])]
    if check.get("rows"):
        columns = list(check["rows"][0])
        parts.append("<table><tr>" + "".join(f"<th>{_text(column)}</th>" for column in columns)
                     + "</tr>" + "".join(
                         "<tr>" + "".join(f"<td>{_text(row.get(column))}</td>"
                                          for column in columns) + "</tr>"
                         for row in check["rows"]) + "</table>")
    parts.append(_pictures(check.get("pictures") or []))
    if check.get("review_file"):
        parts.append(f'<p class="note">Blender로 열어 볼 검토 파일: '
                     f'<code>{_text(check["review_file"])}</code></p>')
    if check.get("approval"):
        parts.append("<p>이 검사는 승인되어 있습니다.</p><ul>" + _approval(check["approval"])
                     + "</ul>")
    elif check.get("command"):
        parts.append("<p>보고 통과시켜도 된다고 판단하면 아래 명령으로 승인을 기록합니다. "
                     "이름과 본 그림은 직접 채웁니다.</p>"
                     f"<pre>{_text(check['command'])}</pre>")
    elif check["result"] != "passed":
        parts.append('<p class="note">이 검사는 사람이 승인할 수 없습니다.</p>')
    parts.append("</div>")
    return "".join(parts)


def review_page(report: Mapping[str, Any], *,
                pictures: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
                checks: Sequence[Mapping[str, Any]] = (),
                approvals: Sequence[Mapping[str, Any]] = ()) -> str:
    """The page for one run.

    `pictures` maps a stage to the pictures drawn for it (`title`, `path` from the
    page's folder). `checks` are the validation checks to show (`check`, `result`,
    `findings`, and optionally `rows`, `pictures`, `review_file`, `approval`,
    `command`). `approvals` are the approvals of pose and segmentation the plan
    rests on."""
    pictures = pictures or {}
    status = report["status"]
    stopped = report.get("stopped_at")
    out = ['<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">',
           f"<title>검토: {_text(report['run_id'])}</title><style>{STYLE}</style></head>",
           "<body><main>",
           f"<h1>실행 검토 {_badge(status)}</h1>",
           f'<p class="meta"><code>{_text(report["run_id"])}</code> · '
           f'{_text(report.get("finished_at"))} · modularcharacter '
           f'{_text((report.get("tool") or {}).get("version"))}<br>입력: '
           + ", ".join(_text(entry.get("file_name")) for entry in report.get("inputs") or [])
           + "</p>"]
    asked = report.get("stop_request") or {}
    if stopped and status == "cancelled":
        out.append(f'<div class="card"><h3>{_text(STAGE_WORDS.get(stopped, stopped))} 단계를 '
                   f"시작하기 전에 요청에 따라 멈췄습니다 {_badge(status)}</h3>"
                   f'<p class="meta">요청: {_text(asked.get("requested_by"))} · '
                   f'{_text(asked.get("requested_at"))}'
                   + (f' · {_text(asked.get("note"))}' if asked.get("note") else "")
                   + "</p><p>다음에 할 일:</p>" + _list(report.get("next_steps") or [])
                   + "</div>")
    elif stopped:
        out.append(f'<div class="card"><h3>{_text(STAGE_WORDS.get(stopped, stopped))} 단계에서 '
                   f"멈췄습니다 {_badge(status)}</h3>"
                   "<p>다음에 할 일:</p>" + _list(report.get("next_steps") or []) + "</div>")
    else:
        out.append('<div class="card"><h3>모든 단계가 끝났습니다.</h3></div>')
    out.append('<p class="note">이 페이지는 실행 보고서를 보여 줄 뿐입니다. 승인은 '
               "<code>approve</code> 명령으로만 기록되고, 승인해도 검사 결과는 바뀌지 "
               "않습니다. 그림은 시작점이고, 승인은 파일 자체에 대한 것입니다.</p>")

    out.append("<h2>단계</h2>")
    for stage in report.get("stages") or []:
        name = stage["stage"]
        out.append(f'<div class="card" id="{_text(name)}"><h3>{_text(STAGE_WORDS.get(name, name))} '
                   f'<code>{_text(name)}</code> {_badge(stage["status"])}</h3>'
                   + _list(stage.get("findings") or []) + _pictures(pictures.get(name) or [])
                   + "</div>")

    if checks:
        out.append("<h2>검증에서 볼 것</h2>")
        waiting = [check for check in checks if check["result"] != "passed"]
        out += [_check(check) for check in waiting]
        passed = [check["check"] for check in checks if check["result"] == "passed"]
        if passed:
            out.append('<p class="note">통과한 검사: ' + ", ".join(map(_text, passed)) + "</p>")

    policy = report.get("policy") or {}
    if approvals or policy.get("validation_approvals"):
        out.append("<h2>이 실행이 기대고 있는 승인</h2><div class=\"card\"><ul>"
                   + "".join(_approval(approval) for approval in approvals) + "</ul></div>")
    out.append("</main></body></html>")
    return "".join(out)
