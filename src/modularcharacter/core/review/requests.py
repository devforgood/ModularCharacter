"""Review requests: what waits for a person in a run, and what they decided.

A run stops where a result needs review. A review request is one such thing put
so that a screen or an agent can show it and answer it: the pose, the
segmentation or the conversion of an asset that the gate holds back, or a check that validation
sent to review. Its ID is worked out from what it is about: the subject, the
asset or assembly, the check, what was found, and the hash of every file. When
one of these changes, the request is another one with another ID, and a
decision given for the earlier one is refused.

An approval is not kept here. It is the record `approve` writes
(`approvals.json`, `validation-approvals.json`), and only that record lets
anything pass. What is kept here is the other two answers, "rejected" and
"changes requested", in `review-decisions.json`: who, when, of which request
and files, with what comment. Nothing reads that document to let a result
pass, and nothing in it can.

Standard library only. Nothing here reads or writes a file: the caller gives
the documents and the hashes (`modularcharacter.review_cli` does).
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.approval.records import (
    KINDS, SUBJECTS, ApprovalError, check_reviewed, kind_of,
)
from modularcharacter.core.approval.validation import (
    CHECKS, PICTURES_REQUIRED, SUBJECT as VALIDATION, results_of,
)

REVIEW_DECISIONS_SCHEMA_VERSION = "1.1"   # 1.1: the subject conversion
REVIEW_DECISIONS_NAME = "review-decisions.json"
# The format of what `reviews` prints.
# 1.1: `running` and `resume_command`; the states `running` and `interrupted`.
# 1.2: the state `cancelled`; `stages`, `finished_at`, `stop_request` and `validation`
#      of the listing; `held_back` and `next_steps` of a request.
# 1.3: `scope` and `scope_id` of the listing; a plan or an asset workspace that no run
#      made, listed by itself (`reviews --plan`, `reviews --workspace`) with `plan` or
#      `workspace` and the state `clear`; `reviews --steps`.
# 1.4: the subject `conversion`; `conversion` of a workspace.
# 1.5: `pairs_to_keep` of a request about crossings, `decide --keep-pairs`.
REVIEWS_VERSION = "1.5"
# The answers that are not an approval.
DECISIONS = ("rejected", "changes_requested")
# What a decision is asked as, and the state it leaves the request in.
ANSWERS = {"approve": "approved", "reject": "rejected", "request-changes": "changes_requested"}
# What a document of decisions is about, and what holds its ID.
SCOPES = {"asset": "asset_id", "assembly": "assembly_id"}
# The state of one request. "failed" is a result nobody can approve.
REQUEST_STATES = ("review_required", "approved", "rejected", "changes_requested", "failed")
# The gate's reasons that a person's approval can answer, and the subject of each.
GATE_REASONS = {"pose_not_validated": "pose", "segmentation_needs_review": "segmentation",
                "conversion_needs_review": "conversion"}


class DecisionError(ValueError):
    """The decision cannot be recorded as given."""


def request_id(subject: str, scope_id: str, check: str | None,
               files: Mapping[str, str], findings: Sequence[str]) -> str:
    """The ID of the request to review `subject` (and `check`) of an asset or an
    assembly, as it is now: with these files and these findings."""
    key = "|".join(["review-v1", subject, scope_id, check or "",
                    *(f"{path}={digest}" for path, digest in sorted(files.items())),
                    *(f"finding:{text}" for text in findings)])
    return "review-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def request_id_of(record: Mapping[str, Any], scope_id: str) -> str:
    """The ID of the request an approval or a decision answered."""
    if record.get("request_id"):
        return record["request_id"]
    return request_id(record["subject"], scope_id, record.get("check"),
                      record.get("files") or {}, record.get("accepted") or [])


def _scope_id(document: Mapping[str, Any] | None) -> str | None:
    document = document or {}
    return document.get("scope_id") or document.get("asset_id") or document.get("assembly_id")


def history(identity: str, scope_id: str, approvals: Mapping[str, Any] | None,
            decisions: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Everything that was decided about one request, oldest first: the approvals
    of it (standing, replaced or withdrawn) and the decisions that are not
    approvals. An approval that was withdrawn stays in the list, marked as not
    standing."""
    events = []
    if approvals and _scope_id(approvals) == scope_id:
        for standing, name in ((True, "approvals"), (False, "superseded")):
            for approval in approvals.get(name) or []:
                if approval.get("subject") and request_id_of(approval, scope_id) == identity:
                    events.append({
                        "decision": "approved", "id": approval.get("approval_id"),
                        "at": approval.get("approved_at"), "reviewer": approval.get("reviewer"),
                        "kind": kind_of(approval), "comment": approval.get("note"),
                        "standing": standing})
    if decisions and _scope_id(decisions) == scope_id:
        for decision in decisions.get("decisions") or []:
            if decision.get("request_id") == identity:
                events.append({
                    "decision": decision["decision"], "id": decision.get("decision_id"),
                    "at": decision.get("decided_at"), "reviewer": decision.get("reviewer"),
                    "kind": decision.get("kind"), "comment": decision.get("comment"),
                    "standing": None})
    return sorted(events, key=lambda event: str(event["at"]))


def state_of(events: Sequence[Mapping[str, Any]], approved: bool, approvable: bool) -> str:
    """The state of a request. Approved only while an approval of it stands; after
    that, what was decided last; a withdrawn approval leaves it waiting again."""
    if not approvable:
        return "failed"
    if approved:
        return "approved"
    last = events[-1] if events else None
    return last["decision"] if last and last["decision"] in DECISIONS else "review_required"


def held_back(state: str, events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """The "no" that holds a request back now: who said it, when and why. None for
    a request in any other state than `rejected` or `changes_requested`."""
    if state not in DECISIONS or not events:
        return None
    last = events[-1]
    return {"decision": last["decision"], "reviewer": last.get("reviewer"),
            "at": last.get("at"), "kind": last.get("kind"), "comment": last.get("comment")}


# What a person can do about a "no". The decision itself did nothing: it is a record.
AFTER_A_NO = (
    "This decision is a record: it started nothing, repaired nothing and deleted nothing, "
    "and the result is held back as it was before, because it has no approval.",
    "To act on it, change what the result came from (the input file, the labels, the "
    "configuration) and give `run` with that. Changed inputs or labels are another run, "
    "with its own ID and its own reviews; this request then stays as it is.",
    "If the same files are judged again and may pass after all, this request can still be "
    "approved: an approval after a rejection applies while the files are unchanged.",
)


def after_a_no(held: Mapping[str, Any] | None) -> list[str]:
    """The sentences for a request that was rejected or sent back, the comment first."""
    if held is None:
        return []
    said = "rejected this" if held["decision"] == "rejected" else "asked for changes"
    return [f"{held['reviewer']} {said} ({held['at']}): {held['comment']}", *AFTER_A_NO]


def make_request(
    subject: str, scope_id: str, *, check: str | None = None, result: str | None,
    findings: Sequence[str], files: Mapping[str, str], refusal: str | None = None,
    pictures: Sequence[Mapping[str, Any]] = (), review_files: Sequence[str] = (),
    standing: Mapping[str, Any] | None = None, approvals: Mapping[str, Any] | None = None,
    decisions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """One review request.

    `result` is what the pipeline says of the thing (`needs_review`, `failed`, ...);
    `findings` what it wrote about it; `files` the files a decision would be about,
    by path from the asset's or the plan's folder, with their SHA-256. `refusal`
    says why a person cannot approve it, None when they can. `standing` is the
    approval of it that applies now; `approvals` and `decisions` are the documents
    its history is read from."""
    if subject not in (*SUBJECTS, VALIDATION):
        raise DecisionError(f"Unknown subject {subject!r}.")
    if (subject == VALIDATION) != bool(check):
        raise DecisionError("A request about validation names its check, and no other does.")
    files, findings = dict(sorted(files.items())), [str(text) for text in findings]
    identity = request_id(subject, scope_id, check, files, findings)
    if standing is not None and request_id_of(standing, scope_id) != identity:
        standing = None         # an approval of something else is none of this
    events = history(identity, scope_id, approvals, decisions)
    approvable = refusal is None
    state = state_of(events, standing is not None, approvable)
    held = held_back(state, events)
    return {
        "request_id": identity,
        "subject": subject, "check": check,
        "stage": "validate" if subject == VALIDATION else "plan",
        "scope": "assembly" if subject == VALIDATION else "asset", "scope_id": scope_id,
        "state": state,
        "result": result,
        "approvable": approvable, "refusal": refusal,
        "pictures_required": check in PICTURES_REQUIRED or subject == "conversion",
        "findings": findings, "files": files,
        "pictures": [dict(picture) for picture in pictures],
        "review_files": [str(path) for path in review_files],
        "approval": dict(standing) if standing is not None else None,
        "history": events,
        "held_back": held,
        "next_steps": after_a_no(held),
    }


def gate_reviews(plan: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The reviews the gate of a plan turns on, as (subject, asset ID): those it
    rejects parts for, and those it accepted parts on an approval of."""
    found = set()
    for entry in plan.get("parts") or []:
        asset = entry.get("source_asset_id")
        if not asset:
            continue
        if entry.get("conversion"):
            # Its own workspace holds the conversion. The pose it rests in is the target
            # character's; what else it rests on was approved where it came from.
            found.add(("conversion", asset))
            if "pose_not_validated" in (entry.get("reason_codes") or []):
                found.add(("pose", entry["conversion"]["body"]["asset_id"]))
            continue
        found |= {(GATE_REASONS[code], asset) for code in entry.get("reason_codes") or []
                  if code in GATE_REASONS}
        found |= {(approval["subject"], asset) for approval in entry.get("approvals") or []
                  if approval.get("subject") in SUBJECTS}
    return sorted(found, key=lambda item: (item[1], item[0]))


def validation_reviews(validation: Mapping[str, Any]) -> list[tuple[str, str, str | None]]:
    """The checks of a plan's validation that did not pass, as (check, result, why
    a person cannot approve it or None)."""
    found = []
    for check, result in sorted(results_of(validation).items()):
        if result == "passed":
            continue
        refusal = None
        if check not in CHECKS:
            refusal = f"{check} is not a check a person can approve."
        elif result != "needs_review":
            refusal = f"{check} is {result!r}; only a check that needs review can be approved."
        elif not (validation.get("findings") or {}).get(check):
            refusal = f"Validation says nothing of {check}; there is nothing to look at."
        found.append((check, result, refusal))
    return found


def make_decision(
    request: Mapping[str, Any], decision: str, reviewer: str, comment: str | None,
    decided_at: str, tool_version: str, *, kind: str = "human",
    reviewed: Sequence[Mapping[str, Any]] = (), withdrew: str | None = None,
) -> dict[str, Any]:
    """The record that somebody looked at a request and did not let it pass:
    `rejected`, or `changes_requested`. It says why (`comment`), and it copies from
    the request what it was about. `withdrew` names the approval this decision
    took back, when there was one."""
    if decision not in DECISIONS:
        raise DecisionError(f"Unknown decision {decision!r}; one of {', '.join(DECISIONS)}. "
                            "An approval is recorded by `approve`.")
    if kind not in KINDS:
        raise DecisionError(f"Unknown kind {kind!r}; one of {', '.join(KINDS)}.")
    if not request.get("approvable"):
        raise DecisionError("This result did not pass and nobody can approve it: there is "
                            "nothing to decide. " + str(request.get("refusal") or ""))
    reviewer = reviewer.strip() if isinstance(reviewer, str) else ""
    if not reviewer:
        raise DecisionError("A decision names the person who reviewed.")
    comment = comment.strip() if isinstance(comment, str) else ""
    if not comment:
        raise DecisionError("A decision that does not approve says why (a comment).")
    if not request.get("files"):
        raise DecisionError("A decision names the files it is about.")
    reviewed = sorted(({"name": str(picture["name"]), "sha256": picture["sha256"],
                        "of": picture.get("of")} for picture in reviewed),
                      key=lambda picture: picture["name"])
    try:
        check_reviewed(request["subject"], request["files"], reviewed)
    except ApprovalError as error:
        raise DecisionError(str(error)) from error
    key = "|".join([request["request_id"], decision, reviewer, decided_at, f"kind={kind}",
                    comment])
    return {
        "decision_id": "decision-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16],
        "request_id": request["request_id"], "decision": decision,
        "subject": request["subject"], "check": request.get("check"),
        "kind": kind, "reviewer": reviewer, "comment": comment, "decided_at": decided_at,
        "tool": {"name": "modularcharacter", "version": tool_version},
        "findings": list(request["findings"]), "files": dict(request["files"]),
        "reviewed": reviewed, "withdrew": withdrew,
    }


def with_decision(document: Mapping[str, Any] | None, scope: str, scope_id: str,
                  decision: Mapping[str, Any]) -> dict[str, Any]:
    """The decisions about an asset or an assembly with one added at the end.
    Nothing is ever taken out or replaced."""
    if scope not in SCOPES:
        raise DecisionError(f"Unknown scope {scope!r}; one of {', '.join(SCOPES)}.")
    document = document or {}
    if document and (document.get("scope"), document.get("scope_id")) != (scope, scope_id):
        raise DecisionError(f"These decisions are about {document.get('scope')} "
                            f"{document.get('scope_id')}, not {scope} {scope_id}.")
    return {"schema_version": REVIEW_DECISIONS_SCHEMA_VERSION, "scope": scope,
            "scope_id": scope_id,
            "decisions": [*document.get("decisions", []), dict(decision)]}


def step_state(hard: bool, requests: Sequence[Mapping[str, Any]]) -> str:
    """One word for where a plan or an asset workspace stands that is looked at by
    itself, without a run: `failed` when something in it did not pass and nobody
    can approve it (`hard`, or a request that is not approvable), `rejected`,
    `changes_requested` or `review_required` when a request is in that state,
    `approved` when there are requests and every one is approved, and `clear`
    when it asks nothing of a person. `clear` and `approved` say nothing of how
    far the work is: the plan's own status does."""
    if hard:
        return "failed"
    return run_state("needs_review", requests) if requests else "clear"


def run_state(status: str, requests: Sequence[Mapping[str, Any]]) -> str:
    """One word for where a run stands, from its report's status and its requests.

    `completed`, `failed` and `cancelled` (the run was asked to stop, and did
    before a stage) are the report's. A run that stopped for review is
    `failed` when something in it cannot be approved, else `rejected`,
    `changes_requested` or `review_required` when a request is in that state, and
    `approved` when every request is approved and running again would go on. A
    stop for review that is no request (shells to name, a material to look at)
    is `review_required`."""
    if status in ("completed", "failed", "cancelled"):
        return status
    states = {request["state"] for request in requests}
    for state in ("failed", "rejected", "changes_requested", "review_required"):
        if state in states:
            return state
    return "approved" if states else "review_required"
