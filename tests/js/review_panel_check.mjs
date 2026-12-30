// The review panel under Node, against stand-ins for ComfyUI's page:
//   node review_panel_check.mjs <folder>
// where <folder> holds  extensions/review/{review_panel.js,review_model.js,texts.ko.json},
// scripts/app.js and scripts/api.js (stand-ins written by the test) and a
// package.json that makes them modules.
//
// The stand-ins are this file's: a few dozen lines that act like `document`, and
// an `app` and `api` that record what the panel asks. That the panel draws and
// sends the right things against them does not show that ComfyUI's frontend
// loads it; only a real ComfyUI can.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const folder = process.argv[2];

class FakeNode {}
class FakeText extends FakeNode {
  constructor(text) { super(); this.text = text; }
  get textContent() { return this.text; }
}
class FakeElement extends FakeNode {
  constructor(tag) {
    super();
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, className: "",
      id: "", value: "", checked: false, disabled: false, title: "", src: "", alt: "",
      type: "", open: false, placeholder: "", maxLength: -1, loading: "", style: "",
      scrollTop: 0 });
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  get firstChild() { return this.children[0] || null; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  setAttribute(name, value) { this.attributes[name] = value; }
  get textContent() { return this.children.map((child) => child.textContent).join(""); }
  fire(name, event = {}) { return this.listeners[name]({ target: this, ...event }); }
  all(test, found = []) {
    for (const child of this.children) {
      if (child instanceof FakeElement) {
        if (test(child)) found.push(child);
        child.all(test, found);
      }
    }
    return found;
  }
}
const head = new FakeElement("head");
globalThis.Node = FakeNode;
globalThis.document = {
  head,
  createElement: (tag) => new FakeElement(tag),
  createTextNode: (text) => new FakeText(text),
  getElementById: (id) => head.all((element) => element.id === id)[0] || null,
};
const stored = new Map();
globalThis.localStorage = {
  getItem: (key) => (stored.has(key) ? stored.get(key) : null),
  setItem: (key, value) => stored.set(key, String(value)),
};
const opened = [];
globalThis.window = { open: (url) => opened.push(url) };
globalThis.fetch = async (url) => ({
  json: async () => JSON.parse(readFileSync(fileURLToPath(url), "utf-8")) });

// What the server would answer, and what the panel asked.
const asked = [];
let answers = {};
const heard = {};
globalThis.__api = {
  fetchApi: async (route, options = {}) => {
    asked.push({ route, options });
    const name = `${options.method || "GET"} ${route.split("?")[0]}`;
    const [status, body] = answers[name](route, options);
    // A body of `undefined` stands for an answer that is not JSON (ComfyUI's own 404 page).
    return { ok: status < 400, status, json: async () => {
      if (body === undefined) throw new SyntaxError("not JSON");
      return body;
    } };
  },
  apiURL: (route) => `/api${route}`,
  addEventListener: (name, listener) => { heard[name] = listener; },
};
const registered = { extensions: [], tabs: [] };
globalThis.__app = {
  registerExtension: (extension) => registered.extensions.push(extension),
  extensionManager: { registerSidebarTab: (tab) => registered.tabs.push(tab) },
  graph: { getNodeById: (id) => ({ 1: { type: "ModularCharacterPrepareCharacter" },
                                   2: { type: "KSampler" } })[id] },
};

const texts = JSON.parse(readFileSync(
  path.join(folder, "extensions", "review", "texts.ko.json"), "utf-8"));
const model = await import(pathToFileURL(
  path.join(folder, "extensions", "review", "review_model.js")));
await import(pathToFileURL(path.join(folder, "extensions", "review", "review_panel.js")));
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));
const buttons = (element, label) =>
  element.all((found) => found.tag === "button" && found.textContent.includes(label));

// It registers one extension, and its tab once the page is set up.
assert.equal(registered.extensions.length, 1);
assert.equal(registered.extensions[0].name, "modularcharacter.review");
assert.equal(registered.tabs.length, 0);
await registered.extensions[0].setup();
const [tab] = registered.tabs;
assert.equal(tab.id, "modularcharacter-review");
assert.equal(tab.type, "custom");
assert.equal(tab.title, texts.panel.title);

// A node of this package shows the sentence it returned; another's is left alone.
{
  const [extension] = registered.extensions;
  class Prepare { addDOMWidget(name, type, element, options) {
    const widget = { name, element, options };
    (this.widgets ||= []).push(widget);
    return widget;
  } }
  let before = 0;
  Prepare.prototype.onExecuted = () => { before += 1; };
  extension.beforeRegisterNodeDef(Prepare, { name: "ModularCharacterPrepareCharacter" });
  const made = new Prepare();
  made.onExecuted({});
  assert.equal(made.widgets, undefined);
  made.onExecuted({ text: ["review <b>needed</b>"] });
  made.onExecuted({ text: ["done"] });
  assert.equal(before, 3);
  assert.equal(made.widgets.length, 1);
  assert.equal(made.widgets[0].element.textContent, "done");
  assert.equal(made.widgets[0].serialize, false);
  class Other {}
  extension.beforeRegisterNodeDef(Other, { name: "KSampler" });
  assert.equal(Other.prototype.onExecuted, undefined);
}

const pose = {
  request_id: "review-0123456789abcdef", subject: "pose", check: null, stage: "plan",
  scope: "asset", scope_id: "asset-aaaa", state: "review_required", result: "needs_review",
  approvable: true, refusal: null, pictures_required: false,
  findings: ["Converted assets need review. <img src=x onerror=alert(1)>"],
  files: { "pose-profile.json": "1".repeat(64) },
  pictures: [{ name: "pose_converted.png", path: "C:/out/runs/run-1/review/pose_converted.png",
               sha256: "2".repeat(64), of: null }],
  review_files: ["C:/out/asset-aaaa/review/pose_conversion.blend"], approval: null,
  history: [{ decision: "rejected", id: "decision-1", at: "2026-12-24T01:00:00+00:00",
              reviewer: "Lee", kind: "human", comment: "the left sleeve is torn",
              standing: null }],
};
const failed = { ...pose, request_id: "review-fedcba9876543210", subject: "validation",
                 check: "structure", state: "failed", result: "failed", approvable: false,
                 refusal: "structure is not a check a person can approve.", pictures: [],
                 history: [], review_files: [] };
const reported = [
  { stage: "materials", status: "skipped", started_at: null, seconds: null, findings: [] },
  { stage: "extract", status: "passed", started_at: "t0", seconds: 12.5,
    findings: ["hero.fbx: 2 parts. <b>bold</b>"] },
  { stage: "plan", status: "needs_review", started_at: "t1", seconds: 0.4, findings: [] },
  { stage: "assemble", status: "not_run", started_at: null, seconds: null, findings: [] }];
let listing = {
  reviews_version: "1.2", run_id: "run-1", report: "C:/out/runs/run-1/run-report.json",
  run_status: "needs_review", stopped_at: "plan", state: "review_required", stale: null,
  running: null, resume_command: 'modularcharacter resume "C:/out/runs/run-1"',
  finished_at: "2026-12-24T02:00:00+00:00", stages: reported, stop_request: null,
  validation: null,
  next_steps: ["Review the pose."], requests: [pose, failed] };
let node = { state: "none", pid: null, started_at: null, ended_at: null, output: [] };
let job = { state: "none", pid: null, started_at: null, ended_at: null, exit_code: null,
            output: [] };
answers = {
  "GET /modularcharacter/review/runs": () => [200, {
    configured: true, settings: "settings.json", problems: [], allow_remote: false,
    roots: [{ index: 0, path: "C:/out", more: 0, problem: null, runs: [{
      run_id: "run-1", state: listing.state, run_status: "needs_review", stopped_at: "plan",
      requests: 2, waiting: 1, stale: null, problem: null, modified: "2026-12-24" }] }] }],
  "GET /modularcharacter/review/reviews": () =>
    [200, { root: 0, run: "run-1", listing, job, node }],
};

const element = new FakeElement("div");
const cleanup = tab.render(element);
assert.equal(typeof cleanup, "function");
try {
  await settle();
  assert.ok(head.all((found) => found.tag === "style").length === 1);
  assert.ok(element.textContent.includes("run-1"));
  assert.ok(element.textContent.includes(texts.state.review_required));
  assert.ok(element.textContent.includes(texts.panel.choose_run));
  // Every request to a route carries the header the routes ask for.
  assert.ok(asked.length >= 1);
  assert.ok(asked.every((call) => call.options.headers["X-ModularCharacter-Review"] === "1"));

  // Choosing the run shows its requests.
  const [runButton] = element.all((found) => found.className.includes("mcr-run"));
  await runButton.fire("click");
  await settle();
  assert.ok(asked.some((call) =>
    call.route === "/modularcharacter/review/reviews?root=0&run=run-1"));
  const page = element.textContent;
  for (const expected of [pose.findings[0], "pose_converted.png", pose.review_files[0],
                          "the left sleeve is torn", texts.decision.rejected,
                          texts.request.not_approvable, failed.refusal, "Review the pose.",
                          pose.request_id]) {
    assert.ok(page.includes(expected), expected);
  }
  // The monitor shows the stages of the last report: label, status and seconds.
  assert.ok(page.includes(texts.monitor.title));
  assert.ok(page.includes(model.text(texts, "monitor.from_report",
    { finished_at: listing.finished_at })));
  const stageRows = () => element.all((found) => found.className.includes("mcr-stage"));
  assert.deepEqual(stageRows().map((row) => row.textContent), [
    `${texts.stage.materials} (materials)${texts.stage_status.skipped}`,
    `${texts.stage.extract} (extract)12.5초${texts.stage_status.passed}`,
    `${texts.stage.plan} (plan)0.4초${texts.stage_status.needs_review}`,
    `${texts.stage.assemble} (assemble)${texts.stage_status.not_run}`]);
  assert.ok(page.includes("hero.fbx: 2 parts. <b>bold</b>"));
  assert.equal(element.all((found) => found.tag === "b").length, 0);
  // A node of this package ends: the page is asked again by itself and shows what is
  // so now. Another package's node asks nothing.
  const count = () => asked.length;
  let sofar = count();
  heard.executing({ detail: "2" });
  heard.execution_success({ detail: {} });
  await settle();
  assert.equal(count(), sofar);
  const waiting = listing;
  listing = { ...listing, state: "completed", stopped_at: null, requests: [], next_steps: [] };
  heard.executing({ detail: "1" });
  heard.executing({ detail: null });
  heard.execution_success({ detail: {} });
  await settle();
  assert.equal(count(), sofar + 2);
  assert.ok(element.textContent.includes(texts.state_help.completed));
  listing = waiting;
  heard.executing({ detail: "1" });
  heard.execution_error({ detail: {} });
  await settle();
  assert.ok(element.textContent.includes(pose.request_id));
  // Nothing is going: no stop button, and no claim of output.
  assert.equal(buttons(element, texts.stop.button).length, 0);
  assert.ok(!page.includes(texts.monitor.output_none));
  // The state says what the person can do.
  assert.ok(page.includes(texts.state_help.review_required));
  // The rejection is not the request's state now (it is `review_required`), so it
  // is history and not shown as what holds the request back.
  assert.equal(element.all((found) => found.className.includes("mcr-held")).length, 0);
  // What a file says is put on the page as text: no element came of the markup in it.
  assert.equal(element.all((found) => found.attributes.onerror !== undefined
    || found.src === "x").length, 0);
  const [image] = element.all((found) => found.tag === "img");
  assert.equal(image.src, "/api/modularcharacter/review/picture?root=0&run=run-1"
    + "&request=review-0123456789abcdef&name=pose_converted.png");
  assert.ok(!image.src.includes("C:"));
  // Three buttons for the request that can be decided, none for the one that cannot,
  // and no "continue" while something waits.
  assert.equal(buttons(element, texts.request.approve).length, 1);
  assert.equal(buttons(element, texts.request.reject).length, 1);
  assert.equal(buttons(element, texts.request.request_changes).length, 1);
  assert.equal(buttons(element, texts.resume.button).length, 0);

  // Without a name nothing is sent.
  const posts = () => asked.filter((call) => call.options.method === "POST");
  await buttons(element, texts.request.approve)[0].fire("click");
  await settle();
  assert.equal(posts().length, 0);
  assert.ok(element.textContent.includes(texts.form.reviewer_needed));
  const [nameField] = element.all((found) => found.tag === "input" && found.type === "text");
  nameField.value = "김검토";
  nameField.fire("input");
  assert.equal(stored.get("modularcharacter.review.reviewer"), "김검토");
  // A "no" without a reason is not sent either.
  await buttons(element, texts.request.reject)[0].fire("click");
  await settle();
  assert.equal(posts().length, 0);
  assert.ok(element.textContent.includes(texts.form.comment_needed));

  // An approval with a comment and a picture ticked; Core refuses it as stale.
  const [comment] = element.all((found) => found.tag === "textarea");
  comment.value = "팔을 확인했습니다";
  comment.fire("input");
  const [tick] = element.all((found) => found.tag === "input" && found.type === "checkbox");
  tick.checked = true;
  tick.fire("change");
  answers["POST /modularcharacter/review/decision"] = () => [409, {
    status: "refused", reason: "stale_request", message: "Request changed. Nothing was recorded." }];
  await buttons(element, texts.request.approve)[0].fire("click");
  await settle();
  assert.equal(posts().length, 1);
  assert.equal(posts()[0].route, "/modularcharacter/review/decision");
  assert.equal(posts()[0].options.headers["Content-Type"], "application/json");
  assert.equal(posts()[0].options.headers["X-ModularCharacter-Review"], "1");
  assert.deepEqual(JSON.parse(posts()[0].options.body), {
    root: 0, run: "run-1", request_id: pose.request_id, decision: "approve",
    reviewer: "김검토", comment: "팔을 확인했습니다", reviewed: ["pose_converted.png"] });
  assert.ok(element.textContent.includes(texts.error.stale_request));
  assert.ok(element.textContent.includes("Request changed. Nothing was recorded."));
  // What was typed is still there after a refusal.
  assert.equal(element.all((found) => found.tag === "textarea")[0].value, "팔을 확인했습니다");

  // The same again, recorded; the run is then approved and can be continued.
  answers["POST /modularcharacter/review/decision"] = () => {
    listing = { ...listing, state: "approved", requests: [{ ...pose, state: "approved" }] };
    return [200, { status: "recorded", request_id: pose.request_id, decision: "approved",
                   written_to: "C:/out/asset-aaaa/approvals.json", run_state: "approved" }];
  };
  await buttons(element, texts.request.approve)[0].fire("click");
  await settle();
  assert.equal(posts().length, 2);
  assert.ok(element.textContent.includes("C:/out/asset-aaaa/approvals.json"));
  assert.ok(element.textContent.includes(texts.state_help.approved));
  const [resume] = buttons(element, texts.resume.button);
  assert.equal(resume.disabled, false);
  answers["POST /modularcharacter/review/resume"] = () => {
    job = { ...job, state: "running", pid: 4242, started_at: "now", output: ["Run run-1"] };
    return [202, { status: "started", job }];
  };
  await resume.fire("click");
  await settle();
  assert.equal(posts().length, 3);
  assert.deepEqual(JSON.parse(posts()[2].options.body), { root: 0, run: "run-1" });
  assert.ok(element.textContent.includes("4242"));
  assert.ok(element.textContent.includes("Run run-1"));
  assert.equal(buttons(element, texts.resume.button)[0].disabled, true);

  // While the run is going no request and no decision button is shown.
  const marked = [
    { stage: "materials", status: "skipped", seconds: null },
    { stage: "extract", status: "passed", seconds: 3.2 },
    { stage: "plan", status: "passed", seconds: 0.5 },
    { stage: "assemble", status: "passed", seconds: 8 },
    { stage: "validate", status: "running", seconds: null },
    { stage: "export", status: "pending", seconds: null }];
  listing = { ...listing, state: "running", requests: [], running: {
    pid: 4243, stage: "validate", started_at: "t-start", updated_at: "t-validate",
    alive: true, problem: null, stages: marked, stop_request: null } };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.state_help.running));
  assert.equal(buttons(element, texts.request.approve).length, 0);
  assert.equal(buttons(element, texts.resume.button).length, 0);

  // The monitor of a run that is going: the marker's stage and when it began,
  // every stage as the marker has it, the current one marked.
  let shown = element.textContent;
  assert.ok(shown.includes(model.text(texts, "monitor.now", { stage: "validate",
    since: "t-validate", started_at: "t-start", pid: 4243 })));
  assert.ok(shown.includes(texts.monitor.from_marker));
  assert.deepEqual(stageRows().map((row) => row.className.includes("mcr-current")),
    [false, false, false, false, true, false]);
  assert.ok(stageRows()[4].textContent.includes(texts.stage_status.running));
  assert.ok(stageRows()[5].textContent.includes(texts.stage_status.pending));
  assert.ok(!shown.includes("12.5초"));          // the report of the run before is not shown
  // The panel's own resume is going (its output is under "continue"), so the monitor
  // does not say that nothing here started the run.
  assert.ok(!shown.includes(texts.monitor.output_none));

  // "Stop before the next stage" sends the run and the reviewer's name, and no more.
  const [stopButton] = buttons(element, texts.stop.button);
  assert.equal(stopButton.disabled, false);
  assert.ok(shown.includes(texts.stop.help));
  answers["POST /modularcharacter/review/stop"] = () => {
    listing = { ...listing, running: { ...listing.running, stop_request: {
      requested_by: "김검토", requested_at: "t-stop", note: null } } };
    return [200, { status: "requested", stop_request: listing.running.stop_request }];
  };
  const before = posts().length;
  await stopButton.fire("click");
  await settle();
  assert.equal(posts().length, before + 1);
  assert.equal(posts()[before].route, "/modularcharacter/review/stop");
  assert.equal(posts()[before].options.headers["Content-Type"], "application/json");
  assert.equal(posts()[before].options.headers["X-ModularCharacter-Review"], "1");
  assert.deepEqual(JSON.parse(posts()[before].options.body),
    { root: 0, run: "run-1", reviewer: "김검토" });
  shown = element.textContent;
  assert.ok(shown.includes(texts.stop.requested));
  assert.ok(shown.includes(model.text(texts, "monitor.stop_asked",
    { who: "김검토", at: "t-stop" })));
  // Once asked, it is not asked again from here.
  assert.equal(buttons(element, texts.stop.button)[0].disabled, true);

  // A refusal is shown with its reason and the pipeline's sentence.
  listing = { ...listing, running: { ...listing.running, stop_request: null } };
  answers["POST /modularcharacter/review/stop"] = () => [409, {
    status: "refused", reason: "not_running", message: "No run is going in C:/out." }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  await buttons(element, texts.stop.button)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.error.not_running));
  assert.ok(element.textContent.includes("No run is going in C:/out."));

  // A run the pipeline cannot see going here (another host) gets no working button.
  listing = { ...listing, running: { ...listing.running, alive: null,
    problem: "The marker was written on another host (render-7)." } };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.equal(buttons(element, texts.stop.button)[0].disabled, true);
  assert.ok(element.textContent.includes("another host (render-7)"));
  assert.ok(element.textContent.includes(texts.stop.not_offered));

  // A node started the process: its last lines are shown, as text.
  job = { state: "none", pid: null, started_at: null, ended_at: null, exit_code: null,
          output: [] };
  node = { state: "running", pid: 5151, started_at: "now", ended_at: null,
           output: ["extract: passed", "<i>plan</i>"] };
  listing = { ...listing, running: { ...listing.running, alive: true, problem: null } };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  shown = element.textContent;
  assert.ok(shown.includes(model.text(texts, "monitor.output_node", { pid: 5151 })));
  assert.ok(shown.includes("extract: passed\n<i>plan</i>"));
  assert.equal(element.all((found) => found.tag === "i").length, 0);
  // Nobody here started it: said so, and nothing is made up.
  node = { state: "none", pid: null, started_at: null, ended_at: null, output: [] };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.monitor.output_none));

  // The run stopped as asked: cancelled, with who asked, and it can be given again.
  listing = { ...listing, state: "cancelled", run_status: "cancelled", stopped_at: "export",
    running: null, requests: [],
    stop_request: { requested_by: "김검토", requested_at: "t-stop", note: null, honoured: true },
    stages: [...reported.slice(0, 3),
             { stage: "export", status: "not_run", started_at: null, seconds: null,
               findings: [] }] };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  shown = element.textContent;
  assert.ok(shown.includes(texts.state.cancelled));
  assert.ok(shown.includes(texts.state_help.cancelled));
  assert.ok(shown.includes(model.text(texts, "monitor.stop_honoured",
    { who: "김검토", at: "t-stop" })));
  assert.equal(buttons(element, texts.stop.button).length, 0);
  assert.equal(buttons(element, texts.resume.button).length, 1);
  assert.equal(buttons(element, texts.resume.button)[0].disabled, false);

  // A request that was sent back shows the comment first and what can be done;
  // the buttons stay, because the same files can still be approved.
  const sentBack = { ...pose, state: "changes_requested", held_back: {
    decision: "changes_requested", reviewer: "Lee", at: "t-no", kind: "human",
    comment: "lower the <u>thigh</u> weights" } };
  const refused = { ...pose, request_id: "review-00000000000000aa", state: "rejected",
    held_back: { decision: "rejected", reviewer: "Park", at: "t-no2", kind: "human",
                 comment: "the hem is open" } };
  listing = { ...listing, state: "rejected", run_status: "needs_review", stopped_at: "plan",
              stop_request: null, requests: [sentBack, refused] };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  const held = element.all((found) => found.className.includes("mcr-held")
    && !found.className.includes("mcr-held-comment"));
  assert.equal(held.length, 2);
  assert.ok(held[0].className.includes("mcr-changes"));
  assert.ok(held[0].textContent.startsWith(model.text(texts, "held.changes_requested",
    { who: "Lee", at: "t-no" })));
  assert.ok(held[0].textContent.includes("lower the <u>thigh</u> weights"));
  assert.equal(element.all((found) => found.tag === "u").length, 0);
  assert.ok(held[1].textContent.startsWith(model.text(texts, "held.rejected",
    { who: "Park", at: "t-no2" })));
  for (const key of ["step_record", "step_change", "step_approve"]) {
    assert.ok(held[1].textContent.includes(texts.held[key]), key);
  }
  assert.ok(element.textContent.includes(texts.state_help.rejected));
  assert.equal(buttons(element, texts.request.approve).length, 2);
  assert.equal(buttons(element, texts.resume.button).length, 0);

  // A server that refuses the page says so in words.
  answers["GET /modularcharacter/review/runs"] = () => [403, {
    status: "error", reason: "forbidden", message: "Only requests from this computer." }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.error.forbidden));

  // With the rule that refused, it says what to change for that rule.
  answers["GET /modularcharacter/review/runs"] = () => [403, {
    status: "error", reason: "forbidden", detail: "host",
    message: "Only requests addressed to this computer." }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.error.forbidden_host));
  assert.ok(!element.textContent.includes(texts.error.forbidden_peer));
  assert.ok(element.textContent.includes("Only requests addressed to this computer."));

  // An answer that is not this package's: ComfyUI's own refusal, and no route at all.
  answers["GET /modularcharacter/review/runs"] = () => [403, undefined];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.error.forbidden_comfyui));
  answers["GET /modularcharacter/review/runs"] = () => [404, undefined];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.error.routes_missing));

  // Runs the pipeline could not be asked about: said once above the list.
  answers["GET /modularcharacter/review/runs"] = () => [200, {
    configured: true, settings: "settings.json", problems: [], allow_remote: false,
    roots: [{ index: 0, path: "C:/out", more: 0, problem: null, runs: ["run-1", "run-2"].map(
      (run_id) => ({ run_id, state: "unreadable", reason: "core_unavailable",
                     problem: "ModularCharacter could not be started", requests: 0,
                     waiting: 0, stale: null, modified: "2026-12-24" })) }] }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.equal(element.all((found) => found.className === "mcr-error"
    && found.textContent === texts.error.core_unavailable).length, 1);

  // The settings view: asked for by its button, drawn from what the check answers.
  const check = {
    check_version: "1.0", checked_at: "2026-12-24T03:00:00+00:00", ok: false,
    configured: true, counts: { ok: 1, warning: 0, problem: 1, not_checked: 1 },
    checks: [
      { id: "settings_file", status: "ok", message: "설정 파일을 읽었습니다: C:/x/settings.json",
        action: null, detail: null },
      { id: "core", status: "problem", message: "ModularCharacter를 실행하지 못했습니다",
        action: "pip install -e . <b>하세요</b>", detail: "exit code 1: No module named x" },
      { id: "models", status: "not_checked", message: "모델은 확인하지 않습니다", action: null,
        detail: null }],
    settings: { file: "C:/x/settings.json", file_found: true,
                example: "C:/x/settings.example.json", variables: [],
                output_roots: ["C:/out"], input_roots: ["C:/characters"],
                python: "C:/venv/python.exe", pythonpath: null,
                blender: "C:/b/blender.exe", blender_from: "settings", cwd: null,
                run_timeout_seconds: 7200, allow_remote: false },
    versions: { extension: "0.1.0", needs: { reviews_version: "1.2", result_version: "1.1" },
                python: "3.11.4", core: null, core_interfaces: null, blender: "4.2.1",
                comfyui: "0.3.75" },
    comfyui: { folder: "C:/ComfyUI", listen: "127.0.0.1", port: 8188 } };
  let checks = 0;
  answers["GET /modularcharacter/review/check"] = () => { checks += 1; return [200, check]; };
  assert.equal(checks, 0);                 // not asked for before anybody opens the view
  await buttons(element, texts.panel.open_settings)[0].fire("click");
  await settle();
  assert.equal(checks, 1);
  const sent = asked[asked.length - 1];
  assert.equal(sent.route, "/modularcharacter/review/check");
  assert.equal(sent.options.method, undefined);          // a GET, with nothing in it
  assert.equal(sent.options.body, undefined);
  assert.equal(sent.options.headers["X-ModularCharacter-Review"], "1");
  let view = element.textContent;
  for (const expected of [texts.settings_view.title, texts.settings_view.intro,
                          texts.settings_view.reread, check.checks[0].message,
                          check.checks[1].message, "pip install -e . <b>하세요</b>",
                          "exit code 1: No module named x", texts.check_status.problem,
                          texts.check_status.not_checked, "C:/out", "C:/characters",
                          "C:/venv/python.exe", `C:/b/blender.exe (${texts.check.blender_from_settings})`,
                          "0.1.0", "3.11.4", "4.2.1", "0.3.75", "127.0.0.1, 8188",
                          texts.settings_view.v_unknown, texts.settings_view.v_frontend,
                          model.checkSummary(texts, check)]) {
    assert.ok(view.includes(expected), expected);
  }
  assert.equal(element.all((found) => found.tag === "b").length, 0);     // text, never markup
  // Set up already: the steps of a first setup are not shown, and the runs are not either.
  assert.ok(!view.includes(texts.settings_view.first_title));
  assert.equal(element.all((found) => found.className.includes("mcr-run")).length, 0);
  // Nothing can be changed from here: the view has no field and two buttons.
  assert.equal(element.all((found) => found.tag === "textarea").length, 0);
  assert.equal(element.all((found) => found.tag === "input").length, 1);  // the reviewer's name
  // "Check again" asks again.
  await buttons(element, texts.settings_view.again)[0].fire("click");
  await settle();
  assert.equal(checks, 2);
  // A check that is refused says why.
  answers["GET /modularcharacter/review/check"] = () => [403, {
    status: "error", reason: "forbidden", detail: "peer", message: "Not from here." }];
  await buttons(element, texts.settings_view.again)[0].fire("click");
  await settle();
  view = element.textContent;
  assert.ok(view.includes(texts.settings_view.cannot));
  assert.ok(view.includes(texts.error.forbidden_peer));
  assert.ok(!view.includes(check.checks[0].message));
  // Back to the runs.
  await buttons(element, texts.panel.open_runs)[0].fire("click");
  await settle();
  assert.equal(element.all((found) => found.className.includes("mcr-run")).length, 2);
  assert.ok(!element.textContent.includes(texts.settings_view.intro));

  // What was made a step at a time: the plans and asset workspaces under a root are
  // listed below its runs, and one is chosen and decided as a run is.
  const seam = { ...pose, request_id: "review-00000000000000aa", subject: "validation",
                 check: "seams", stage: "validate", scope: "assembly", scope_id: "assembly-1",
                 pictures: [{ name: "seams.png", path: "C:/out/assemblies/assembly-1/x.png",
                              sha256: "3".repeat(64), of: null }],
                 history: [], review_files: [] };
  let planListing = {
    reviews_version: "1.3", scope: "plan", scope_id: "assembly-1", run_id: null, report: null,
    run_status: null, stopped_at: null, state: "review_required", stale: null, running: null,
    resume_command: null, finished_at: null, stages: null, stop_request: null,
    validation: { result: "needs_review", checks: { seams: "needs_review" } },
    next_steps: [], requests: [seam],
    plan: { status: "assembled", part_count: 3, accepted: 2,
            rejected: [{ part_id: "part-9", reason_codes: ["pose_not_validated"] }] } };
  answers["GET /modularcharacter/review/runs"] = () => [200, {
    configured: true, settings: "settings.json", problems: [], allow_remote: false,
    roots: [{ index: 0, path: "C:/out", more: 0, problem: null, runs: [],
              steps: { more: 0, problem: null, reason: null, items: [
                { kind: "plan", id: "assembly-1", state: planListing.state,
                  status: "assembled", requests: 1, waiting: 1, problem: null,
                  modified: "2026-12-24" },
                { kind: "workspace", id: "asset-aaaa", state: "clear", status: "completed",
                  requests: 0, waiting: 0, problem: null, modified: "2026-12-23" },
                { kind: "run", id: "run-9", state: "clear" }] } }] }];
  const runReviews = answers["GET /modularcharacter/review/reviews"];
  answers["GET /modularcharacter/review/reviews"] = () =>
    [200, { root: 0, run: "assembly-1", scope: "plan", listing: planListing, job, node }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  view = element.textContent;
  assert.ok(view.includes(texts.panel.steps) && view.includes(texts.panel.steps_hint));
  const stepButtons = element.all((found) => found.className.includes("mcr-run"));
  assert.deepEqual(stepButtons.map((found) => found.textContent), [
    `${texts.panel.kind_plan} assembly-1${texts.plan_status.assembled}`
      + `${model.text(texts, "panel.waiting", { count: 1 })}${texts.state.review_required}`,
    `${texts.panel.kind_workspace} asset-aaaa${texts.state.clear}`]);
  await stepButtons[0].fire("click");
  await settle();
  assert.ok(asked.some((call) =>
    call.route === "/modularcharacter/review/reviews?root=0&run=assembly-1&scope=plan"));
  view = element.textContent;
  for (const expected of [texts.panel.step_status, texts.panel.step_no_resume,
                          model.text(texts, "panel.plan_parts", { count: 3, accepted: 2 }),
                          `${texts.panel.plan_rejected}: part-9 (pose_not_validated)`,
                          seam.request_id, texts.state_help.review_required]) {
    assert.ok(view.includes(expected), expected);
  }
  // It is no run: nothing to continue, nothing to stop, no monitor.
  assert.equal(buttons(element, texts.resume.button).length, 0);
  assert.equal(buttons(element, texts.stop.button).length, 0);
  assert.ok(!view.includes(texts.monitor.title));
  const [stepImage] = element.all((found) => found.tag === "img");
  assert.equal(stepImage.src, "/api/modularcharacter/review/picture?root=0&run=assembly-1"
    + "&scope=plan&request=review-00000000000000aa&name=seams.png");
  const stepsBefore = posts().length;
  answers["POST /modularcharacter/review/decision"] = () => {
    planListing = { ...planListing, state: "approved",
                    requests: [{ ...seam, state: "approved" }] };
    return [200, { status: "recorded", request_id: seam.request_id, decision: "approved",
                   written_to: "C:/out/assemblies/assembly-1/validation-approvals.json",
                   run_state: "approved" }];
  };
  // No crossing can be kept here, so nothing offers it; then the listing has one.
  const keepLabel = model.text(texts, "request.keep_pairs", { pairs: "coat · boots" });
  assert.ok(!element.textContent.includes(keepLabel));
  planListing = { ...planListing, requests: [
    { ...seam, pairs_to_keep: [{ a: "coat", b: "boots" }] }] };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(keepLabel));
  const boxes = element.all((found) => found.tag === "input" && found.type === "checkbox");
  const keepBox = boxes[boxes.length - 1];
  keepBox.checked = true;
  await keepBox.fire("change");
  await buttons(element, texts.request.approve)[0].fire("click");
  await settle();
  assert.equal(posts().length, stepsBefore + 1);
  assert.equal(JSON.parse(posts()[stepsBefore].options.body).keep_pairs, true);
  const stepSent = JSON.parse(posts()[stepsBefore].options.body);
  assert.deepEqual([stepSent.root, stepSent.run, stepSent.scope, stepSent.request_id,
                    stepSent.decision],
    [0, "assembly-1", "plan", seam.request_id, "approve"]);
  assert.equal("kind" in stepSent, false);
  view = element.textContent;
  assert.ok(view.includes(texts.state_help.approved_step));
  assert.ok(!view.includes(texts.state_help.approved));
  assert.equal(buttons(element, texts.resume.button).length, 0);
  // A pipeline that does not list steps: the runs stay, and the panel says why.
  answers["GET /modularcharacter/review/runs"] = () => [200, {
    configured: true, settings: "settings.json", problems: [], allow_remote: false,
    roots: [{ index: 0, path: "C:/out", more: 0, problem: null, runs: [],
              steps: { items: [], more: 0, reason: "core_outdated",
                       problem: "This ModularCharacter does not list workspaces." } }] }];
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.ok(element.textContent.includes(texts.panel.steps_problem));
  assert.ok(element.textContent.includes("This ModularCharacter does not list workspaces."));
  answers["GET /modularcharacter/review/reviews"] = runReviews;

  // Not set up yet: the panel opens on the settings view by itself, with the steps.
  answers["GET /modularcharacter/review/runs"] = () => [200, {
    configured: false, settings: null, problems: [], allow_remote: false, roots: [] }];
  const unset = { ...check, configured: false,
    settings: { ...check.settings, file_found: false, output_roots: [], python: null } };
  answers["GET /modularcharacter/review/check"] = () => { checks += 1; return [200, unset]; };
  await buttons(element, texts.panel.refresh)[0].fire("click");
  await settle();
  assert.equal(checks, 3);
  view = element.textContent;
  assert.ok(view.includes(texts.settings_view.first_title));
  for (const step of model.firstSteps(texts, unset)) assert.ok(view.includes(step), step);
  assert.ok(view.includes(`C:/x/settings.json ${texts.settings_view.file_missing}`));
  assert.equal(element.all((found) => found.tag === "li").length, 5);
  // Only once by itself: back at the runs it stays there and says where to look.
  await buttons(element, texts.panel.open_runs)[0].fire("click");
  await settle();
  assert.equal(checks, 3);
  assert.ok(element.textContent.includes(texts.panel.not_configured));
  assert.ok(!element.textContent.includes(texts.settings_view.first_title));
} finally {
  cleanup();
}
console.log("review_panel: ok");
