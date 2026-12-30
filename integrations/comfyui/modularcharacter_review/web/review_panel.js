// The review panel: a sidebar tab that shows the runs of the ModularCharacter
// pipeline and what each asks of a person, and sends the answers to the routes
// of this package. Plain ES modules, no build step.
//
// Everything shown comes from the pipeline through those routes; the panel
// keeps nothing but the reviewer's name (in this browser) and what is being
// typed. Text from files is put on the page as text, never as markup.

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import * as model from "./review_model.js";

const REVIEWER_KEY = "modularcharacter.review.reviewer";
const POLL_MS = 3000;
const STYLE_ID = "modularcharacter-review-style";
const NODE_PREFIX = "ModularCharacter";
const SAID = "modularcharacter_said";   // the name of the widget that shows a node's sentence
const NOTICE_MS = 2000;                 // from a node's start to the run it starts being marked

const STYLE = `
.mcr { box-sizing: border-box; height: 100%; overflow-y: auto; padding: 10px;
  color: var(--fg-color, #ddd); font-size: 13px; line-height: 1.45; overflow-wrap: anywhere; }
.mcr * { box-sizing: border-box; }
.mcr h2 { font-size: 15px; margin: 0 0 8px; }
.mcr h3 { font-size: 13px; margin: 12px 0 4px; }
.mcr h4 { font-size: 12px; margin: 10px 0 2px; opacity: .8; }
.mcr button { cursor: pointer; padding: 4px 10px; border-radius: 4px;
  border: 1px solid var(--border-color, #555); background: var(--comfy-input-bg, #333);
  color: inherit; font: inherit; }
.mcr button:disabled { cursor: default; opacity: .45; }
.mcr input[type=text], .mcr textarea { width: 100%; padding: 4px 6px; border-radius: 4px;
  border: 1px solid var(--border-color, #555); background: var(--comfy-input-bg, #222);
  color: inherit; font: inherit; }
.mcr textarea { min-height: 54px; resize: vertical; }
.mcr-row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.mcr-hint { font-size: 11px; opacity: .7; margin: 2px 0 8px; }
.mcr-path { font-family: monospace; font-size: 11px; word-break: break-all;
  user-select: all; }
.mcr-badge { display: inline-block; padding: 0 7px; border-radius: 9px; font-size: 11px;
  border: 1px solid currentColor; white-space: nowrap; }
.mcr-s-approved, .mcr-s-completed, .mcr-s-clear { color: #6c6; }
.mcr-s-review_required, .mcr-s-interrupted, .mcr-s-changes_requested { color: #db5; }
.mcr-s-failed, .mcr-s-rejected, .mcr-s-stale, .mcr-s-unreadable { color: #e77; }
.mcr-s-running, .mcr-s-pending, .mcr-s-cancelled { color: #7bd; }
.mcr-s-passed { color: #6c6; }
.mcr-s-needs_review { color: #db5; }
.mcr-s-not_run, .mcr-s-skipped { opacity: .6; }
.mcr-stage { display: flex; gap: 6px; align-items: baseline; margin: 2px 0; }
.mcr-stage.mcr-current { font-weight: bold; }
.mcr-held { border: 1px solid #e77; border-radius: 4px; padding: 6px 8px; margin: 6px 0; }
.mcr-held.mcr-changes { border-color: #db5; }
.mcr-held-comment { font-size: 14px; font-weight: bold; margin: 4px 0; white-space: pre-wrap; }
.mcr-run { display: flex; justify-content: space-between; gap: 6px; width: 100%;
  text-align: left; margin: 2px 0; }
.mcr-run.mcr-chosen { outline: 2px solid var(--p-primary-color, #7bd); }
.mcr-card { border: 1px solid var(--border-color, #555); border-radius: 6px;
  padding: 8px; margin: 8px 0; }
.mcr-note { border-left: 3px solid #db5; padding: 4px 8px; margin: 6px 0; }
.mcr-error { border-left: 3px solid #e77; padding: 4px 8px; margin: 6px 0; }
.mcr-ok { border-left: 3px solid #6c6; padding: 4px 8px; margin: 6px 0; }
.mcr ul { margin: 2px 0; padding-left: 18px; }
.mcr-pictures { display: flex; flex-direction: column; gap: 8px; }
.mcr-picture img { display: block; max-width: 100%; border-radius: 4px;
  background: #111; cursor: zoom-in; }
.mcr pre { max-height: 220px; overflow: auto; font-size: 11px; padding: 6px;
  background: rgba(0, 0, 0, .3); white-space: pre-wrap; word-break: break-all; }
.mcr details summary { cursor: pointer; font-size: 12px; opacity: .8; }
.mcr-s-ok { color: #6c6; }
.mcr-said { box-sizing: border-box; width: 100%; height: 100%; margin: 0; padding: 6px;
  overflow: auto; font: 11px/1.4 sans-serif; white-space: pre-wrap; overflow-wrap: anywhere;
  color: var(--input-text, #ddd); background: var(--comfy-input-bg, #222); user-select: text; }
.mcr-s-warning { color: #db5; }
.mcr-s-problem { color: #e77; }
.mcr-s-not_checked { opacity: .6; }
.mcr-check { border-left: 3px solid var(--border-color, #555); padding: 4px 8px; margin: 6px 0; }
.mcr-check.mcr-c-ok { border-left-color: #6c6; }
.mcr-check.mcr-c-warning { border-left-color: #db5; }
.mcr-check.mcr-c-problem { border-left-color: #e77; }
.mcr-table { display: grid; grid-template-columns: minmax(90px, auto) 1fr; gap: 2px 8px;
  margin: 4px 0; }
.mcr-table > .mcr-name { opacity: .8; }
`;

/** An element with properties and children. Strings become text nodes. */
function h(tag, properties = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (value === null || value === undefined || value === false) continue;
    if (name === "class") element.className = value;
    else if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name in element) element[name] = value;
    else element.setAttribute(name, value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

/** Ask one of this package's routes. Always resolves: `ok`, `status`, `answer`. */
async function ask(route, body) {
  const options = { headers: { [model.HEADER]: "1" }, cache: "no-store" };
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await api.fetchApi(route, options);
  } catch (error) {
    return { ok: false, status: 0, answer: { reason: "network", message: String(error) } };
  }
  let answer;
  try {
    answer = await response.json();
  } catch (error) {
    // Not this package's JSON: ComfyUI itself answered, or nothing did.
    answer = { reason: model.reasonOfStatus(response.status) };
  }
  return { ok: response.ok, status: response.status, answer };
}

function pictureUrl(chosen, requestId, name) {
  const route = model.pictureRoute(chosen.root, chosen.run, requestId, name, chosen.kind);
  return typeof api.apiURL === "function" ? api.apiURL(route) : route;
}

async function loadTexts() {
  try {
    const response = await fetch(new URL("./texts.ko.json", import.meta.url));
    return await response.json();
  } catch (error) {
    console.error("[modularcharacter.review] the texts could not be loaded", error);
    return {};
  }
}

function addStyle() {
  if (!document.getElementById(STYLE_ID)) {
    document.head.append(h("style", { id: STYLE_ID }, STYLE));
  }
}

/** Show on a node the sentence it returned (`ui.text`). ComfyUI's page does not
 *  show it by itself, and "stopped for review" is no error: without this a
 *  person sees only that the job is done. Never saved with the workflow. */
function showSaid(node, output) {
  const said = [].concat((output && output.text) || []).join("\n");
  let widget = (node.widgets || []).find((one) => one.name === SAID);
  if (!widget) {
    if (!said || typeof node.addDOMWidget !== "function") return;
    addStyle();
    widget = node.addDOMWidget(SAID, "text", h("pre", { class: "mcr-said" }),
      { serialize: false, getMinHeight: () => 90 });
    widget.serialize = false;
  }
  widget.element.replaceChildren(document.createTextNode(said));
}

class ReviewPanel {
  constructor(texts) {
    this.texts = texts;
    this.root = null;          // the element ComfyUI gave
    this.runs = null;          // answer of GET /runs
    this.runsProblem = null;
    this.chosen = null;        // { root, run, kind }: kind is run, plan or workspace
    this.detail = null;        // { listing, job }
    this.detailProblem = null;
    this.forms = new Map();    // request ID -> { comment, reviewed: Set of names }
    this.messages = new Map(); // request ID -> { kind, lines }
    this.resumeMessage = null;
    this.stopMessage = null;
    this.busy = false;
    this.timer = null;
    this.view = "runs";        // or "settings"
    this.check = null;         // answer of GET /check
    this.checkProblem = null;
    this.checking = false;
    this.openedSettings = false;   // the settings view was opened by itself once
  }

  t(key, values) { return model.text(this.texts, key, values); }

  get reviewer() {
    try { return localStorage.getItem(REVIEWER_KEY) || ""; } catch (error) { return ""; }
  }

  set reviewer(name) {
    try { localStorage.setItem(REVIEWER_KEY, name); } catch (error) { /* not remembered */ }
  }

  mount(element) {
    addStyle();
    this.unmount();            // the tab may be drawn again without having been closed
    this.root = element;
    this.render();
    this.refresh();
    this.timer = setInterval(() => this.poll(), POLL_MS);
    return () => this.unmount();
  }

  unmount() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    this.root = null;
  }

  // --- asking ---------------------------------------------------------------------------

  async refresh() {
    this.busy = true;
    this.render();
    const { ok, answer } = await ask(`${model.API}/runs`);
    this.runs = ok ? answer : null;
    this.runsProblem = ok ? null : model.problemOf(this.texts, answer);
    if (this.chosen) await this.loadDetail();
    this.busy = false;
    // Not set up yet: the panel opens on the settings view, once. After that
    // the person chooses the view.
    if (model.needsSetup(this.runs) && !this.openedSettings) {
      this.openedSettings = true;
      await this.showSettings();
      return;
    }
    this.render();
  }

  /** Open the settings view and run the setup check. */
  async showSettings() {
    this.view = "settings";
    await this.loadCheck();
  }

  showRuns() {
    this.view = "runs";
    this.render();
    this.refresh();
  }

  /** Ask the server to check the setup. It starts the pipeline's Python and
   *  Blender for a moment, so it is asked for only here and by the button. */
  async loadCheck() {
    if (this.checking) return;
    this.checking = true;
    this.render();
    const { ok, answer } = await ask(`${model.API}/check`);
    this.check = ok ? answer : null;
    this.checkProblem = ok ? null : model.problemOf(this.texts, answer);
    this.checking = false;
    this.render();
  }

  async loadDetail() {
    if (!this.chosen) return;
    const chosen = this.chosen;
    const { ok, answer } = await ask(
      `${model.API}/reviews?${model.query(model.chosenQuery(chosen))}`);
    if (this.chosen !== chosen) return;       // another run was chosen meanwhile
    this.detail = ok ? answer : null;
    this.detailProblem = ok ? null : model.problemOf(this.texts, answer);
    // "It stops after this stage" is said of a run that is going, and of no other.
    if (ok && answer.listing.state !== "running" && this.stopMessage
        && this.stopMessage.kind === "ok") this.stopMessage = null;
  }

  async choose(root, run, kind = "run") {
    this.chosen = { root, run, kind };
    this.detail = null;
    this.detailProblem = null;
    this.resumeMessage = null;
    this.stopMessage = null;
    this.messages.clear();
    this.forms.clear();
    this.render();
    await this.loadDetail();
    this.render();
  }

  /** Ask again while something is going, and draw again only when it differs:
   *  drawing again takes the cursor out of a field somebody is typing in. */
  async poll() {
    if (!this.root || !this.chosen || this.busy || !this.detail) return;
    if (this.view !== "runs") return;
    if (!model.shouldPoll(this.detail.listing, this.detail.job)) return;
    const before = JSON.stringify(this.detail);
    await this.loadDetail();
    if (JSON.stringify(this.detail) === before) return;
    if (!model.shouldPoll(this.detail && this.detail.listing, this.detail && this.detail.job)) {
      await this.refresh();              // it ended: the list of runs changed too
      return;
    }
    this.render();
  }

  /** A node of this package began or ended: what is shown may be of before.
   *  Asked again once, unless the panel is asking already or nobody looks. */
  async notice() {
    if (!this.root || this.busy || this.view !== "runs") return;
    if (this.detail && model.shouldPoll(this.detail.listing, this.detail.job)) return;
    const seen = () => JSON.stringify([this.runs, this.detail]);
    const before = seen();
    const { ok, answer } = await ask(`${model.API}/runs`);
    if (!ok || this.busy) return;
    this.runs = answer;
    await this.loadDetail();
    if (seen() !== before) this.render();
  }

  form(request) {
    if (!this.forms.has(request.request_id)) {
      this.forms.set(request.request_id, { comment: "", reviewed: new Set(), keepPairs: false });
    }
    return this.forms.get(request.request_id);
  }

  async decide(request, decision) {
    const form = this.form(request);
    const filled = { reviewer: this.reviewer, comment: form.comment,
                     reviewed: [...form.reviewed], keepPairs: form.keepPairs };
    const lacking = model.formProblem(request, decision, filled);
    if (lacking) {
      this.messages.set(request.request_id, { kind: "error", lines: [this.t(lacking)] });
      this.render();
      return;
    }
    this.busy = true;
    this.messages.set(request.request_id, { kind: "note", lines: [this.t("request.sending")] });
    this.render();
    const { ok, answer } = await ask(`${model.API}/decision`, model.decisionBody(
      this.chosen.root, this.chosen.run, request, decision, filled, this.chosen.kind));
    if (ok && answer.status === "recorded") {
      this.forms.delete(request.request_id);
      this.messages.set(request.request_id, { kind: "ok", lines: [
        this.t("request.recorded", { decision: this.t(`decision.${answer.decision}`) }),
        this.t("request.written_to", { path: answer.written_to }),
        (answer.kept_pairs || []).length
          ? this.t("request.pairs_kept", { count: answer.kept_pairs.length }) : null] });
    } else {
      const problem = model.problemOf(this.texts, answer);
      this.messages.set(request.request_id, { kind: "error", lines: [
        problem.message,
        problem.detail ? `${this.t("error.detail")}: ${problem.detail}` : null] });
    }
    await this.refresh();
  }

  async resume() {
    this.busy = true;
    this.resumeMessage = null;
    this.render();
    const { ok, answer } = await ask(`${model.API}/resume`,
      { root: this.chosen.root, run: this.chosen.run });
    if (ok) {
      this.resumeMessage = { kind: "ok", lines: [this.t("resume.started")] };
    } else {
      const problem = model.problemOf(this.texts, answer);
      this.resumeMessage = { kind: "error", lines: [
        problem.message,
        problem.detail ? `${this.t("error.detail")}: ${problem.detail}` : null] };
    }
    await this.loadDetail();
    this.busy = false;
    this.render();
  }

  /** Ask the run to stop before its next stage. Nothing is ended here: the
   *  pipeline's own run reads the request and ends itself. */
  async stop() {
    if (!this.reviewer.trim()) {
      this.stopMessage = { kind: "error", lines: [this.t("form.reviewer_needed")] };
      this.render();
      return;
    }
    this.busy = true;
    this.stopMessage = null;
    this.render();
    const { ok, answer } = await ask(`${model.API}/stop`,
      model.stopBody(this.chosen.root, this.chosen.run, this.reviewer));
    if (ok) {
      this.stopMessage = { kind: "ok", lines: [this.t(
        answer.status === "already_requested" ? "stop.already_requested" : "stop.requested")] };
    } else {
      const problem = model.problemOf(this.texts, answer);
      this.stopMessage = { kind: "error", lines: [
        problem.message,
        problem.detail ? `${this.t("error.detail")}: ${problem.detail}` : null] };
    }
    await this.loadDetail();
    this.busy = false;
    this.render();
  }

  // --- drawing --------------------------------------------------------------------------

  render() {
    if (!this.root) return;
    const scroll = this.root.firstChild ? this.root.firstChild.scrollTop : 0;
    const panel = h("div", { class: "mcr" }, this.header(),
      this.view === "settings" ? this.settingsView() : [this.runList(), this.runDetail()]);
    this.root.replaceChildren(panel);
    panel.scrollTop = scroll;
  }

  badge(state) {
    return h("span", { class: `mcr-badge mcr-s-${state || "unknown"}` },
      model.stateLabel(this.texts, state));
  }

  message(found) {
    if (!found) return null;
    return h("div", { class: `mcr-${found.kind}` },
      found.lines.filter(Boolean).map((line) => h("div", {}, line)));
  }

  problem(found) {
    if (!found) return null;
    return h("div", { class: "mcr-error" }, h("div", {}, found.message),
      found.detail ? h("div", { class: "mcr-hint" },
        `${this.t("error.detail")}: ${found.detail}`) : null);
  }

  header() {
    return h("div", {},
      h("div", { class: "mcr-row" },
        h("h2", { style: "flex: 1" }, this.t("panel.title")),
        this.view === "settings"
          ? h("button", { onclick: () => this.showRuns() }, this.t("panel.open_runs"))
          : h("button", { onclick: () => this.showSettings() }, this.t("panel.open_settings")),
        this.view === "settings" ? null
          : h("button", { disabled: this.busy, onclick: () => this.refresh() },
            this.busy ? this.t("panel.loading") : this.t("panel.refresh"))),
      h("label", {}, this.t("panel.reviewer"),
        h("input", { type: "text", value: this.reviewer, maxLength: 200,
                     oninput: (event) => { this.reviewer = event.target.value; } })),
      h("div", { class: "mcr-hint" }, this.t("panel.reviewer_hint")));
  }

  runList() {
    if (this.runsProblem) return this.problem(this.runsProblem);
    if (!this.runs) return h("div", { class: "mcr-hint" }, this.t("panel.loading"));
    const parts = [];
    if (!this.runs.configured) {
      parts.push(h("div", { class: "mcr-note" }, this.t("panel.not_configured")));
    }
    if (this.runs.allow_remote) {
      parts.push(h("div", { class: "mcr-error" }, this.t("panel.allow_remote_on")));
    }
    if ((this.runs.problems || []).length) {
      parts.push(h("div", { class: "mcr-note" }, this.t("panel.settings_problems"),
        h("ul", {}, this.runs.problems.map((line) => h("li", {}, line)))));
    }
    // Runs that cannot be read because of the setup: said once, with what to do.
    for (const reason of model.setupReasons(this.runs)) {
      parts.push(h("div", { class: "mcr-error" },
        model.problemOf(this.texts, { reason }).message));
    }
    for (const root of this.runs.roots || []) {
      parts.push(h("h3", {}, this.t("panel.output_root")),
        h("div", { class: "mcr-path" }, root.path));
      if (root.problem) parts.push(h("div", { class: "mcr-error" }, root.problem));
      if (!root.runs.length) {
        parts.push(h("div", { class: "mcr-hint" }, this.t("panel.no_runs")));
      }
      for (const run of root.runs) {
        const chosen = this.chosen && this.chosen.root === root.index
          && this.chosen.kind === "run" && this.chosen.run === run.run_id;
        parts.push(h("button", {
          class: `mcr-run${chosen ? " mcr-chosen" : ""}`,
          title: run.problem || run.modified || "",
          onclick: () => this.choose(root.index, run.run_id) },
          h("span", { class: "mcr-path" }, run.run_id),
          h("span", { class: "mcr-row" },
            run.waiting ? h("span", {}, this.t("panel.waiting", { count: run.waiting })) : null,
            run.stage ? h("span", {}, this.t("panel.list_stage", { stage: run.stage })) : null,
            run.stop_asked ? h("span", {}, this.t("panel.list_stop_asked")) : null,
            this.badge(run.state))));
      }
      if (root.more) {
        parts.push(h("div", { class: "mcr-hint" },
          this.t("panel.more_runs", { count: root.more })));
      }
      parts.push(this.stepList(root));
    }
    return h("div", {}, parts);
  }

  /** What was made a step at a time under one output root: its asset
   *  workspaces and its plans, each chosen and decided as a run is. */
  stepList(root) {
    const steps = root.steps || { items: [] };
    const rows = model.stepRows(this.texts, root);
    const parts = [h("h4", {}, this.t("panel.steps")),
      h("div", { class: "mcr-hint" }, this.t("panel.steps_hint"))];
    if (steps.problem) {
      parts.push(h("div", { class: "mcr-error" }, this.t("panel.steps_problem"),
        h("div", { class: "mcr-hint" }, steps.problem)));
    } else if (!rows.length) {
      parts.push(h("div", { class: "mcr-hint" }, this.t("panel.no_steps")));
    }
    for (const row of rows) {
      const chosen = this.chosen && this.chosen.root === root.index
        && this.chosen.kind === row.kind && this.chosen.run === row.id;
      parts.push(h("button", {
        class: `mcr-run${chosen ? " mcr-chosen" : ""}`,
        title: row.problem || row.modified || "",
        onclick: () => this.choose(root.index, row.id, row.kind) },
        h("span", {}, `${row.label} `, h("span", { class: "mcr-path" }, row.id)),
        h("span", { class: "mcr-row" },
          row.status ? h("span", {}, row.status) : null,
          row.waiting ? h("span", {}, this.t("panel.waiting", { count: row.waiting })) : null,
          this.badge(row.state))));
    }
    if (steps.more) {
      parts.push(h("div", { class: "mcr-hint" },
        this.t("panel.more_steps", { count: steps.more })));
    }
    return h("div", {}, parts);
  }

  /** The settings view: the setup check, the settings in effect, the versions.
   *  Nothing is changed from here: the person edits the settings file. */
  settingsView() {
    const parts = [
      h("h3", {}, this.t("settings_view.title")),
      h("div", { class: "mcr-hint" }, this.t("settings_view.intro")),
      h("div", { class: "mcr-row" },
        h("button", { disabled: this.checking, onclick: () => this.loadCheck() },
          this.t("settings_view.again"))),
      h("div", { class: "mcr-hint" }, this.t("settings_view.reread")),
    ];
    if (this.checking) {
      parts.push(h("div", { class: "mcr-note" }, this.t("settings_view.checking")));
    }
    if (this.checkProblem) {
      parts.push(h("div", { class: "mcr-error" }, this.t("settings_view.cannot")),
        this.problem(this.checkProblem));
    }
    const result = this.check;
    if (!result) return h("div", {}, parts);
    if (!result.configured) {
      parts.push(h("div", { class: "mcr-card" },
        h("h4", {}, this.t("settings_view.first_title")),
        h("ol", {}, model.firstSteps(this.texts, result).map((step) => h("li", {}, step)))));
    }
    parts.push(h("h4", {}, this.t("settings_view.checks")),
      h("div", { class: "mcr-hint" },
        `${model.checkSummary(this.texts, result)} · `,
        this.t("settings_view.checked_at", { at: result.checked_at })));
    for (const row of model.checkRows(this.texts, result)) {
      parts.push(h("div", { class: `mcr-check mcr-c-${row.status}` },
        h("div", {},
          h("span", { class: `mcr-badge mcr-s-${row.status}` }, row.label), " ", row.message),
        row.action ? h("div", { class: "mcr-hint" },
          `${this.t("settings_view.action")}: ${row.action}`) : null,
        row.detail.length ? h("div", { class: "mcr-path" },
          `${this.t("settings_view.detail")}: `,
          row.detail.map((line) => h("div", {}, line))) : null));
    }
    const table = (rows) => h("div", { class: "mcr-table" }, rows.map(([name, lines]) => [
      h("div", { class: "mcr-name" }, name),
      h("div", { class: "mcr-path" },
        [].concat(lines).map((line) => h("div", {}, line)))]));
    parts.push(h("h4", {}, this.t("settings_view.settings")),
      table(model.settingsRows(this.texts, result)),
      h("h4", {}, this.t("settings_view.versions")),
      table(model.versionRows(this.texts, result)),
      h("div", { class: "mcr-hint" }, this.t("settings_view.v_frontend")));
    return h("div", {}, parts);
  }

  runDetail() {
    if (!this.chosen) return h("div", { class: "mcr-hint" }, this.t("panel.choose_run"));
    if (this.detailProblem) return this.problem(this.detailProblem);
    if (!this.detail) return h("div", { class: "mcr-hint" }, this.t("panel.loading"));
    const { listing, job, node } = this.detail;
    if (model.isStep(listing)) return this.stepDetail(listing);
    const help = model.stateHelp(this.texts, listing.state);
    const parts = [
      h("h3", {}, `${this.t("panel.run")} `, h("span", { class: "mcr-path" }, listing.run_id),
        " ", this.badge(listing.state)),
      help ? h("div", { class: "mcr-hint" }, help) : null,
      listing.stopped_at
        ? h("div", {}, `${this.t("panel.stopped_at")}: ${listing.stopped_at}`) : null,
      listing.report ? h("div", { class: "mcr-hint" }, `${this.t("panel.report")}: `,
        h("span", { class: "mcr-path" }, listing.report)) : null,
      listing.stale ? h("div", { class: "mcr-error" }, this.t("panel.stale"),
        h("div", { class: "mcr-hint" }, listing.stale)) : null,
      listing.running && listing.state !== "running" ? h("div", { class: "mcr-note" },
        this.t("panel.running_info", listing.running),
        listing.running.problem
          ? h("div", { class: "mcr-hint" }, listing.running.problem) : null) : null,
      this.monitorArea(listing, job, node),
    ];
    if ((listing.next_steps || []).length) {
      parts.push(h("h4", {}, this.t("panel.next_steps")),
        h("ul", {}, listing.next_steps.map((step) => h("li", {}, step))));
    }
    parts.push(this.resumeArea(listing, job));
    if (listing.state !== "running") parts.push(this.requestList(listing, "panel.no_requests"));
    return h("div", {}, parts);
  }

  /** The requests of a listing, each with its form. */
  requestList(listing, noneKey) {
    const parts = [h("h4", {}, this.t("panel.requests", { count: listing.requests.length }))];
    if (!listing.requests.length) {
      parts.push(h("div", { class: "mcr-hint" }, this.t(noneKey)));
    }
    // An answer about a request that is no longer listed (its files changed)
    // has no card to stand in; it is shown here.
    const listed = new Set(listing.requests.map((request) => request.request_id));
    for (const [identity, found] of this.messages) {
      if (!listed.has(identity)) parts.push(this.message(found));
    }
    for (const request of listing.requests) parts.push(this.requestCard(listing, request));
    return parts;
  }

  /** A plan or an asset workspace by itself: where it stands, how far it is,
   *  and its requests. There is no run to continue or to stop: after a
   *  decision the workflow is queued again. */
  stepDetail(listing) {
    const help = model.stateHelp(this.texts, listing.state, listing);
    const parts = [
      h("h3", {}, `${this.t(`panel.kind_${listing.scope}`)} `,
        h("span", { class: "mcr-path" }, listing.scope_id), " ", this.badge(listing.state)),
      help ? h("div", { class: "mcr-hint" }, help) : null,
      h("h4", {}, this.t("panel.step_status")),
      model.stepSummary(this.texts, listing).map((line) => h("div", {}, line)),
      h("div", { class: "mcr-hint" }, this.t("panel.step_no_resume")),
    ];
    if ((listing.next_steps || []).length) {
      parts.push(h("h4", {}, this.t("panel.next_steps")),
        h("ul", {}, listing.next_steps.map((step) => h("li", {}, step))));
    }
    parts.push(this.requestList(listing, "panel.no_requests_step"));
    return h("div", {}, parts);
  }

  /** The processing monitor: where the run stands, stage by stage, from what
   *  the pipeline recorded; the stop button while it goes; the last output of
   *  a process a node started. */
  monitorArea(listing, job, node) {
    const found = model.monitor(listing);
    const parts = [h("h4", {}, this.t("monitor.title"))];
    if (found.now) {
      parts.push(h("div", { class: "mcr-note" },
        this.t("monitor.now", found.now),
        found.now.alive === true ? null
          : h("div", { class: "mcr-hint" }, found.now.problem || this.t("monitor.now_unknown"))));
    }
    if (found.stop) {
      parts.push(h("div", { class: "mcr-note" }, this.t(`monitor.stop_${found.stop.kind}`,
        found.stop)));
    }
    if (listing.state === "running") {
      const offered = model.canStop(listing);
      parts.push(
        h("div", { class: "mcr-row" },
          h("button", { disabled: !offered || this.busy, onclick: () => this.stop() },
            this.t("stop.button"))),
        h("div", { class: "mcr-hint" },
          offered || found.stop ? this.t("stop.help") : this.t("stop.not_offered")));
    }
    parts.push(this.message(this.stopMessage));
    parts.push(h("div", { class: "mcr-hint" },
      found.source === null ? this.t("monitor.no_stages")
        : this.t(`monitor.from_${found.source}`, { finished_at: listing.finished_at })));
    for (const row of found.rows) {
      parts.push(h("div", { class: `mcr-stage${row.current ? " mcr-current" : ""}` },
        h("span", { style: "flex: 1" }, model.stageLabel(this.texts, row.stage)),
        row.seconds === null ? null
          : h("span", { class: "mcr-hint" }, this.t("monitor.seconds", row)),
        h("span", { class: `mcr-badge mcr-s-${row.status}` },
          model.stageStatusLabel(this.texts, row.status))));
      if (row.findings.length) {
        parts.push(h("details", {},
          h("summary", {}, this.t("request.findings")),
          h("ul", {}, row.findings.map((finding) => h("li", {}, finding)))));
      }
    }
    // The panel's own "continue" shows its output below; a node's is shown here.
    const output = model.outputOf(null, node);
    if (output) {
      parts.push(h("details", { open: output.running },
        h("summary", {}, this.t("monitor.output_node", output)),
        h("pre", {}, output.lines.join("\n"))));
    } else if (listing.state === "running" && !model.startedHere(job, node)) {
      parts.push(h("div", { class: "mcr-hint" }, this.t("monitor.output_none")));
    }
    return h("div", { class: "mcr-card" }, parts);
  }

  resumeArea(listing, job) {
    const offered = model.canResume(listing, job);
    const wanted = model.RESUMABLE.includes(listing.state);
    const outcome = model.resumeOutcome(this.texts, job);
    if (!wanted && !outcome && !this.resumeMessage) return null;
    return h("div", { class: "mcr-card" },
      wanted ? h("div", { class: "mcr-row" },
        h("button", { disabled: !offered || this.busy, onclick: () => this.resume() },
          this.t("resume.button"))) : null,
      wanted ? h("div", { class: "mcr-hint" },
        listing.resume_command ? this.t("resume.help") : this.t("resume.no_command")) : null,
      this.message(this.resumeMessage),
      outcome ? h("div", {
        class: job.state === "running" ? "mcr-note"
          : job.exit_code === 0 ? "mcr-ok" : "mcr-error" }, outcome) : null,
      job && job.output && job.output.length
        ? h("details", { open: job.state === "running" || job.exit_code !== 0 },
          h("summary", {}, this.t("resume.output")),
          h("pre", {}, job.output.join("\n"))) : null);
  }

  requestCard(listing, request) {
    const form = this.form(request);
    const open = model.canDecide(listing, request);
    const held = model.heldBack(request);
    const parts = [
      h("div", { class: "mcr-row" },
        h("strong", { style: "flex: 1" }, model.requestTitle(this.texts, request)),
        this.badge(request.state)),
      // A "no" comes first: who said it, their comment, and what can be done.
      held ? h("div", {
        class: `mcr-held${held.decision === "changes_requested" ? " mcr-changes" : ""}` },
        h("div", {}, this.t(`held.${held.decision}`, held)),
        h("div", { class: "mcr-held-comment" }, held.comment || this.t("held.no_comment")),
        h("div", { class: "mcr-hint" }, this.t("held.what_now")),
        h("ul", {}, ["held.step_record", "held.step_change", "held.step_approve"]
          .map((key) => h("li", {}, this.t(key))))) : null,
      h("div", { class: "mcr-hint" },
        `${request.scope_id}${request.region_id ? ` · ${this.t("request.region")}: ${request.region_id}` : ""} · ${this.t("request.result")}: ${request.result} · `,
        h("span", { class: "mcr-path" }, request.request_id)),
      request.approvable ? null : h("div", { class: "mcr-error" },
        this.t("request.not_approvable"),
        request.refusal ? h("div", { class: "mcr-hint" }, request.refusal) : null),
      h("h4", {}, this.t("request.findings")),
      request.findings.length
        ? h("ul", {}, request.findings.map((finding) => h("li", {}, finding)))
        : h("div", { class: "mcr-hint" }, this.t("request.no_findings")),
      h("h4", {}, this.t("request.pictures")),
      request.pictures_required
        ? h("div", { class: "mcr-note" }, this.t("request.pictures_required")) : null,
      request.pictures.length
        ? h("div", { class: "mcr-pictures" },
          request.pictures.map((picture) => this.picture(request, picture, form, open)))
        : h("div", { class: "mcr-hint" }, this.t(request.subject === "body_reconstruction" ? "request.no_body_pictures" : "request.no_pictures")),
    ];
    if (request.review_files.length) {
      parts.push(h("h4", {}, this.t("request.review_files")),
        request.review_files.map((path) => h("div", { class: "mcr-path" }, path)));
    }
    parts.push(h("details", {},
      h("summary", {}, this.t("request.files")),
      Object.entries(request.files).map(([name, digest]) =>
        h("div", { class: "mcr-path" }, `${name}  ${digest}`))));
    parts.push(h("h4", {}, this.t("request.history")),
      request.history.length
        ? h("ul", {}, request.history.map((event) => h("li", {},
          `${event.at || ""} · ${event.reviewer || ""} (${event.kind || ""}) · `,
          h("strong", {}, this.t(`decision.${event.decision}`)),
          event.standing === true ? ` · ${this.t("request.standing")}` : null,
          event.standing === false ? ` · ${this.t("request.not_standing")}` : null,
          event.comment ? h("div", {}, event.comment) : null)))
        : h("div", { class: "mcr-hint" }, this.t("request.no_history")));
    if (open) {
      const act = (decision, label) => h("button", {
        disabled: this.busy, onclick: () => this.decide(request, decision) }, this.t(label));
      parts.push(
        h("h4", {}, this.t("request.comment")),
        h("textarea", { value: form.comment, maxLength: 4000,
                        placeholder: this.t("request.comment_hint"),
                        oninput: (event) => { form.comment = event.target.value; } }),
        model.pairsToKeep(request).length ? h("label", { class: "mcr-row" },
          h("input", { type: "checkbox", checked: form.keepPairs,
                       onchange: (event) => { form.keepPairs = event.target.checked; } }),
          h("span", {}, this.t("request.keep_pairs", { pairs: model.pairsToKeep(request)
            .map((pair) => `${pair.a} · ${pair.b}`).join(", ") }))) : null,
        h("div", { class: "mcr-row", style: "margin-top: 6px" },
          act("approve", "request.approve"), act("reject", "request.reject"),
          act("request-changes", "request.request_changes")));
    }
    parts.push(this.message(this.messages.get(request.request_id)));
    return h("div", { class: "mcr-card" }, parts);
  }

  picture(request, picture, form, open) {
    const url = pictureUrl(this.chosen, request.request_id, picture.name);
    return h("div", { class: "mcr-picture" },
      h("img", { src: url, alt: picture.name, loading: "lazy",
                 title: this.t("request.open_picture"),
                 onclick: () => window.open(url, "_blank", "noopener") }),
      h("label", { class: "mcr-row" },
        open ? h("input", {
          type: "checkbox", checked: form.reviewed.has(picture.name),
          onchange: (event) => {
            if (event.target.checked) form.reviewed.add(picture.name);
            else form.reviewed.delete(picture.name);
          } }) : null,
        open ? this.t("request.looked_at") : null,
        h("span", { class: "mcr-path" }, picture.name)));
  }
}

/** Follow ComfyUI's execution messages, for this package's nodes only: a run
 *  that a node starts again does not stay on the page as it was before. */
function followNodes(panel) {
  let ours = false;
  const later = () => setTimeout(() => panel.notice(), NOTICE_MS);
  api.addEventListener("executing", (event) => {
    const node = event.detail === null || event.detail === undefined ? null
      : app.graph && app.graph.getNodeById(event.detail);
    if (!node || !String(node.type).startsWith(NODE_PREFIX)) return;
    ours = true;
    later();
  });
  for (const name of ["execution_success", "execution_error", "execution_interrupted"]) {
    api.addEventListener(name, () => {
      if (!ours) return;
      ours = false;
      panel.notice();
    });
  }
}

app.registerExtension({
  name: "modularcharacter.review",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (!String(nodeData.name).startsWith(NODE_PREFIX)) return;
    const before = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (output, ...rest) {
      if (before) before.call(this, output, ...rest);
      showSaid(this, output);
    };
  },
  async setup() {
    const texts = await loadTexts();
    const panel = new ReviewPanel(texts);
    followNodes(panel);
    app.extensionManager.registerSidebarTab({
      id: "modularcharacter-review",
      icon: "pi pi-check-square",
      title: model.text(texts, "panel.title"),
      tooltip: model.text(texts, "panel.tooltip"),
      type: "custom",
      render: (element) => panel.mount(element),
    });
  },
});
