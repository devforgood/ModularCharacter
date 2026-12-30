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
// A run that a person asked to stop is given again the same way.
assert.equal(model.canResume({ ...waiting, state: "cancelled" }, none), true);
assert.equal(model.canResume({ ...waiting, state: "cancelled", resume_command: null }, none),
  false);
for (const state of ["review_required", "rejected", "changes_requested", "failed", "running",
                     "stale", "completed"]) {
  assert.equal(model.canResume({ ...waiting, state }, none), false, state);
}

// Every state the pipeline gives has its own label and a sentence on what to do.
assert.deepEqual([...model.STATES].sort(), ["approved", "cancelled", "changes_requested",
  "completed", "failed", "interrupted", "rejected", "review_required", "running", "stale"]);
const labels = model.STATES.map((state) => model.stateLabel(texts, state));
assert.equal(new Set(labels).size, model.STATES.length);
for (const state of model.STATES) {
  assert.ok(!model.stateLabel(texts, state).includes(texts.state.unknown), state);
  assert.ok(model.stateHelp(texts, state).length > 20, state);
}
assert.equal(model.stateLabel(texts, "cancelled"), "취소됨");
assert.notEqual(model.stateLabel(texts, "cancelled"), model.stateLabel(texts, "interrupted"));
assert.equal(model.stateHelp(texts, "queued"), null);
assert.ok(model.stateHelp(texts, "approved").includes(texts.resume.button));
assert.ok(model.stateHelp(texts, "running").includes(texts.stop.button));

// "Stop before the next stage": only for a run the pipeline can see going here,
// and only once.
const going = { state: "running", running: { pid: 7, alive: true, stage: "plan",
  updated_at: "t1", started_at: "t0", stop_request: null, stages: null } };
assert.equal(model.canStop(going), true);
assert.equal(model.canStop({ ...going, running: { ...going.running, alive: null } }), false);
assert.equal(model.canStop({ ...going, running: { ...going.running, alive: false } }), false);
assert.equal(model.canStop({ ...going, running: { ...going.running,
  stop_request: { requested_by: "Kim", requested_at: "t2" } } }), false);
assert.equal(model.canStop({ state: "interrupted", running: going.running }), false);
assert.equal(model.canStop({ state: "running", running: null }), false);
assert.equal(model.canStop(null), false);
for (const state of model.STATES.filter((state) => state !== "running")) {
  assert.equal(model.canStop({ ...going, state }), false, state);
}
assert.deepEqual(model.stopBody(0, "run-1", " Kim "), { root: 0, run: "run-1", reviewer: "Kim" });

// The monitor: only what the pipeline recorded.
assert.deepEqual(model.monitor(null), { source: null, rows: [], now: null, stop: null });
const reported = [
  { stage: "extract", status: "passed", seconds: 12.5, findings: ["2 parts."] },
  { stage: "plan", status: "needs_review", seconds: 0.4, findings: [] },
  { stage: "assemble", status: "not_run", seconds: null }];
let seen = model.monitor({ state: "review_required", running: null, stages: reported,
                           stop_request: null });
assert.equal(seen.source, "report");
assert.equal(seen.now, null);
assert.deepEqual(seen.rows.map((row) => [row.stage, row.status, row.seconds, row.current]),
  [["extract", "passed", 12.5, false], ["plan", "needs_review", 0.4, false],
   ["assemble", "not_run", null, false]]);
assert.deepEqual(seen.rows[0].findings, ["2 parts."]);
// While it goes, the marker's own stages (marker 1.2), with the current one marked.
const marked = [{ stage: "extract", status: "passed", seconds: 3 },
                { stage: "plan", status: "running", seconds: null },
                { stage: "assemble", status: "pending", seconds: null }];
seen = model.monitor({ ...going, running: { ...going.running, stages: marked },
                       stages: reported });
assert.equal(seen.source, "marker");
assert.deepEqual(seen.now, { stage: "plan", since: "t1", started_at: "t0", pid: 7,
                             alive: true, problem: null });
assert.deepEqual(seen.rows.map((row) => [row.stage, row.status, row.current]),
  [["extract", "passed", false], ["plan", "running", true], ["assemble", "pending", false]]);
// A marker without stages (an older pipeline): the report on disk is of the run
// before, and is called that; a first run has nothing to show.
seen = model.monitor({ ...going, stages: reported });
assert.equal(seen.source, "previous_report");
assert.equal(seen.rows.length, 3);
assert.equal(seen.rows.some((row) => row.current), false);
seen = model.monitor({ ...going, stages: null });
assert.equal(seen.source, null);
assert.equal(seen.now.stage, "plan");
// A marker of an interrupted run is not a run that is going.
seen = model.monitor({ state: "interrupted", running: going.running, stages: reported });
assert.equal(seen.source, "report");
assert.equal(seen.now, null);
// A request to stop: asked while it goes; honoured or too late in the report.
const asked = { requested_by: "Kim", requested_at: "t2" };
assert.deepEqual(model.monitor({ ...going, running: { ...going.running, stop_request: asked } })
  .stop, { who: "Kim", at: "t2", kind: "asked" });
assert.equal(model.monitor({ state: "cancelled", running: null, stages: reported,
  stop_request: { ...asked, honoured: true } }).stop.kind, "honoured");
assert.equal(model.monitor({ state: "completed", running: null, stages: reported,
  stop_request: { ...asked, honoured: false } }).stop.kind, "late");
for (const kind of ["asked", "honoured", "late"]) {
  assert.ok(model.text(texts, `monitor.stop_${kind}`, { who: "Kim", at: "t2" }).includes("Kim"));
}
for (const source of ["marker", "report", "previous_report"]) {
  assert.notEqual(model.text(texts, `monitor.from_${source}`), `monitor.from_${source}`);
}
assert.equal(model.stageLabel(texts, "plan"), `${texts.stage.plan} (plan)`);
assert.equal(model.stageLabel(texts, "rig"), "rig");
assert.equal(model.stageStatusLabel(texts, "pending"), texts.stage_status.pending);
assert.equal(model.stageStatusLabel(texts, "odd"), "odd");

// Output only of a process this ComfyUI started.
const job = { state: "ended", pid: 5, output: ["a", "b"] };
const node = { state: "running", pid: 6, output: ["c"] };
assert.equal(model.outputOf(none, { state: "none", output: [] }), null);
assert.deepEqual(model.outputOf(job, node), { by: "panel", pid: 5, running: false,
                                              lines: ["a", "b"] });
assert.deepEqual(model.outputOf(none, node), { by: "node", pid: 6, running: true,
                                               lines: ["c"] });
assert.equal(model.outputOf(null, undefined), null);
assert.equal(model.startedHere(none, { state: "none" }), false);
assert.equal(model.startedHere(none, node), true);
assert.equal(model.startedHere(null, null), false);

// A "no" is shown first, with its comment; nothing else is.
const no = { decision: "rejected", reviewer: "Lee", at: "t3", kind: "human",
             comment: "the hem is open" };
assert.deepEqual(model.heldBack({ ...open, state: "rejected", held_back: no }),
  { decision: "rejected", who: "Lee", at: "t3", comment: "the hem is open" });
assert.equal(model.heldBack({ ...open, state: "changes_requested",
  held_back: { ...no, decision: "changes_requested" } }).decision, "changes_requested");
assert.equal(model.heldBack({ ...open, state: "approved", held_back: no }), null);
assert.equal(model.heldBack({ ...open, state: "review_required", held_back: null }), null);
assert.equal(model.heldBack({ ...open, state: "rejected" }), null);   // an older pipeline
assert.ok(model.text(texts, "held.rejected", { who: "Lee", at: "t3" }).includes("Lee"));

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
// Keeping crossings is sent only with an approval of a request that lists some.
const crossing = { ...tear, pairs_to_keep: [{ a: "coat", b: "boots" }] };
const keeping = { reviewer: "Kim", keepPairs: true };
assert.equal(model.decisionBody(0, "run-1", crossing, "approve", keeping).keep_pairs, true);
assert.equal("keep_pairs" in model.decisionBody(0, "run-1", crossing, "reject", keeping), false);
assert.equal("keep_pairs" in model.decisionBody(0, "run-1", tear, "approve", keeping), false);
assert.equal("keep_pairs" in model.decisionBody(0, "run-1", crossing, "approve",
  { reviewer: "Kim" }), false);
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
assert.equal(ended({ status: "cancelled", stopped_at: "plan" }),
  model.text(texts, "resume.cancelled", { stage: "plan" }));
assert.notEqual(ended({ status: "cancelled", stopped_at: "plan" }), texts.resume.exit_1);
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
  { reason: "stale_request", rule: null, message: texts.error.stale_request,
    detail: "Changed." });
assert.equal(model.problemOf(texts, { reason: "something_new" }).message, texts.error.unknown);
assert.equal(model.problemOf(texts, null).reason, "unknown");

assert.equal(model.shouldPoll({ state: "running" }, none), true);
assert.equal(model.shouldPoll({ state: "approved" }, { state: "running" }), true);
assert.equal(model.shouldPoll({ state: "approved" }, { state: "ended" }), false);
assert.equal(model.shouldPoll(null, null), false);

// A request that was refused says which rule refused, each with what to change.
for (const rule of ["peer", "host", "origin", "site", "header", "content_type"]) {
  const found = model.problemOf(texts, { reason: "forbidden", detail: rule, message: "No." });
  assert.equal(found.message, texts.error[`forbidden_${rule}`], rule);
  assert.notEqual(found.message, texts.error.forbidden);
  assert.equal(found.rule, rule);
  assert.equal(found.detail, "No.");
}
assert.ok(texts.error.forbidden_peer.includes("allow_remote"));
assert.ok(texts.error.forbidden_host.includes("localhost"));
// A rule this panel does not know, and a refusal without one, fall back on the general sentence.
assert.equal(model.problemOf(texts, { reason: "forbidden", detail: "new_rule" }).message,
  texts.error.forbidden);
assert.equal(model.problemOf(texts, { reason: "forbidden" }).message, texts.error.forbidden);
assert.equal(model.problemOf(texts, { reason: "forbidden" }).rule, null);
// The detail of another reason is not a rule.
assert.equal(model.problemOf(texts, { reason: "not_found", detail: "peer" }).message,
  texts.error.not_found);
// Every error the routes can answer with has a sentence of its own.
for (const reason of ["forbidden", "not_found", "not_configured", "core_unavailable",
                      "core_outdated", "bad_input", "running", "stale_request", "conflict",
                      "not_approvable", "not_running", "interrupted", "cannot_check",
                      "network", "forbidden_comfyui", "routes_missing", "server_error"]) {
  assert.notEqual(model.problemOf(texts, { reason }).message, texts.error.unknown, reason);
}
// An answer that is not this package's JSON: who answered is told from the status.
assert.equal(model.reasonOfStatus(403), "forbidden_comfyui");
assert.equal(model.reasonOfStatus(404), "routes_missing");
assert.equal(model.reasonOfStatus(405), "routes_missing");
assert.equal(model.reasonOfStatus(500), "server_error");
assert.equal(model.reasonOfStatus(502), "server_error");
assert.equal(model.reasonOfStatus(418), "unknown");

// The settings view.
assert.equal(model.needsSetup({ configured: false }), true);
assert.equal(model.needsSetup({ configured: true }), false);
assert.equal(model.needsSetup(null), false);
assert.equal(model.needsSetup({}), false);          // an answer that does not say
assert.deepEqual(model.setupReasons({ roots: [{ runs: [
  { state: "unreadable", reason: "core_unavailable" },
  { state: "unreadable", reason: "core_unavailable" },
  { state: "unreadable", reason: "bad_input" },
  { state: "approved", reason: "core_unavailable" }] }] }), ["core_unavailable"]);
assert.deepEqual(model.setupReasons(null), []);

const checked = {
  check_version: "1.0", checked_at: "2026-12-24T03:00:00+00:00", ok: false, configured: false,
  counts: { ok: 1, warning: 1, problem: 1, not_checked: 1 },
  checks: [
    { id: "settings_file", status: "ok", message: "설정 파일을 읽었습니다", action: null,
      detail: null },
    { id: "python", status: "problem", message: "python을 실행하지 못했습니다",
      action: "고치세요", detail: "exit code 3: first\nsecond" },
    { id: "allow_remote", status: "warning", message: "켜져 있습니다", action: "끄세요",
      detail: null },
    { id: "later", status: "a_status_of_later", message: "", action: null, detail: null }],
  settings: {
    file: "C:/x/settings.json", file_found: false, example: "C:/x/settings.example.json",
    variables: [], output_roots: ["C:/out", "relative"], input_roots: [], python: null,
    pythonpath: null, blender: "C:/b/blender.exe", blender_from: "BLENDER_BIN", cwd: null,
    run_timeout_seconds: 7200, allow_remote: true },
  versions: { extension: "0.1.0", needs: { reviews_version: "1.2", result_version: "1.1" },
              python: null, core: null, core_interfaces: null, blender: "4.2.1",
              comfyui: null },
  comfyui: { folder: null, listen: null, port: null } };
const rows = model.checkRows(texts, checked);
assert.deepEqual(rows.map((row) => [row.status, row.label]), [
  ["ok", "정상"], ["problem", "문제"], ["warning", "주의"],
  ["not_checked", "a_status_of_later"]]);
assert.deepEqual(rows[1].detail, ["exit code 3: first", "second"]);
assert.equal(rows[1].action, "고치세요");
assert.equal(rows[0].action, null);
assert.equal(rows[3].message, "later");
assert.deepEqual(model.checkRows(texts, null), []);
assert.equal(model.checkSummary(texts, checked), "문제 1 · 주의 1 · 확인 안 함 1");
assert.equal(model.checkSummary(texts, {}), "문제 0 · 주의 0 · 확인 안 함 0");
const steps = model.firstSteps(texts, checked);
assert.equal(steps.length, 5);
assert.ok(steps[0].includes("C:/x/settings.json") && steps[0].includes("settings.example.json"));
assert.ok(steps[4].includes("다시 시작할 필요는 없습니다"));
const shown = Object.fromEntries(model.settingsRows(texts, checked));
assert.deepEqual(shown[texts.settings_view.file],
  [`C:/x/settings.json ${texts.settings_view.file_missing}`]);
assert.deepEqual(shown.output_roots, ["C:/out", "relative"]);
assert.deepEqual(shown.input_roots, [texts.settings_view.none]);
assert.deepEqual(shown.python, [texts.settings_view.none]);
assert.deepEqual(shown.blender, [`C:/b/blender.exe (${texts.check.blender_from_BLENDER_BIN})`]);
assert.deepEqual(shown.allow_remote, [texts.settings_view.on]);
assert.deepEqual(shown[texts.settings_view.run_timeout_seconds], ["7200"]);
assert.deepEqual(Object.fromEntries(model.settingsRows(texts, {
  settings: { blender: null, allow_remote: false } })).blender,
  [texts.settings_view.blender_none]);
const versions = Object.fromEntries(model.versionRows(texts, checked));
assert.equal(versions[texts.settings_view.v_extension], "0.1.0");
assert.equal(versions[texts.settings_view.v_core], texts.settings_view.v_unknown);
assert.equal(versions[texts.settings_view.v_interfaces], texts.settings_view.v_unknown);
assert.equal(versions[texts.settings_view.v_needs], "reviews_version 1.2, result_version 1.1");
assert.equal(versions[texts.settings_view.v_comfyui], texts.settings_view.v_unknown);
assert.equal(texts.settings_view.listen in versions, false);
const inComfy = Object.fromEntries(model.versionRows(texts, { ...checked,
  versions: { ...checked.versions, comfyui: "0.3.75" },
  comfyui: { folder: "C:/ComfyUI", listen: "0.0.0.0,::", port: 8188 } }));
assert.equal(inComfy[texts.settings_view.v_comfyui], "0.3.75");
assert.equal(inComfy[texts.settings_view.listen], "0.0.0.0,::, 8188");

// A plan or an asset workspace by itself: named by root, ID and scope.
assert.deepEqual(model.chosenQuery({ root: 1, run: "run-1", kind: "run" }),
  { root: 1, run: "run-1" });
assert.deepEqual(model.chosenQuery({ root: 1, run: "run-1" }), { root: 1, run: "run-1" });
assert.deepEqual(model.chosenQuery({ root: 0, run: "assembly-1", kind: "plan" }),
  { root: 0, run: "assembly-1", scope: "plan" });
assert.equal(model.pictureRoute(0, "asset-1", "review-0123456789abcdef", "a.png", "workspace"),
  "/modularcharacter/review/picture?root=0&run=asset-1&scope=workspace"
  + "&request=review-0123456789abcdef&name=a.png");
const stepBody = model.decisionBody(0, "assembly-1", open, "approve",
  { reviewer: " Kim ", comment: "", reviewed: [] }, "plan");
assert.deepEqual(stepBody, { root: 0, run: "assembly-1", scope: "plan",
  request_id: open.request_id, decision: "approve", reviewer: "Kim", comment: null,
  reviewed: [] });
assert.equal("scope" in model.decisionBody(0, "run-1", open, "approve", { reviewer: "Kim" }),
  false);
assert.equal(model.isStep({ scope: "plan" }), true);
assert.equal(model.isStep({ scope: "workspace" }), true);
assert.equal(model.isStep({ scope: "run" }), false);
assert.equal(model.isStep({}), false);
assert.equal(model.isStep(null), false);
const stepRoot = { steps: { items: [
  { kind: "plan", id: "assembly-1", state: "review_required", status: "rejected", waiting: 2 },
  { kind: "workspace", id: "asset-1", state: "clear", status: "completed" },
  { kind: "plan", id: "assembly-2", state: "unreadable", status: null, problem: "not JSON" },
  { kind: "run", id: "run-1", state: "clear" }, { kind: "other", id: "x" }] } };
assert.deepEqual(model.stepRows(texts, stepRoot).map((row) =>
  [row.kind, row.id, row.label, row.status, row.waiting, row.problem]), [
  ["plan", "assembly-1", texts.panel.kind_plan, texts.plan_status.rejected, 2, null],
  ["workspace", "asset-1", texts.panel.kind_workspace, null, 0, null],
  ["plan", "assembly-2", texts.panel.kind_plan, null, 0, "not JSON"]]);
assert.deepEqual(model.stepRows(texts, {}), []);
assert.deepEqual(model.stepRows(texts, { steps: { items: [], problem: "old" } }), []);
assert.equal(model.planStatusLabel(texts, "validated"), texts.plan_status.validated);
assert.equal(model.planStatusLabel(texts, "odd"), "odd");
assert.deepEqual(model.stepSummary(texts, { scope: "run" }), []);
assert.deepEqual(model.stepSummary(texts, { scope: "plan", plan: {
  status: "rejected", part_count: 2, accepted: 1,
  rejected: [{ part_id: "part-1", reason_codes: ["pose_not_validated", "x"] }] } }), [
  `${texts.plan_status.rejected} · ${model.text(texts, "panel.plan_parts",
    { count: 2, accepted: 1 })}`,
  `${texts.panel.plan_rejected}: part-1 (pose_not_validated, x)`]);
assert.deepEqual(model.stepSummary(texts, { scope: "workspace", workspace: {
  extraction: { part_count: 4 }, pose: { status: "needs_review" }, segmentation: null } }),
  [model.text(texts, "panel.workspace_parts",
    { count: 4, pose: "needs_review", segmentation: undefined })]);
// The words for a state: a step that is approved is not continued from the panel.
assert.equal(model.stateLabel(texts, "clear"), texts.state.clear);
assert.equal(model.stateHelp(texts, "approved", { scope: "plan" }),
  texts.state_help.approved_step);
assert.equal(model.stateHelp(texts, "approved", { scope: "run" }), texts.state_help.approved);
assert.equal(model.stateHelp(texts, "approved"), texts.state_help.approved);
assert.equal(model.stateHelp(texts, "clear", { scope: "workspace" }), texts.state_help.clear);
assert.equal(model.stateHelp(texts, "odd"), null);

console.log("review_model: ok");
