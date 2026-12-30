// What the review panel works out, without touching the page: which buttons
// are offered, what a form still lacks, what is sent. Kept apart from
// review_panel.js so that it runs under Node in the repository's tests.
//
// Nothing here decides whether something may be approved. The pipeline does;
// this only keeps the panel from sending what the pipeline would refuse as
// badly formed, and from offering a button that cannot work.

export const API = "/modularcharacter/review";
export const HEADER = "X-ModularCharacter-Review";
export const DECISIONS = ["approve", "reject", "request-changes"];
// Every state the pipeline gives a run, in the order a run can pass through them.
// There is no `queued`: the pipeline has no queue.
export const STATES = ["running", "review_required", "approved", "rejected",
  "changes_requested", "failed", "cancelled", "interrupted", "stale", "completed"];
// What the panel can look at. A plan or an asset workspace that was made a step
// at a time has no run; the pipeline lists it by itself, and gives it one state
// more: `clear`, when it asks nothing of a person.
export const KINDS = ["run", "plan", "workspace"];
export const STEP_STATES = ["review_required", "approved", "rejected", "changes_requested",
  "failed", "clear"];

/** A sentence of the texts file with its values put in; the key when it is missing. */
export function text(texts, key, values = {}) {
  let found = texts;
  for (const part of key.split(".")) {
    found = found && typeof found === "object" ? found[part] : undefined;
  }
  if (typeof found !== "string") return key;
  return found.replace(/\{(\w+)\}/g, (whole, name) =>
    name in values && values[name] !== null && values[name] !== undefined
      ? String(values[name]) : "–");
}

export function stateLabel(texts, state) {
  const key = `state.${state}`;
  const label = text(texts, key);
  return label === key ? text(texts, "state.unknown") + (state ? ` (${state})` : "") : label;
}

export function query(values) {
  return Object.entries(values)
    .map(([name, value]) => `${encodeURIComponent(name)}=${encodeURIComponent(String(value))}`)
    .join("&");
}

/** What names the thing that was chosen, for a route: the root's number and the
 *  ID, and the scope when it is not a run. */
export function chosenQuery(chosen) {
  const named = { root: chosen.root, run: chosen.run };
  if (chosen.kind && chosen.kind !== "run") named.scope = chosen.kind;
  return named;
}

/** The route of a picture: named by run, request and name, never by a path. */
export function pictureRoute(root, run, requestId, name, kind) {
  return `${API}/picture?${query({ ...chosenQuery({ root, run, kind }),
                                   request: requestId, name })}`;
}

/** Whether a listing is of a plan or an asset workspace by itself. */
export function isStep(listing) {
  return Boolean(listing && (listing.scope === "plan" || listing.scope === "workspace"));
}

/** The rows of "steps" under one output root: the asset workspaces and plans
 *  as the pipeline lists them, each with its kind in words. */
export function stepRows(texts, root) {
  const found = (root && root.steps && root.steps.items) || [];
  return found.filter((item) => KINDS.includes(item.kind) && item.kind !== "run")
    .map((item) => ({
      kind: item.kind, id: item.id, state: item.state, waiting: item.waiting || 0,
      label: text(texts, `panel.kind_${item.kind}`),
      status: item.kind === "plan" && item.status ? planStatusLabel(texts, item.status) : null,
      problem: item.problem || null, modified: item.modified || null,
    }));
}

export function planStatusLabel(texts, status) {
  const key = `plan_status.${status}`;
  const found = text(texts, key);
  return found === key ? String(status) : found;
}

/** The lines that say how far a plan or a workspace is, from what the pipeline
 *  lists of it. The state above them says only what it asks of a person. */
export function stepSummary(texts, listing) {
  if (!isStep(listing)) return [];
  if (listing.scope === "plan") {
    const plan = listing.plan || {};
    const lines = [`${planStatusLabel(texts, plan.status)} · ${text(texts, "panel.plan_parts",
      { count: plan.part_count, accepted: plan.accepted })}`];
    for (const part of plan.rejected || []) {
      lines.push(`${text(texts, "panel.plan_rejected")}: ${part.part_id} `
        + `(${(part.reason_codes || []).join(", ")})`);
    }
    return lines;
  }
  const found = listing.workspace || {};
  return [text(texts, "panel.workspace_parts", {
    count: (found.extraction || {}).part_count,
    pose: (found.pose || {}).status,
    segmentation: (found.segmentation || {}).status })];
}

/** Whether the pipeline would take a decision about this request at all. */
export function canDecide(listing, request) {
  return Boolean(listing && request && request.approvable
    && listing.state !== "running" && !listing.stale);
}

/** The states in which "continue the run" has a meaning: everything asked is
 *  approved, or the run ended before its end without failing (it was
 *  interrupted, or a person asked it to stop). */
export const RESUMABLE = ["approved", "interrupted", "cancelled"];

/** Whether "continue the run" is offered: one of those states, the report says
 *  how the run was given, and no resume started from here is still going. */
export function canResume(listing, job) {
  return Boolean(listing && listing.resume_command
    && RESUMABLE.includes(listing.state)
    && !(job && job.state === "running"));
}

/** Whether "stop before the next stage" is offered: the run is going, the
 *  pipeline can see its process on this computer (it refuses otherwise), and
 *  nobody has asked yet. */
export function canStop(listing) {
  const going = listing && listing.running;
  return Boolean(listing && listing.state === "running" && going
    && going.alive === true && !going.stop_request);
}

/** The body of POST /stop: the run, and who asks. */
export function stopBody(root, run, reviewer) {
  return { root, run, reviewer: String(reviewer || "").trim() };
}

/** The sentence under a state: what it means and what the person can do. */
export function stateHelp(texts, state, listing) {
  // An approved plan or workspace is not continued from the panel.
  const key = isStep(listing) && state === "approved"
    ? "state_help.approved_step" : `state_help.${state}`;
  const found = text(texts, key);
  return found === key ? null : found;
}

export function stageLabel(texts, stage) {
  const key = `stage.${stage}`;
  const found = text(texts, key);
  return found === key ? String(stage) : `${found} (${stage})`;
}

export function stageStatusLabel(texts, status) {
  const key = `stage_status.${status}`;
  const found = text(texts, key);
  return found === key ? String(status) : found;
}

function stageRows(stages, current) {
  return (stages || []).map((stage) => ({
    stage: stage.stage, status: stage.status,
    seconds: typeof stage.seconds === "number" ? stage.seconds : null,
    current: stage.stage === current && stage.status === "running",
    findings: stage.findings || [],
  }));
}

/** What the monitor shows of a run, from what the pipeline recorded and from
 *  nothing else.
 *
 *  `source` says where the rows are from: `marker` (the run that is going says
 *  where each stage stands; marker 1.2), `report` (the last report),
 *  `previous_report` (the run is going, its marker lists no stages, and the
 *  report on disk is of the run before: not this run's progress), or null.
 *  `now` is what the marker says while the run is going: the stage, when that
 *  stage began, and whether the process can be seen. There is no progress
 *  within a stage, and no percentage: nothing records one. */
export function monitor(listing) {
  if (!listing) return { source: null, rows: [], now: null, stop: null };
  const going = listing.running;
  const live = listing.state === "running" && going;
  const now = live ? {
    stage: going.stage || null, since: going.updated_at || null,
    started_at: going.started_at || null, pid: going.pid, alive: going.alive,
    problem: going.problem || null,
  } : null;
  const asked = live ? going.stop_request : listing.stop_request;
  const stop = asked ? {
    who: asked.requested_by, at: asked.requested_at,
    kind: live ? "asked" : asked.honoured ? "honoured" : "late",
  } : null;
  if (live && Array.isArray(going.stages)) {
    return { source: "marker", rows: stageRows(going.stages, going.stage), now, stop };
  }
  if (Array.isArray(listing.stages)) {
    return { source: live ? "previous_report" : "report",
             rows: stageRows(listing.stages, null), now, stop };
  }
  return { source: null, rows: [], now, stop };
}

/** The last lines of a process this ComfyUI started for the run, and who
 *  started it: the panel's "continue" (`job`), or a node (`node`). Null when
 *  neither did: a run started in a terminal has no output here. */
export function outputOf(job, node) {
  for (const [by, found] of [["panel", job], ["node", node]]) {
    if (found && found.state && found.state !== "none" && (found.output || []).length) {
      return { by, pid: found.pid, running: found.state === "running", lines: found.output };
    }
  }
  return null;
}

/** Whether this ComfyUI started a process for the run, as far as it remembers
 *  (its memory is gone when it restarts). */
export function startedHere(job, node) {
  return [job, node].some((found) => Boolean(found && found.state && found.state !== "none"));
}

/** What to show first of a request that was rejected or sent back: who said
 *  no, when, and their comment. Null for a request in any other state. */
export function heldBack(request) {
  const held = request && request.held_back;
  if (!held || !["rejected", "changes_requested"].includes(request.state)) return null;
  return { decision: held.decision, who: held.reviewer, at: held.at,
           comment: held.comment || null };
}

/** What a decision form still lacks, as a key of the texts, or null. */
export function formProblem(request, decision, form) {
  if (!String(form.reviewer || "").trim()) return "form.reviewer_needed";
  if (decision !== "approve" && !String(form.comment || "").trim()) {
    return "form.comment_needed";
  }
  if (decision === "approve" && request.pictures_required
      && !(form.reviewed || []).length) {
    return "form.pictures_needed";
  }
  return null;
}

/** The body of POST /decision. */
export function decisionBody(root, run, request, decision, form, kind) {
  const comment = String(form.comment || "").trim();
  return {
    ...chosenQuery({ root, run, kind }), request_id: request.request_id, decision,
    reviewer: String(form.reviewer || "").trim(),
    comment: comment || null,
    reviewed: [...(form.reviewed || [])],
    ...(decision === "approve" && form.keepPairs && pairsToKeep(request).length
      ? { keep_pairs: true } : {}),
  };
}

/** The crossings an approval of this request can keep for other assemblies. */
export function pairsToKeep(request) {
  return request.pairs_to_keep || [];
}

export function requestTitle(texts, request) {
  const subject = text(texts, `request.subject_${request.subject}`);
  return request.check ? `${subject}: ${request.check}` : subject;
}

/** The sentence for how a resume ended: from what `resume --json` said when it
 *  said something (`job.result`), which tells a run that stopped again from one
 *  that was refused because it is going; from the exit code otherwise. */
export function resumeOutcome(texts, job) {
  if (!job || job.state === "none") return null;
  if (job.state === "running") return text(texts, "resume.running", job);
  const result = job.result;
  if (result && result.status === "completed") return text(texts, "resume.exit_0");
  if (result && result.status === "needs_review") {
    return text(texts, "resume.stopped", { stage: result.stopped_at });
  }
  if (result && result.status === "failed") {
    return text(texts, "resume.failed", { stage: result.stopped_at });
  }
  if (result && result.status === "cancelled") {
    return text(texts, "resume.cancelled", { stage: result.stopped_at });
  }
  if (result && result.status === "refused") {
    return `${text(texts, "resume.refused")} ${result.message || ""}`.trim();
  }
  if (result && result.status === "error") {
    return `${text(texts, "resume.exit_2")} ${result.message || ""}`.trim();
  }
  const key = `resume.exit_${job.exit_code}`;
  const found = text(texts, key);
  return found === key ? text(texts, "resume.exit_other", { code: job.exit_code }) : found;
}

/** The reason to show for an answer that is not this package's JSON: ComfyUI
 *  itself answered (or nothing of this package is there to answer). */
export function reasonOfStatus(status) {
  if (status === 403) return "forbidden_comfyui";
  if (status === 404 || status === 405) return "routes_missing";
  if (status >= 500) return "server_error";
  return "unknown";
}

/** What to show for an answer that is not a success: the sentence for its
 *  reason, and the pipeline's own message as detail. A refusal (`forbidden`)
 *  names the rule that refused in `detail`, and each rule has a sentence of
 *  its own that says what to change. */
export function problemOf(texts, answer) {
  const reason = answer && answer.reason ? answer.reason : "unknown";
  const keys = [`error.${reason}`];
  if (reason === "forbidden" && answer.detail) keys.unshift(`error.forbidden_${answer.detail}`);
  const key = keys.find((candidate) => text(texts, candidate) !== candidate);
  return {
    reason,
    rule: reason === "forbidden" && answer.detail ? String(answer.detail) : null,
    message: key ? text(texts, key) : text(texts, "error.unknown"),
    detail: answer && answer.message ? String(answer.message) : null,
  };
}

// --- the settings view ----------------------------------------------------------------------

export const CHECK_STATUSES = ["ok", "warning", "problem", "not_checked"];

/** Whether the panel opens on the settings view: the routes answered and said
 *  that the settings do not yet name an output root and a Python. */
export function needsSetup(runs) {
  return Boolean(runs && runs.configured === false);
}

/** The reasons, each once, for which runs of the list could not be read, when
 *  they are of the setup and not of the run: one sentence above the list is
 *  then worth more than the same word on every row. */
export function setupReasons(runs) {
  const found = new Set();
  for (const root of (runs && runs.roots) || []) {
    for (const run of root.runs || []) {
      if (run.state === "unreadable"
          && ["core_unavailable", "not_configured", "core_outdated"].includes(run.reason)) {
        found.add(run.reason);
      }
    }
  }
  return [...found];
}

export function checkStatusLabel(texts, status) {
  const key = `check_status.${status}`;
  const found = text(texts, key);
  return found === key ? String(status) : found;
}

/** The checks as the view draws them. The sentences are the server's (Korean,
 *  from the same texts file); nothing is judged here. */
export function checkRows(texts, result) {
  return ((result && result.checks) || []).map((check) => ({
    id: check.id,
    status: CHECK_STATUSES.includes(check.status) ? check.status : "not_checked",
    label: checkStatusLabel(texts, check.status),
    message: String(check.message || check.id),
    action: check.action ? String(check.action) : null,
    detail: check.detail ? String(check.detail).split("\n") : [],
  }));
}

export function checkSummary(texts, result) {
  const counts = (result && result.counts) || {};
  return text(texts, "settings_view.summary", {
    problems: counts.problem || 0, warnings: counts.warning || 0,
    not_checked: counts.not_checked || 0 });
}

/** The steps of a first setup, shown while the settings are not yet usable. */
export function firstSteps(texts, result) {
  const file = result && result.settings ? result.settings.file : null;
  return [1, 2, 3, 4, 5].map((step) => text(texts, `settings_view.first_${step}`, { file }));
}

/** The settings in effect as rows of a name and lines. Paths are as they were
 *  written; of the environment only the names of this package's documented
 *  variables are shown, as the server gives them. */
export function settingsRows(texts, result) {
  const found = (result && result.settings) || {};
  const none = text(texts, "settings_view.none");
  const list = (values) => ((values || []).length ? values.map(String) : [none]);
  const one = (value) => [value === null || value === undefined || value === ""
    ? none : String(value)];
  const where = found.blender_from
    ? ` (${text(texts, `check.blender_from_${found.blender_from}`)})` : "";
  return [
    [text(texts, "settings_view.file"), [found.file
      ? `${found.file}${found.file_found ? "" : ` ${text(texts, "settings_view.file_missing")}`}`
      : none]],
    [text(texts, "settings_view.variables"), list(found.variables)],
    ["output_roots", list(found.output_roots)],
    ["input_roots", list(found.input_roots)],
    ["python", one(found.python)],
    ["pythonpath", one(found.pythonpath)],
    ["blender", [found.blender ? `${found.blender}${where}`
      : text(texts, "settings_view.blender_none")]],
    ["cwd", one(found.cwd)],
    [text(texts, "settings_view.run_timeout_seconds"), one(found.run_timeout_seconds)],
    ["allow_remote", [text(texts, found.allow_remote
      ? "settings_view.on" : "settings_view.off")]],
  ];
}

/** The versions found, as rows. What could not be learned says so. */
export function versionRows(texts, result) {
  const found = (result && result.versions) || {};
  const comfy = (result && result.comfyui) || {};
  const unknown = text(texts, "settings_view.v_unknown");
  const pairs = (values) => (values && typeof values === "object"
    ? Object.entries(values).map(([name, value]) => `${name} ${value}`).join(", ") : unknown);
  const rows = [
    [text(texts, "settings_view.v_extension"), found.extension || unknown],
    [text(texts, "settings_view.v_core"), found.core || unknown],
    [text(texts, "settings_view.v_interfaces"), pairs(found.core_interfaces)],
    [text(texts, "settings_view.v_needs"), pairs(found.needs)],
    [text(texts, "settings_view.v_python"), found.python || unknown],
    [text(texts, "settings_view.v_blender"), found.blender || unknown],
    [text(texts, "settings_view.v_comfyui"), found.comfyui || unknown],
  ];
  if (comfy.listen) {
    rows.push([text(texts, "settings_view.listen"),
      `${comfy.listen}${comfy.port ? `, ${comfy.port}` : ""}`]);
  }
  return rows;
}

/** Whether the listing should be asked for again by itself: while something
 *  is going that will change it. */
export function shouldPoll(listing, job) {
  return Boolean((job && job.state === "running") || (listing && listing.state === "running"));
}
