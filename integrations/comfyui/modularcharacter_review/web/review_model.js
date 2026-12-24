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

/** The route of a picture: named by run, request and name, never by a path. */
export function pictureRoute(root, run, requestId, name) {
  return `${API}/picture?${query({ root, run, request: requestId, name })}`;
}

/** Whether the pipeline would take a decision about this request at all. */
export function canDecide(listing, request) {
  return Boolean(listing && request && request.approvable
    && listing.state !== "running" && !listing.stale);
}

/** Whether "continue the run" is offered: everything asked is approved (or the
 *  run was interrupted), the report says how the run was given, and no resume
 *  started from here is still going. */
export function canResume(listing, job) {
  return Boolean(listing && listing.resume_command
    && (listing.state === "approved" || listing.state === "interrupted")
    && !(job && job.state === "running"));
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
export function decisionBody(root, run, request, decision, form) {
  const comment = String(form.comment || "").trim();
  return {
    root, run, request_id: request.request_id, decision,
    reviewer: String(form.reviewer || "").trim(),
    comment: comment || null,
    reviewed: [...(form.reviewed || [])],
  };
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

/** What to show for an answer that is not a success: the sentence for its
 *  reason, and the pipeline's own message as detail. */
export function problemOf(texts, answer) {
  const reason = answer && answer.reason ? answer.reason : "unknown";
  const key = `error.${reason}`;
  const found = text(texts, key);
  return {
    reason,
    message: found === key ? text(texts, "error.unknown") : found,
    detail: answer && answer.message ? String(answer.message) : null,
  };
}

/** Whether the listing should be asked for again by itself: while something
 *  is going that will change it. */
export function shouldPoll(listing, job) {
  return Boolean((job && job.state === "running") || (listing && listing.state === "running"));
}
