// Checks of integrations/comfyui/modularcharacter_review/web/review_model.js
// under Node, run by tests/test_comfyui_review_extension.py:
//   node review_model_check.mjs <file URL of the module> <path of texts.ko.json>
// This is the panel's logic only. The panel itself is not loaded here.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const model = await import(process.argv[2]);
const texts = JSON.parse(readFileSync(process.argv[3], "utf-8"));

// Words.
assert.equal(model.text(texts, "request.approve"), "승인");
assert.equal(model.text(texts, "panel.waiting", { count: 2 }), "답을 기다림 2");
assert.equal(model.text(texts, "no.such.key"), "no.such.key");
assert.equal(model.text({}, "request.approve"), "request.approve");
assert.equal(model.text(texts, "panel.running_info", { pid: 7, stage: null }),
  "프로세스 7, 단계 –, 시작 –");
assert.equal(model.stateLabel(texts, "interrupted"), "중단됨");
assert.equal(model.stateLabel(texts, "queued"), "알 수 없음 (queued)");

// A picture is named, never given by path.
assert.equal(model.pictureRoute(0, "run-1", "review-0123456789abcdef", "a b&c.png"),
  "/modularcharacter/review/picture?root=0&run=run-1&request=review-0123456789abcdef"
  + "&name=a%20b%26c.png");

const open = { request_id: "review-0123456789abcdef", approvable: true,
               pictures_required: false, subject: "pose", check: null };
const tear = { ...open, subject: "validation", check: "pose_deformation",
               pictures_required: true };
const failed = { ...open, approvable: false };
const waiting = { state: "review_required", stale: null, resume_command: "x" };

// No button for what the pipeline would refuse.
assert.equal(model.canDecide(waiting, open), true);
assert.equal(model.canDecide(waiting, failed), false);
assert.equal(model.canDecide({ ...waiting, state: "running" }, open), false);
assert.equal(model.canDecide({ ...waiting, state: "stale", stale: "changed" }, open), false);
assert.equal(model.canDecide({ ...waiting, state: "interrupted" }, open), true);
assert.equal(model.canDecide(null, open), false);

// "Continue the run" only after the last approval, or for an interrupted run.
const none = { state: "none" };
assert.equal(model.canResume({ ...waiting, state: "approved" }, none), true);
assert.equal(model.canResume({ ...waiting, state: "interrupted" }, none), true);
assert.equal(model.canResume({ ...waiting, state: "approved" }, { state: "ended" }), true);
assert.equal(model.canResume({ ...waiting, state: "approved" }, { state: "running" }), false);
assert.equal(model.canResume({ ...waiting, state: "approved", resume_command: null }, none),
  false);
for (const state of ["review_required", "rejected", "changes_requested", "failed", "running",
                     "stale", "completed"]) {
  assert.equal(model.canResume({ ...waiting, state }, none), false, state);
}

// What a form lacks.
const form = { reviewer: "Kim", comment: "", reviewed: [] };
assert.equal(model.formProblem(open, "approve", form), null);
assert.equal(model.formProblem(open, "approve", { ...form, reviewer: "  " }),
  "form.reviewer_needed");
assert.equal(model.formProblem(open, "reject", form), "form.comment_needed");
assert.equal(model.formProblem(open, "request-changes", { ...form, comment: " " }),
  "form.comment_needed");
assert.equal(model.formProblem(open, "reject", { ...form, comment: "torn" }), null);
assert.equal(model.formProblem(tear, "approve", form), "form.pictures_needed");
assert.equal(model.formProblem(tear, "approve", { ...form, reviewed: ["a.png"] }), null);
assert.equal(model.formProblem(tear, "reject", { ...form, comment: "torn" }), null);
for (const key of ["form.reviewer_needed", "form.comment_needed", "form.pictures_needed"]) {
  assert.notEqual(model.text(texts, key), key);
}

// What is sent: nothing but what the route reads, and no kind.
assert.deepEqual(
  model.decisionBody(0, "run-1", tear, "approve",
    { reviewer: " Kim ", comment: "  ", reviewed: ["a.png"] }),
  { root: 0, run: "run-1", request_id: tear.request_id, decision: "approve",
    reviewer: "Kim", comment: null, reviewed: ["a.png"] });
assert.deepEqual(model.DECISIONS, ["approve", "reject", "request-changes"]);

assert.equal(model.requestTitle(texts, open), "자세");
assert.equal(model.requestTitle(texts, tear), "검증: pose_deformation");

// How a resume ended.
assert.equal(model.resumeOutcome(texts, none), null);
assert.equal(model.resumeOutcome(texts, { state: "ended", exit_code: 0 }),
  texts.resume.exit_0);
assert.equal(model.resumeOutcome(texts, { state: "ended", exit_code: 2 }),
  texts.resume.exit_2);
assert.ok(model.resumeOutcome(texts, { state: "ended", exit_code: -9 }).includes("-9"));
// What `resume --json` said comes before the exit code: 1 is two things.
const ended = (result) => model.resumeOutcome(texts, { state: "ended", exit_code: 1, result });
assert.equal(ended(null), texts.resume.exit_1);
assert.ok(ended({ status: "needs_review", stopped_at: "validate" }).includes("validate"));
assert.notEqual(ended({ status: "needs_review", stopped_at: "validate" }), texts.resume.exit_1);
assert.ok(ended({ status: "failed", stopped_at: "assemble" }).includes("assemble"));
assert.ok(ended({ status: "refused", reason: "running", message: "This run is going." })
  .startsWith(texts.resume.refused));
assert.ok(ended({ status: "refused", message: "This run is going." }).includes("is going"));
assert.ok(ended({ status: "error", message: "Input x is no longer there" })
  .includes("no longer there"));
assert.equal(model.resumeOutcome(texts, { state: "ended", exit_code: 0,
  result: { status: "completed" } }), texts.resume.exit_0);
assert.ok(model.resumeOutcome(texts, { state: "running", pid: 41, started_at: "t" })
  .includes("41"));

// A refusal keeps the pipeline's reason and its sentence.
assert.deepEqual(
  model.problemOf(texts, { status: "refused", reason: "stale_request", message: "Changed." }),
  { reason: "stale_request", message: texts.error.stale_request, detail: "Changed." });
assert.equal(model.problemOf(texts, { reason: "something_new" }).message, texts.error.unknown);
assert.equal(model.problemOf(texts, null).reason, "unknown");

assert.equal(model.shouldPoll({ state: "running" }, none), true);
assert.equal(model.shouldPoll({ state: "approved" }, { state: "running" }), true);
assert.equal(model.shouldPoll({ state: "approved" }, { state: "ended" }), false);
assert.equal(model.shouldPoll(null, null), false);

console.log("review_model: ok");
