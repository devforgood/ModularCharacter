"""The ComfyUI review extension, without ComfyUI.

Everything here runs the extension's own Python against run folders built by
hand, with stand-ins for what a server would give it (a request, a route table,
aiohttp's `web`). Nothing in this file starts or talks to a ComfyUI, loads the
panel in a browser, or runs Blender: what it shows is that the adapter, the
route functions and the gate node do what they say, not that ComfyUI accepts
them. docs/COMFYUI_EXTENSION.md lists what a person still has to try.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_review_requests import ASSEMBLY, ASSET, gate_run, validation_run
from test_body_review_run_integration import make_run as make_body_review_run
from test_running import gone_pid, left_marker

from modularcharacter.cli import main

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "integrations" / "comfyui" / "modularcharacter_review"
sys.path.insert(0, str(PACKAGE.parent))

import modularcharacter_review as extension  # noqa: E402
from modularcharacter_review import nodes, pipeline, routes, service, texts  # noqa: E402
from modularcharacter_review.routes import Call, ReviewRoutes  # noqa: E402
from modularcharacter_review.settings import Settings, load  # noqa: E402

HOST = "127.0.0.1:8188"
IN_PROCESS = threading.Lock()


def in_process(arguments, settings) -> tuple[int, str, str]:
    """Core's commands in this process: what the command would print, without
    the cost of starting a Python for every call of every test."""
    out, err = io.StringIO(), io.StringIO()
    # The list of runs asks from several threads, and standard output is one.
    with IN_PROCESS, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(arguments))
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 2
    return code, out.getvalue(), err.getvalue()


def by_check(listing: dict) -> dict:
    return {request["check"]: request for request in listing["requests"]}


def settings_of(root: Path, **changes) -> Settings:
    return Settings(**{"output_roots": (root,), "python": sys.executable,
                       "pythonpath": str(REPO / "src"), **changes})


def routes_of(root: Path, runner=in_process, jobs=None, **changes) -> ReviewRoutes:
    settings = settings_of(root, **changes)
    return ReviewRoutes(lambda: settings, runner, jobs or service.ResumeJobs(),
                        service.Pictures(), service.Tails())


def call(query: dict | None = None, body: dict | None = None, *, peer: str = "127.0.0.1",
         content_type: str | None = None, text: str | None = None, **headers) -> Call:
    """A request as the panel sends it from the same computer."""
    posted = body is not None or text is not None
    sent = {"host": HOST, routes.HEADER: "1", **{
        name.replace("_", "-"): value for name, value in headers.items()}}
    return Call(method="POST" if posted else "GET", peer=peer,
                headers={name: value for name, value in sent.items() if value is not None},
                query={name: str(value) for name, value in (query or {}).items()},
                content_type=content_type or ("application/json" if posted else ""),
                text=text if text is not None else json.dumps(body) if posted else None)


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path.resolve()


def records(root: Path) -> list[str]:
    """Every record of a decision under an output root."""
    return sorted(str(path.relative_to(root)) for name in (
        "approvals.json", "validation-approvals.json", "review-decisions.json",
        "body-region-approvals.json", "body-region-decisions.json")
        for path in root.rglob(name))


# --- the package ---------------------------------------------------------------------------

def test_the_package_imports_without_comfyui_and_adds_no_route() -> None:
    assert "server" not in sys.modules and "aiohttp" not in sys.modules
    assert extension.ROUTES_ADDED == []
    assert extension.NODE_CLASS_MAPPINGS[
        "ModularCharacterReviewGate"] is nodes.ModularCharacterReviewGate
    assert set(extension.NODE_DISPLAY_NAME_MAPPINGS) == set(extension.NODE_CLASS_MAPPINGS)
    assert set(extension.__all__) == {"NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS",
                                      "WEB_DIRECTORY"}
    web = PACKAGE / extension.WEB_DIRECTORY
    assert {path.name for path in web.iterdir()} == {
        "review_panel.js", "review_model.js", "texts.ko.json"}


def test_core_and_the_extension_do_not_import_each_other() -> None:
    imports = re.compile(r"^\s*(?:from|import)\s+([\w.]+)", re.MULTILINE)
    for path in PACKAGE.glob("*.py"):
        found = set(imports.findall(path.read_text(encoding="utf-8")))
        assert not any(name.split(".")[0] == "modularcharacter" for name in found), path
        if path.name != "__init__.py":
            assert not {"server", "aiohttp", "folder_paths", "comfy"} & {
                name.split(".")[0] for name in found}, path
    for path in (REPO / "src").rglob("*.py"):
        assert "modularcharacter_review" not in path.read_text(encoding="utf-8"), path


def test_every_sentence_the_code_names_is_in_the_texts_file() -> None:
    found = texts.texts()
    literal = re.compile(r"""(?:this\.t|model\.text\(texts,|text\(texts,|text)\(?\s*["']"""
                         r"""((?:panel|state_help|request|decision|form|resume|error|node|monitor|stop|held"""
                         r"""|settings_view|check_status)"""
                         r"""\.\w+)["']""")
    named = set()
    for name in ("review_panel.js", "review_model.js"):
        named |= set(literal.findall((PACKAGE / "web" / name).read_text(encoding="utf-8")))
    named |= {f"node.{key}" for key in re.findall(
        r'text\("node", "(\w+)"', (PACKAGE / "nodes.py").read_text(encoding="utf-8"))}
    assert len(named) > 50
    missing = sorted(key for key in named
                     if not isinstance(found.get(key.split(".")[0], {}).get(key.split(".")[1]),
                                       str))
    assert missing == []
    # Every state and refusal Core can give has words.
    # and every state says what it means and what the person can do.
    for state in ("completed", "failed", "review_required", "approved", "rejected",
                  "changes_requested", "running", "interrupted", "stale", "cancelled"):
        assert state in found["state"] and len(found["state_help"][state]) > 20, state
    assert "queued" not in found["state"]            # nothing could make it true
    assert len(set(found["state"].values())) == len(found["state"])     # no two alike
    for reason in ("stale_request", "conflict", "not_approvable", "running", "bad_input",
                   "forbidden", "not_found", "not_configured", "core_unavailable",
                   "not_running", "interrupted", "cannot_check", "core_outdated",
                   "forbidden_comfyui", "routes_missing", "server_error", "network"):
        assert reason in found["error"]
    # Every rule that can refuse a request has a sentence that says what to change.
    for rule in routes.RULES:
        assert len(found["error"][f"forbidden_{rule}"]) > 40, rule
    assert len({found["error"][f"forbidden_{rule}"] for rule in routes.RULES}) == len(
        routes.RULES)
    for step in range(1, 6):
        assert f"first_{step}" in found["settings_view"]
    # The stages and their statuses, as Core and its marker name them.
    from modularcharacter import run_cli
    assert set(found["stage"]) == set(run_cli.STAGES)
    for status in ("passed", "needs_review", "failed", "not_run", "skipped", "running",
                   "pending"):
        assert status in found["stage_status"]
    for kind in ("asked", "honoured", "late"):
        assert f"stop_{kind}" in found["monitor"]
    for source in ("marker", "report", "previous_report"):
        assert f"from_{source}" in found["monitor"]
    for key in ("rejected", "changes_requested", "step_record", "step_change", "step_approve"):
        assert key in found["held"]
    assert texts.text("node", "no_such_key") == "node.no_such_key"


# --- settings ------------------------------------------------------------------------------

def test_settings_come_from_a_file_and_the_environment_and_open_nothing_by_default(
    tmp_path: Path,
) -> None:
    nothing = load({"MODULARCHARACTER_REVIEW_SETTINGS": str(tmp_path / "none.json")})
    assert nothing.output_roots == () and nothing.python is None
    assert nothing.allow_remote is False and nothing.problems == ()

    out = tmp_path / "out"
    out.mkdir()
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "output_roots": [str(out), str(out), "relative/out", str(tmp_path / "missing")],
        "python": "C:/venv/python.exe", "blender": 7, "allow_remote": "yes"}),
        encoding="utf-8")
    environ = {"MODULARCHARACTER_REVIEW_SETTINGS": str(path)}
    found = load(environ)
    assert found.output_roots == (out.resolve(),) and found.python == "C:/venv/python.exe"
    assert found.blender is None and found.source == str(path)
    assert found.allow_remote is False          # only `true` opens it
    assert len(found.problems) == 4

    other = tmp_path / "other"
    other.mkdir()
    found = load({**environ, "MODULARCHARACTER_REVIEW_OUTPUT_ROOTS":
                  os.pathsep.join([str(other), str(out)]),
                  "MODULARCHARACTER_REVIEW_PYTHON": "python-of-env",
                  "MODULARCHARACTER_REVIEW_ALLOW_REMOTE": "1"})
    assert found.output_roots == (other.resolve(), out.resolve())
    assert found.python == "python-of-env" and found.allow_remote is True
    assert load({**environ, "MODULARCHARACTER_REVIEW_ALLOW_REMOTE": "0"}).allow_remote is False

    path.write_text("{ not json", encoding="utf-8")
    broken = load(environ)
    assert broken.output_roots == () and broken.allow_remote is False
    assert "cannot be read" in broken.problems[0]


def test_the_example_settings_are_what_load_reads() -> None:
    example = json.loads((PACKAGE / "settings.example.json").read_text(encoding="utf-8"))
    assert set(example) == {"output_roots", "input_roots", "python", "pythonpath", "blender",
                            "cwd", "run_timeout_seconds", "allow_remote"}
    assert example["allow_remote"] is False


# --- the adapter ---------------------------------------------------------------------------

def test_runs_are_listed_with_the_state_core_gives_them(root: Path, tmp_path_factory) -> None:
    second = tmp_path_factory.mktemp("second").resolve()
    gate, validation = gate_run(root), validation_run(second)
    (root / "runs" / "not-a-run").mkdir()
    (root / "runs" / "notes.txt").write_text("x", encoding="utf-8")
    settings = settings_of(root, output_roots=(root, second))
    listed = service.list_runs(settings, in_process, service.Pictures())
    assert listed["configured"] is True and listed["allow_remote"] is False
    first, other = listed["roots"]
    assert first["index"] == 0 and first["path"] == str(root) and first["more"] == 0
    assert other["index"] == 1 and other["path"] == str(second)
    [waiting] = first["runs"]
    assert waiting["run_id"] == gate.name and waiting["state"] == "review_required"
    assert waiting["stopped_at"] == "plan" and waiting["run_status"] == "needs_review"
    assert waiting["requests"] == 1 and waiting["waiting"] == 1
    [checks] = other["runs"]
    assert checks["run_id"] == validation.name and checks["requests"] == 2
    assert checks["waiting"] == 2 and checks["stopped_at"] == "validate"

    # The newest first, a first run that has not ended among them, and no more
    # asked about than the limit.
    os.utime(gate / "run-report.json", (1_000_000_000, 1_000_000_000))
    going = root / "runs" / "run-aaaaaaaaaaaaaaaa"
    left_marker(going, os.getpid(), run_id=going.name, stage="extract")
    [first] = service.list_runs(settings_of(root), in_process, service.Pictures())["roots"]
    assert [(run["run_id"], run["state"]) for run in first["runs"]] == [
        (going.name, "running"), (gate.name, "review_required")]
    # For the list: the stage a going run is at, and nothing of the kind for the others.
    assert [(run["stage"], run["stop_asked"]) for run in first["runs"]] == [
        ("extract", False), (None, False)]
    assert first["runs"][0]["stage_since"] and first["runs"][1]["stage_since"] is None
    [first] = service.list_runs(settings_of(root), in_process, service.Pictures(),
                                limit=1)["roots"]
    assert first["more"] == 1 and [run["run_id"] for run in first["runs"]] == [going.name]

    assert service.list_runs(Settings(), in_process)["configured"] is False
    assert service.list_runs(settings_of(root, python=None), in_process)["configured"] is False


def test_a_run_is_named_by_root_and_id_and_nothing_else_is_reached(
    root: Path, tmp_path_factory
) -> None:
    run = gate_run(root)
    settings = settings_of(root)
    assert service.locate(settings, 0, run.name) == run
    assert service.locate(settings, "0", run.name) == run
    outside = tmp_path_factory.mktemp("outside").resolve()
    other = gate_run(outside)
    for index, identity, reason in [
        (0, "..", "bad_input"), (0, "../runs/" + run.name, "bad_input"),
        (0, f"..\\runs\\{run.name}", "bad_input"), (0, str(other), "bad_input"),
        (0, run.name + "/review", "bad_input"), (0, "", "bad_input"), (0, None, "bad_input"),
        (0, "a..b", "bad_input"), (0, "run-0000000000000000", "not_found"),
        (1, run.name, "not_found"), (-1, run.name, "not_found"),
        ("x", run.name, "bad_input"), (None, run.name, "bad_input"),
        (True, run.name, "bad_input"), (0.5, run.name, "bad_input"),
    ]:
        with pytest.raises(service.Problem) as refused:
            service.locate(settings, index, identity)
        assert refused.value.reason == reason, (index, identity)
    (root / "runs" / "empty").mkdir()
    with pytest.raises(service.Problem) as refused:
        service.locate(settings, 0, "empty")
    assert refused.value.reason == "not_found"

    # A link under `runs` that leads elsewhere is not followed.
    link = root / "runs" / "run-linked"
    try:
        link.symlink_to(other, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(other)],
                              capture_output=True, check=False)
        if made.returncode != 0:
            pytest.skip("neither a symbolic link nor a junction can be made here")
    assert (link / "run-report.json").is_file()
    with pytest.raises(service.Problem) as refused:
        service.locate(settings, 0, link.name)
    assert refused.value.reason == "not_found"
    listed = service.list_runs(settings, in_process, service.Pictures())
    assert [entry["run_id"] for entry in listed["roots"][0]["runs"]] == [run.name]

    # The gate node is given a path: only a run under an output root is taken.
    assert service.locate_folder(settings, str(run)) == run
    assert service.locate_folder(settings, str(run / "run-report.json")) == run
    for folder, reason in [(str(other), "forbidden"), (str(root), "forbidden"),
                           (str(run / "review"), "forbidden"), ("", "bad_input"),
                           (None, "bad_input"), (str(run / ".." / ".." / ".."), "forbidden"),
                           (str(root / "runs" / "empty"), "not_found")]:
        with pytest.raises(service.Problem) as refused:
            service.locate_folder(settings, folder)
        assert refused.value.reason == reason, folder


def test_core_is_called_as_a_command_of_the_python_in_the_settings(root: Path) -> None:
    """The one test of the real way: a process of its own, as in ComfyUI."""
    run = gate_run(root)
    settings = settings_of(root)
    assert service.core_command(settings, ["reviews", str(run)]) == [
        sys.executable, "-m", "modularcharacter", "reviews", str(run)]
    environment = service.core_environment(settings_of(root, blender="C:/b/blender.exe"))
    assert environment["PYTHONPATH"].split(os.pathsep)[0] == str(REPO / "src")
    assert environment["BLENDER_BIN"] == "C:/b/blender.exe"
    assert environment["PYTHONIOENCODING"] == "utf-8"

    listing = service.reviews(settings, run, pictures=service.Pictures())
    assert listing == service.reviews(settings, run, in_process, service.Pictures())
    [request] = listing["requests"]
    status, answer = service.decide(
        settings, run, request["request_id"], "request-changes", "김검토",
        "왼쪽 소매가 찢어졌습니다 — \"다시\"", pictures=service.Pictures())
    assert status == 200 and answer["decision"] == "changes_requested"
    assert answer["record"]["reviewer"] == "김검토"
    assert answer["record"]["comment"] == "왼쪽 소매가 찢어졌습니다 — \"다시\""
    assert answer["record"]["kind"] == "human"


def test_a_core_that_cannot_be_called_or_read_is_said_so(root: Path) -> None:
    run = gate_run(root)
    with pytest.raises(service.Problem) as refused:
        service.reviews(settings_of(root, python=None), run)
    assert refused.value.reason == "not_configured" and refused.value.status == 503
    with pytest.raises(service.Problem) as refused:
        service.reviews(settings_of(root, python=str(root / "no-python.exe")), run)
    assert refused.value.reason == "core_unavailable" and refused.value.status == 502

    def without_package(arguments, settings):
        return 1, "", "Traceback\nModuleNotFoundError: No module named modularcharacter\n"
    with pytest.raises(service.Problem) as refused:
        service.reviews(settings_of(root), run, without_package)
    assert refused.value.reason == "core_unavailable"
    assert "No module named modularcharacter" in str(refused.value)
    listed = service.list_runs(settings_of(root), without_package, service.Pictures())
    [entry] = listed["roots"][0]["runs"]
    assert entry["state"] == "unreadable" and entry["reason"] == "core_unavailable"

    (run / "run-report.json").write_text("{}", encoding="utf-8")
    with pytest.raises(service.Problem) as refused:
        service.reviews(settings_of(root), run, in_process)
    assert refused.value.reason == "bad_input" and refused.value.status == 400


# --- the routes ----------------------------------------------------------------------------

def test_the_routes_list_runs_and_the_requests_of_one(root: Path) -> None:
    run = validation_run(root)
    served = routes_of(root)
    assert [(method, path) for method, path, _ in served.table()] == [
        ("get", "/modularcharacter/review/runs"), ("get", "/modularcharacter/review/reviews"),
        ("get", "/modularcharacter/review/picture"),
        ("post", "/modularcharacter/review/decision"),
        ("post", "/modularcharacter/review/resume"),
        ("get", "/modularcharacter/review/resume"),
        ("post", "/modularcharacter/review/stop"), ("get", "/modularcharacter/review/check")]
    reply = served.runs(call())
    assert reply.status == 200
    assert reply.body["roots"][0]["runs"][0]["run_id"] == run.name
    reply = served.reviews(call({"root": 0, "run": run.name}))
    assert reply.status == 200 and reply.body["root"] == 0 and reply.body["run"] == run.name
    listing = reply.body["listing"]
    assert listing["state"] == "review_required" and listing["run_id"] == run.name
    assert sorted(by_check(listing)) == ["pose_deformation", "seams"]
    assert reply.body["job"]["state"] == "none" and reply.body["node"]["state"] == "none"
    # For the monitor: the stages of the report, and every check of the validation.
    assert [(stage["stage"], stage["status"]) for stage in listing["stages"]] == [
        ("assemble", "passed"), ("validate", "needs_review")]
    assert listing["validation"]["checks"]["structure"] == "passed"
    json.dumps(reply.body)                       # all of it can be sent as JSON
    missing = served.reviews(call({"root": 0, "run": "run-0000000000000000"}))
    assert missing.status == 404 and missing.body["reason"] == "not_found"
    assert served.reviews(call({"root": 0, "run": "../.."})).status == 400
    assert served.reviews(call({})).status == 400


def test_a_decision_goes_to_core_and_comes_back_as_core_says(root: Path) -> None:
    run = validation_run(root)
    folder = root / "assemblies" / ASSEMBLY
    served = routes_of(root)
    listing = served.reviews(call({"root": 0, "run": run.name})).body["listing"]
    seams, tear = by_check(listing)["seams"], by_check(listing)["pose_deformation"]
    where = {"root": 0, "run": run.name}

    # A "no" needs a reason, and a tear cannot be approved unseen: Core's rules.
    reply = served.decision(call(body={**where, "request_id": seams["request_id"],
                                       "decision": "reject", "reviewer": "Lee"}))
    assert reply.status == 400 and reply.body["reason"] == "bad_input"
    reply = served.decision(call(body={**where, "request_id": tear["request_id"],
                                       "decision": "approve", "reviewer": "Kim",
                                       "comment": "looked"}))
    assert reply.status == 400 and reply.body["reason"] == "bad_input"
    assert records(root) == []

    reply = served.decision(call(body={
        **where, "request_id": tear["request_id"], "decision": "approve", "reviewer": "Kim",
        "comment": "the thigh is fine", "reviewed": ["pose_deformation.png", "assembled.png"]}))
    assert reply.status == 200 and reply.body["status"] == "recorded"
    assert reply.body["decision"] == "approved" and reply.body["run_state"] == "review_required"
    document = json.loads((folder / "validation-approvals.json").read_text(encoding="utf-8"))
    [approval] = document["approvals"]
    assert approval["reviewer"] == "Kim" and approval["kind"] == "human"
    assert sorted(picture["name"] for picture in approval["reviewed"]) == [
        "assembled.png", "pose_deformation.png"]

    reply = served.decision(call(body={**where, "request_id": seams["request_id"],
                                       "decision": "reject", "reviewer": "Lee",
                                       "comment": "the seam at the waist is open"}))
    assert reply.status == 200 and reply.body["decision"] == "rejected"
    assert reply.body["run_state"] == "rejected"
    assert records(root) == [
        str(Path("assemblies") / ASSEMBLY / "review-decisions.json"),
        str(Path("assemblies") / ASSEMBLY / "validation-approvals.json")]
    listing = served.reviews(call({"root": 0, "run": run.name})).body["listing"]
    assert {check: request["state"] for check, request in by_check(listing).items()} == {
        "seams": "rejected", "pose_deformation": "approved"}

    # Nothing the request says can make the decision another kind than a person's.
    reply = served.decision(call(body={**where, "request_id": seams["request_id"],
                                       "decision": "approve", "reviewer": "Kim",
                                       "kind": "development", "comment": "ok after all"}))
    assert reply.status == 200 and reply.body["record"]["kind"] == "human"
    assert served.reviews(call({"root": 0, "run": run.name})).body["listing"][
        "state"] == "approved"


def test_what_core_refuses_is_passed_on_with_its_reason(root: Path, tmp_path_factory) -> None:
    second = tmp_path_factory.mktemp("second").resolve()
    run = gate_run(root)
    served = routes_of(root, output_roots=(root, second))
    where = {"root": 0, "run": run.name}
    [request] = served.reviews(call(where)).body["listing"]["requests"]
    answer = {**where, "request_id": request["request_id"], "decision": "approve",
              "reviewer": "Kim", "comment": "arms checked"}

    left_marker(run, os.getpid(), run_id=run.name, stage="validate")
    reply = served.decision(call(body=answer))
    assert reply.status == 409 and reply.body["status"] == "refused"
    assert reply.body["reason"] == "running"
    (run / "running.json").unlink()

    profile = root / ASSET / "pose-profile.json"
    profile.write_text(profile.read_text(encoding="utf-8") + " ", encoding="utf-8")
    reply = served.decision(call(body=answer))
    assert reply.status == 409 and reply.body["reason"] == "stale_request"
    assert "Nothing was recorded" in reply.body["message"]
    assert records(root) == []

    failed = validation_run(second, structure="failed")
    listing = served.reviews(call({"root": 1, "run": failed.name})).body["listing"]
    structure = next(entry for entry in listing["requests"] if entry["check"] == "structure")
    reply = served.decision(call(body={
        "root": 1, "run": failed.name, "request_id": structure["request_id"],
        "decision": "approve", "reviewer": "Kim", "comment": "let it through"}))
    assert reply.status == 409 and reply.body["reason"] == "not_approvable"
    assert records(root) == [] and records(second) == []


def test_a_decision_that_is_badly_formed_never_reaches_core(root: Path) -> None:
    run = gate_run(root)
    asked: list = []

    def counting(arguments, settings):
        asked.append(list(arguments))
        return in_process(arguments, settings)
    served = routes_of(root, counting)
    where = {"root": 0, "run": run.name}
    [request] = served.reviews(call(where)).body["listing"]["requests"]
    good = {**where, "request_id": request["request_id"], "decision": "approve",
            "reviewer": "Kim", "comment": "arms checked"}
    asked.clear()
    for change in ({"decision": "auto-approve"}, {"decision": None}, {"reviewer": ""},
                   {"reviewer": "   "}, {"reviewer": 7}, {"reviewer": "K" * 201},
                   {"reviewer": "Kim\x00"}, {"comment": "c" * 4001}, {"comment": ["a"]},
                   {"request_id": "review-XYZ"}, {"request_id": "--reviewed"},
                   {"request_id": None}, {"reviewed": "pose.png"}, {"reviewed": [1]},
                   {"keep_pairs": "yes"}, {"keep_pairs": 1},
                   {"run": "../.."}, {"root": 4}):
        reply = served.decision(call(body={**good, **change}))
        assert reply.status in (400, 404) and reply.body["status"] == "error", change
    for text in ("", "not json", "[1, 2]", '"approve"', "x" * (routes.BODY_LIMIT + 1)):
        reply = served.decision(call(text=text))
        assert reply.status == 400 and reply.body["reason"] == "bad_input", text[:20]
    assert not any(arguments[0] == "decide" for arguments in asked)
    # A picture that Core did not list for the request cannot be named as looked at.
    reply = served.decision(call(body={**good, "reviewed": ["../run-report.json"]}))
    assert reply.status == 404 and reply.body["reason"] == "not_found"
    reply = served.decision(call(body={**good, "reviewed": ["segmentation_body.png"]}))
    assert reply.status == 404
    assert not any(arguments[0] == "decide" for arguments in asked)
    assert records(root) == []

    # Keeping crossings is passed on as asked, and Core refuses it where there are none.
    reply = served.decision(call(body={**good, "keep_pairs": True}))
    assert reply.status == 400 and "pairs_to_keep" in reply.body["message"]
    assert "--keep-pairs" in asked[-1] and records(root) == []

    # What a person types is one argument, whatever it looks like.
    reply = served.decision(call(body={**good, "reviewer": "--kind=development",
                                       "comment": "--reviewed x --decision=reject"}))
    assert reply.status == 200 and reply.body["decision"] == "approved"
    assert reply.body["record"]["reviewer"] == "--kind=development"
    assert reply.body["record"]["kind"] == "human"
    assert reply.body["record"]["note"] == "--reviewed x --decision=reject"


def test_only_this_computer_and_this_page_may_call(root: Path) -> None:
    run = gate_run(root)
    served = routes_of(root)
    where = {"root": 0, "run": run.name}
    [request] = served.reviews(call(where)).body["listing"]["requests"]
    answer = {**where, "request_id": request["request_id"], "decision": "approve",
              "reviewer": "Kim", "comment": "arms checked"}
    same = {"origin": "http://" + HOST, "sec_fetch_site": "same-origin"}
    refused = [
        call(body=answer, peer="192.168.0.7"),                    # another computer
        call(body=answer, peer="10.0.0.1", **same),
        call(body=answer, peer=None),                             # nobody can be named
        call(body=answer, peer="localhost"),                      # a name is not an address
        call(body=answer, host="evil.example:8188"),              # a name made to resolve here
        call(body=answer, host="evil.example:8188", origin="http://evil.example:8188"),
        call(body=answer, host="192.168.0.5:8188"),
        call(body=answer, host=None),
        call(body=answer, origin="http://evil.example"),          # a foreign page
        call(body=answer, origin="null"),
        call(body=answer, origin="http://[::1"),                    # malformed IPv6 origin
        call(body=answer, origin="http://127.0.0.1:9999"),
        call(body=answer, sec_fetch_site="cross-site"),
        call(body=answer, sec_fetch_site="same-site"),
        call(body=answer, x_modularcharacter_review=None),        # no custom header
        call(body=answer, content_type="application/x-www-form-urlencoded"),
        call(body=answer, content_type="text/plain"),
        call(body=answer, content_type="multipart/form-data"),
    ]
    for attempt in refused:
        for handler in (served.decision, served.resume):
            reply = handler(attempt)
            assert reply.status == 403 and reply.body["reason"] == "forbidden", attempt
    assert records(root) == []
    for handler, query in ((served.runs, {}), (served.reviews, where),
                           (served.resume_status, where)):
        assert handler(call(query, peer="192.168.0.7")).status == 403
        assert handler(call(query, host="evil.example")).status == 403
        assert handler(call(query, origin="http://evil.example")).status == 403
        assert handler(call(query, sec_fetch_site="cross-site")).status == 403
        assert handler(call(query, x_modularcharacter_review=None)).status == 403
        assert handler(call(query, **same)).status == 200
    for host in ("localhost:8188", "LOCALHOST", "[::1]:8188", "127.0.0.2:8188"):
        assert served.reviews(call(where, host=host)).status == 200, host
    for peer in ("::1", "127.0.0.9", "::ffff:127.0.0.1"):
        assert served.reviews(call(where, peer=peer)).status == 200, peer

    # Opened on purpose: other computers may call, foreign pages still may not.
    opened = routes_of(root, allow_remote=True)
    far = {"peer": "192.168.0.7", "host": "studio-pc:8188"}
    assert opened.reviews(call(where, **far)).status == 200
    assert opened.decision(call(body=answer, **far, origin="http://evil.example")).status == 403
    assert opened.decision(call(body=answer, **far, sec_fetch_site="cross-site")).status == 403
    assert opened.decision(call(body=answer, **far, x_modularcharacter_review=None)
                           ).status == 403
    assert opened.decision(call(body=answer, **far, content_type="text/plain")).status == 403
    assert records(root) == []
    reply = opened.decision(call(body=answer, **far, origin="http://studio-pc:8188"))
    assert reply.status == 200 and reply.body["status"] == "recorded"

    assert not routes.is_loopback("") and not routes.is_loopback("0.0.0.0")
    assert not routes.is_loopback("::ffff:192.168.0.7") and routes.is_loopback("::1%lo0")


def test_a_picture_is_served_by_name_from_the_listing_and_from_nowhere_else(
    root: Path,
) -> None:
    run = validation_run(root)
    served = routes_of(root)
    where = {"root": 0, "run": run.name}
    listing = served.reviews(call(where)).body["listing"]
    seams, tear = by_check(listing)["seams"], by_check(listing)["pose_deformation"]
    assert [picture["name"] for picture in seams["pictures"]] == [
        "assembled.png", "seams.png", "seams_detail.png"]
    # As an <img> asks: no custom header, the browser's same-origin mark.
    asked = {"x_modularcharacter_review": None, "sec_fetch_site": "same-origin"}
    reply = served.picture(call({**where, "request": seams["request_id"],
                                 "name": "seams_detail.png"}, **asked))
    assert reply.status == 200 and reply.body is None
    assert reply.file == run / "review" / "validation" / "seams_detail.png"
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    for query in (
        {**where, "request": seams["request_id"], "name": "pose_deformation.png"},
        {**where, "request": seams["request_id"], "name": "../../run-report.json"},
        {**where, "request": seams["request_id"], "name": str(run / "run-report.json")},
        {**where, "request": seams["request_id"], "name": "pictures.json"},
        {**where, "request": "review-" + "0" * 16, "name": "seams.png"},
        {**where, "request": seams["request_id"]}, {**where, "name": "seams.png"},
        {**where, "request": "../x", "name": "seams.png"},
        {"root": 0, "run": "..", "request": seams["request_id"], "name": "seams.png"},
    ):
        reply = served.picture(call(query, **asked))
        assert reply.status in (400, 404) and reply.file is None, query
    # A path in the request is not read at all.
    reply = served.picture(call({
        **where, "request": seams["request_id"], "name": "seams.png",
        "path": str(root / "assemblies" / ASSEMBLY / "assembly-plan.json")}, **asked))
    assert reply.file == run / "review" / "validation" / "seams.png"
    assert served.picture(call({**where, "request": tear["request_id"],
                                "name": "pose_deformation.png"}, **asked)).status == 200
    for attempt in (dict(peer="192.168.0.7"), dict(host="evil.example"),
                    dict(sec_fetch_site="cross-site"), dict(origin="http://evil.example")):
        reply = served.picture(call({**where, "request": seams["request_id"],
                                     "name": "seams.png"}, **{**asked, **attempt}))
        assert reply.status == 403 and reply.file is None, attempt


def test_a_path_outside_the_review_folder_is_not_served_even_if_listed(root: Path) -> None:
    """Were a listing ever to name a file elsewhere, the route still would not send it."""
    run = gate_run(root)
    secret = root / "secret.png"
    secret.write_bytes(b"secret")
    identity = "review-" + "1" * 16

    def forged(arguments, settings):
        return 1, json.dumps({"state": "review_required", "requests": [{
            "request_id": identity, "state": "review_required", "pictures": [
                {"name": "secret.png", "path": str(secret)},
                {"name": "up.png", "path": str(run / "review" / ".." / ".." / ".." /
                                               "secret.png")},
                {"name": "report", "path": str(run / "run-report.json")},
                {"name": "notpng", "path": str(run / "review" / "pictures.json")},
                {"name": "gone.png", "path": str(run / "review" / "gone.png")},
                {"name": "pose_source.png", "path": str(run / "review" / "pose_source.png")},
            ]}]}), ""
    served = routes_of(root, forged)
    where = {"root": 0, "run": run.name, "request": identity}
    for name in ("secret.png", "up.png", "report", "notpng", "gone.png"):
        reply = served.picture(call({**where, "name": name}))
        assert reply.status == 404 and reply.file is None, name
    assert served.picture(call({**where, "name": "pose_source.png"})).file == (
        run / "review" / "pose_source.png")


# --- going on ------------------------------------------------------------------------------

def stand_in(script: str):
    """A command in place of `resume`: a Python that runs `script`."""
    return lambda settings, run_dir: [sys.executable, "-c", script, str(run_dir)]


def test_resume_is_started_followed_and_one_at_a_time(root: Path) -> None:
    run = gate_run(root)
    settings = settings_of(root)
    assert service.resume_command(settings, run) == [
        sys.executable, "-m", "modularcharacter", "resume", str(run), "--json"]
    gate = run / "go"
    jobs = service.ResumeJobs(stand_in(
        "import sys, time, pathlib\n"
        "print('Run again', flush=True)\n"
        "gate = pathlib.Path(sys.argv[1]) / 'go'\n"
        "while not gate.exists(): time.sleep(0.05)\n"
        "for number in range(300): print('line', number)\n"
        "sys.stdout.flush()\n"
        "print('stopped at validate', file=sys.stderr)\n"
        "sys.exit(1)\n"))
    assert jobs.status(run) == {"state": "none", "pid": None, "started_at": None,
                                "ended_at": None, "exit_code": None, "output": [],
                                "result": None}
    served = routes_of(root, jobs=jobs)
    where = {"root": 0, "run": run.name}
    reply = served.resume(call(body=where))
    assert reply.status == 202 and reply.body["status"] == "started"
    assert reply.body["job"]["state"] == "running" and reply.body["job"]["pid"] > 0
    again = served.resume(call(body=where))
    assert again.status == 409 and again.body["reason"] == "running"
    assert again.body["status"] == "refused"
    assert served.resume_status(call(where)).body["job"]["state"] == "running"
    assert served.reviews(call(where)).body["job"]["state"] == "running"
    gate.write_text("", encoding="utf-8")
    ended = jobs.wait(run)
    assert ended["state"] == "ended" and ended["exit_code"] == 1 and ended["ended_at"]
    assert len(ended["output"]) == service.OUTPUT_LINES       # the last lines only
    assert ended["output"][-1] == "stopped at validate" and "line 299" in ended["output"]
    assert served.resume_status(call(where)).body["job"] == ended
    # Once it ended, it can be given again.
    assert served.resume(call(body=where)).status == 202
    assert jobs.wait(run)["exit_code"] == 1

    assert served.resume(call(body={"root": 0, "run": "../.."})).status == 400
    assert served.resume(call(body={"root": 0, "run": "run-0000000000000000"})).status == 404
    assert served.resume_status(call({"root": 3, "run": run.name})).status == 404


def test_resume_status_recovers_interrupted_run_after_extension_restart(root: Path) -> None:
    run = gate_run(root)
    left_marker(run, gone_pid())
    # A fresh routes instance stands in for a ComfyUI server that just restarted:
    # its in-memory job and node-tail registries are empty.
    restarted = routes_of(root)
    answer = restarted.resume_status(call({"root": 0, "run": run.name}))

    assert answer.status == 200
    assert answer.body["job"]["state"] == "none"
    assert answer.body["node"]["state"] == "none"
    assert answer.body["listing"]["state"] == "interrupted"
    assert answer.body["listing"]["running"]["alive"] is False
    assert answer.body["listing"]["run_id"] == run.name


def test_simultaneous_resume_requests_start_only_one_process(root: Path) -> None:
    run = gate_run(root)
    settings = settings_of(root)
    gate = run / "release-resume"
    commands: list[Path] = []
    commands_lock = threading.Lock()

    def command(settings, run_dir):
        with commands_lock:
            commands.append(run_dir)
        return stand_in(
            "import pathlib, time, sys\n"
            "gate = pathlib.Path(sys.argv[1]) / 'release-resume'\n"
            "while not gate.exists(): time.sleep(0.02)\n"
        )(settings, run_dir)

    jobs = service.ResumeJobs(command)
    barrier = threading.Barrier(8)
    outcomes: list[str] = []
    outcome_lock = threading.Lock()

    def ask() -> None:
        barrier.wait()
        try:
            jobs.start(settings, run)
            result = "started"
        except service.Problem as problem:
            result = problem.reason
        with outcome_lock:
            outcomes.append(result)

    workers = [threading.Thread(target=ask) for _ in range(8)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(10)

    assert all(not worker.is_alive() for worker in workers)
    assert outcomes.count("started") == 1
    assert outcomes.count("running") == 7
    assert commands == [run]
    assert jobs.status(run)["state"] == "running"

    gate.write_text("go", encoding="utf-8")
    assert jobs.wait(run)["exit_code"] == 0


def test_a_resume_that_cannot_start_is_said_so_and_another_run_is_not_held_back(
    root: Path, tmp_path_factory,
) -> None:
    second = tmp_path_factory.mktemp("second").resolve()
    run, other = gate_run(root), validation_run(second)
    settings = settings_of(root, output_roots=(root, second))
    broken = service.ResumeJobs(lambda settings, run_dir: [str(root / "no-python.exe")])
    with pytest.raises(service.Problem) as refused:
        broken.start(settings, run)
    assert refused.value.reason == "core_unavailable" and broken.status(run)["state"] == "none"
    with pytest.raises(service.Problem) as refused:
        service.ResumeJobs().start(settings_of(root, python=None), run)
    assert refused.value.reason == "not_configured"

    jobs = service.ResumeJobs(stand_in("import sys; print(sys.argv[1]); sys.exit(0)"))
    jobs.start(settings, run)
    jobs.start(settings, other)
    assert jobs.wait(run) == {**jobs.status(run), "state": "ended", "exit_code": 0,
                              "output": [str(run)]}
    assert jobs.wait(other)["output"] == [str(other)]


def test_resume_of_a_real_report_is_core_s_own_command_and_refusal(root: Path) -> None:
    """`resume` itself, as a process: a report that does not say how its run was
    given is refused by Core with exit code 2, and the panel is told so. No
    Blender is started: Core refuses before any stage."""
    run = gate_run(root)
    jobs = service.ResumeJobs()
    jobs.start(settings_of(root), run)
    ended = jobs.wait(run)
    assert ended["state"] == "ended" and ended["exit_code"] == 2
    # What `resume --json` printed is read as its result and is not among the lines.
    assert ended["result"]["status"] == "error" and ended["result"]["reason"] == "bad_input"
    assert "does not say how its run was given" in ended["result"]["message"]
    assert not any(line.startswith("{") for line in ended["output"])


# --- asking a run to stop ------------------------------------------------------------------

def test_a_going_run_is_asked_to_stop_through_core_and_no_process_is_ended(root: Path) -> None:
    run = gate_run(root)
    served = routes_of(root)
    where = {"root": 0, "run": run.name}
    # This process stands in for the run: it must still be here afterwards.
    marker = left_marker(run, os.getpid(), run_id=run.name, stage="validate")
    before = marker.read_bytes()
    reply = served.stop(call(body={**where, "reviewer": " 김검토 "}))
    assert reply.status == 200 and reply.body["status"] == "requested"
    assert reply.body["stop_request"]["requested_by"] == "김검토"
    assert reply.body["running"]["stage"] == "validate"
    written = json.loads((run / "stop-request.json").read_text(encoding="utf-8"))
    assert written["requested_by"] == "김검토" and written["marker"]["pid"] == os.getpid()
    assert marker.read_bytes() == before                   # Core's marker is not touched
    # The listing says who asked, and the list of runs that somebody did.
    going = served.reviews(call(where)).body["listing"]
    assert going["state"] == "running" and going["running"]["stop_request"][
        "requested_by"] == "김검토"
    [line] = served.runs(call()).body["roots"][0]["runs"]
    assert (line["state"], line["stage"], line["stop_asked"]) == ("running", "validate", True)
    # Asked again by somebody else, the first request stands.
    again = served.stop(call(body={**where, "reviewer": "Lee"}))
    assert again.status == 200 and again.body["status"] == "already_requested"
    assert again.body["stop_request"]["requested_by"] == "김검토"
    (run / "stop-request.json").unlink()

    # Badly formed: nobody named, a name that is no text, a run that is no run.
    for body in ({**where}, {**where, "reviewer": "  "}, {**where, "reviewer": 7},
                 {**where, "reviewer": "x" * 201}, {"root": 0, "run": "../..", "reviewer": "K"}):
        reply = served.stop(call(body=body))
        assert reply.status == 400 and reply.body["reason"] == "bad_input", body
    assert served.stop(call(body={"root": 0, "run": "run-0000000000000000",
                                  "reviewer": "Kim"})).status == 404
    assert served.stop(call(text="not json")).status == 400
    assert not (run / "stop-request.json").exists()

    # A run that is not going is refused by Core, and nothing is left behind.
    left_marker(run, gone_pid(), run_id=run.name)
    reply = served.stop(call(body={**where, "reviewer": "Kim"}))
    assert reply.status == 409 and reply.body["status"] == "refused"
    assert reply.body["reason"] == "interrupted"
    left_marker(run, os.getpid(), host="another-machine")
    assert served.stop(call(body={**where, "reviewer": "Kim"})).body["reason"] == "cannot_check"
    marker.unlink()
    reply = served.stop(call(body={**where, "reviewer": "Kim"}))
    assert reply.status == 409 and reply.body["reason"] == "not_running"
    assert sorted(entry.name for entry in run.iterdir()) == ["review", "run-report.json"]
    assert records(root) == []                             # and nothing was decided


def test_stop_is_core_s_own_command_through_a_real_process(root: Path) -> None:
    """`python -m modularcharacter stop` as a process, for a marker that names
    this test's process: the command line, the encoding and the exit codes."""
    run = gate_run(root)
    settings = settings_of(root)
    status, answer = service.stop(settings, run, "Kim")
    assert status == 409 and answer["reason"] == "not_running"
    left_marker(run, os.getpid(), run_id=run.name)
    status, answer = service.stop(settings, run, "김검토")
    assert status == 200 and answer["status"] == "requested"
    assert answer["stop_request"]["requested_by"] == "김검토"
    assert json.loads((run / "stop-request.json").read_text(encoding="utf-8"))[
        "requested_by"] == "김검토"
    # A pipeline that has no `stop` prints no JSON: said so, not guessed at.
    with pytest.raises(service.Problem) as old:
        service.stop(settings, run, "Kim", lambda *_: (2, "", "invalid choice: 'stop'"))
    assert old.value.reason == "core_unavailable"


def test_the_lines_of_a_process_a_node_started_are_kept_for_the_panel(root: Path) -> None:
    import collections

    run = gate_run(root)
    tails = service.Tails()
    assert tails.status(run) == {"state": "none", "pid": None, "started_at": None,
                                 "ended_at": None, "output": []}
    lines = collections.deque(["extract: passed\n", "plan\r\n"], maxlen=3)
    tails.follow(run, lines, 4242)
    tails.follow(run, lines, 4242)                         # said again: the same process
    found = tails.status(run)
    assert (found["state"], found["pid"], found["output"]) == (
        "running", 4242, ["extract: passed", "plan"])
    lines.extend(["assemble\n", "validate\n"])              # the node keeps the last only
    assert tails.status(run)["output"] == ["plan", "assemble", "validate"]
    tails.ended(lines)
    ended = tails.status(run)
    assert ended["state"] == "ended" and ended["ended_at"] and ended["output"][-1] == "validate"
    json.dumps(ended)
    # The route gives them beside the panel's own job.
    settings = settings_of(root)
    served = ReviewRoutes(lambda: settings, in_process, service.ResumeJobs(),
                          service.Pictures(), tails)
    body = served.reviews(call({"root": 0, "run": run.name})).body
    assert body["node"] == ended and body["job"]["state"] == "none"
    # A later process for the same run takes its place.
    tails.follow(run, collections.deque(["again\n"]), 4243)
    assert tails.status(run)["state"] == "running" and tails.status(run)["pid"] == 4243


# --- the gate node -------------------------------------------------------------------------

def test_the_gate_passes_a_run_only_when_everything_asked_is_approved(root: Path) -> None:
    run = validation_run(root)
    settings = settings_of(root)
    served = routes_of(root)
    where = {"root": 0, "run": run.name}
    listing = served.reviews(call(where)).body["listing"]
    seams, tear = by_check(listing)["seams"], by_check(listing)["pose_deformation"]
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    said = str(closed.value)
    assert run.name in said and "검토 필요" in said and "승인되지 않은 검토 요청 2개" in said
    assert seams["request_id"] in said and tear["request_id"] in said
    assert "아무것도 승인하지 않습니다" in said
    assert records(root) == []

    served.decision(call(body={**where, "request_id": seams["request_id"],
                               "decision": "approve", "reviewer": "Kim", "comment": "ok"}))
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    assert "1개" in str(closed.value) and seams["request_id"] not in str(closed.value)
    served.decision(call(body={**where, "request_id": tear["request_id"],
                               "decision": "approve", "reviewer": "Kim", "comment": "ok",
                               "reviewed": ["pose_deformation.png"]}))
    assert nodes.check_run(str(run), settings, in_process) == str(run)
    assert nodes.check_run(str(run / "run-report.json"), settings, in_process) == str(run)

    # A "no" afterwards closes it again; so does a run that is going.
    served.decision(call(body={**where, "request_id": seams["request_id"],
                               "decision": "reject", "reviewer": "Lee", "comment": "no"}))
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    assert "거절됨" in str(closed.value)
    served.decision(call(body={**where, "request_id": seams["request_id"],
                               "decision": "approve", "reviewer": "Kim", "comment": "ok"}))
    assert nodes.check_run(str(run), settings, in_process) == str(run)
    left_marker(run, os.getpid(), run_id=run.name)
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    assert "실행 중" in str(closed.value)
    left_marker(run, gone_pid(), run_id=run.name)
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    assert "중단됨" in str(closed.value)


def test_the_gate_stays_closed_when_it_cannot_find_out(root: Path, tmp_path_factory) -> None:
    run = gate_run(root)
    settings = settings_of(root)
    outside = gate_run(tmp_path_factory.mktemp("outside").resolve())
    for folder, known, runner in [
        (str(outside), settings, in_process), ("", settings, in_process),
        (str(run), Settings(), in_process), (str(run), settings_of(root, python=None),
                                             service.run_core),
        (str(run), settings, lambda arguments, settings: (0, "", "")),
        (str(run), settings, lambda arguments, settings: (0, '{"state": "approved"}', "")),
    ]:
        with pytest.raises(nodes.ReviewGateClosed) as closed:
            nodes.check_run(folder, known, runner)
        assert "확인하지 못했습니다" in str(closed.value), folder

    # A report that says `completed` does not pass over a request that is not approved,
    # and a state Core does not give passes nothing.
    report = json.loads((run / "run-report.json").read_text(encoding="utf-8"))
    (run / "run-report.json").write_text(json.dumps({**report, "status": "completed"}),
                                         encoding="utf-8")
    assert service.reviews(settings, run, in_process)["state"] == "completed"
    with pytest.raises(nodes.ReviewGateClosed) as closed:
        nodes.check_run(str(run), settings, in_process)
    assert "1개" in str(closed.value)
    for state in ("review_required", "failed", "stale", "anything", None):
        with pytest.raises(nodes.ReviewGateClosed):
            nodes.check_run(str(run), settings, lambda arguments, settings, state=state: (
                0, json.dumps({"run_id": "r", "state": state, "requests": []}), ""))
    assert nodes.check_run(str(run), settings, lambda arguments, settings: (
        0, json.dumps({"run_id": "r", "state": "completed", "requests": []}), "")) == str(run)


def test_the_node_is_a_node_as_comfyui_reads_one_and_decides_nothing() -> None:
    node = nodes.ModularCharacterReviewGate
    assert node.INPUT_TYPES() == {"required": {}, "optional": {
        "run_folder": ("STRING", {"default": "", "multiline": False}),
        "run": (nodes.RUN_TYPE, {"forceInput": True})}}
    assert node.RETURN_TYPES == ("STRING", nodes.RUN_TYPE) and node.FUNCTION == "check"
    assert callable(getattr(node, node.FUNCTION)) and node.CATEGORY == "ModularCharacter"
    first, second = node.IS_CHANGED(run_folder="x"), node.IS_CHANGED(run_folder="x")
    assert first != second                      # asked every time, never cached
    source = (PACKAGE / "nodes.py").read_text(encoding="utf-8")
    assert "decide(" not in source and "ResumeJobs" not in source and "JOBS" not in source


# --- the part that is handed a server ------------------------------------------------------

class FakeTransport:
    def __init__(self, peer) -> None:
        self.peer = peer

    def get_extra_info(self, name, default=None):
        return self.peer if name == "peername" else default


class FakeRequest:
    """What `call_of` reads of an aiohttp request."""

    def __init__(self, method: str, peer, headers: dict, query: dict | None = None,
                 body: str | None = None, content_type: str = "application/octet-stream"
                 ) -> None:
        self.method, self.headers, self.query = method, headers, query or {}
        self.transport = FakeTransport(peer) if peer is not ... else None
        self.content_type, self._body = content_type, body
        self.content_length = None if body is None else len(body.encode("utf-8"))
        self.read = 0

    async def text(self) -> str:
        self.read += 1
        return self._body or ""


class FakeTable:
    def __init__(self) -> None:
        self.added: dict[tuple[str, str], object] = {}

    def _adder(self, method: str):
        def route(path: str):
            def decorator(handler):
                self.added[(method, path)] = handler
                return handler
            return decorator
        return route

    def __getattr__(self, method: str):
        if method in ("get", "post"):
            return self._adder(method)
        raise AttributeError(method)


class FakeWeb:
    @staticmethod
    def json_response(data, *, status=200, headers=None):
        return {"json": json.loads(json.dumps(data)), "status": status, "headers": headers}

    @staticmethod
    def FileResponse(*, path, headers=None):  # noqa: N802 - aiohttp's name
        return {"file": path, "headers": headers}


def test_the_peer_is_the_socket_s_address_and_never_a_header() -> None:
    headers = {"Host": HOST, "X-Forwarded-For": "127.0.0.1", "X-Real-IP": "127.0.0.1",
               "X-ModularCharacter-Review": "1"}
    seen = asyncio.run(routes.call_of(FakeRequest(
        "GET", ("192.168.0.7", 51234), headers, {"root": "0"})))
    assert seen.peer == "192.168.0.7" and seen.query == {"root": "0"} and seen.text is None
    assert seen.headers[routes.HEADER] == "1" and seen.headers["host"] == HOST
    assert asyncio.run(routes.call_of(FakeRequest("GET", None, headers))).peer is None
    assert asyncio.run(routes.call_of(FakeRequest("GET", ..., headers))).peer is None
    six = asyncio.run(routes.call_of(FakeRequest("GET", ("::1", 5, 0, 0), headers)))
    assert six.peer == "::1"
    posted = FakeRequest("POST", ("127.0.0.1", 5), headers, body='{"a": 1}',
                         content_type="application/json")
    seen = asyncio.run(routes.call_of(posted))
    assert seen.text == '{"a": 1}' and seen.content_type == "application/json"
    long = FakeRequest("POST", ("127.0.0.1", 5), headers, body="x" * (routes.BODY_LIMIT + 1))
    assert asyncio.run(routes.call_of(long)).text is None and long.read == 0


def test_registered_on_a_server_the_routes_answer_as_the_functions_do(root: Path) -> None:
    run = gate_run(root)
    table = FakeTable()
    added = routes.register(table, FakeWeb, routes_of(root))
    assert added == ["GET /modularcharacter/review/runs", "GET /modularcharacter/review/reviews",
                     "GET /modularcharacter/review/picture",
                     "POST /modularcharacter/review/decision",
                     "POST /modularcharacter/review/resume",
                     "GET /modularcharacter/review/resume",
                     "POST /modularcharacter/review/stop",
                     "GET /modularcharacter/review/check"]
    assert len(table.added) == 8
    headers = {"Host": HOST, "X-ModularCharacter-Review": "1"}
    local, where = ("127.0.0.1", 50000), {"root": "0", "run": run.name}

    def ask(method: str, name: str, request: FakeRequest) -> dict:
        return asyncio.run(table.added[(method, f"/modularcharacter/review/{name}")](request))

    answer = ask("get", "reviews", FakeRequest("GET", local, headers, where))
    assert answer["status"] == 200 and answer["headers"]["Cache-Control"] == "no-store"
    [request] = answer["json"]["listing"]["requests"]
    sent = ask("get", "picture", FakeRequest("GET", local, {"Host": HOST}, {
        **where, "request": request["request_id"], "name": "pose_converted.png"}))
    assert sent["file"] == run / "review" / "pose_converted.png"
    body = json.dumps({"root": 0, "run": run.name, "request_id": request["request_id"],
                       "decision": "approve", "reviewer": "Kim", "comment": "arms checked",
                       "reviewed": ["pose_converted.png"]})
    for peer, sent_headers, kind in [
        (("192.168.0.7", 50000), headers, "application/json"),
        (local, {**headers, "Origin": "http://evil.example"}, "application/json"),
        (local, {"Host": HOST}, "application/json"),
        (local, headers, "application/x-www-form-urlencoded"),
    ]:
        answer = ask("post", "decision", FakeRequest("POST", peer, sent_headers, body=body,
                                                     content_type=kind))
        assert answer["status"] == 403 and answer["json"]["reason"] == "forbidden"
    assert records(root) == []
    answer = ask("post", "decision", FakeRequest(
        "POST", local, {**headers, "Origin": "http://" + HOST}, body=body,
        content_type="application/json"))
    assert answer["status"] == 200 and answer["json"]["run_state"] == "approved"
    assert records(root) == [str(Path(ASSET) / "approvals.json")]
    # The stop route is guarded as the decision route is.
    left_marker(run, os.getpid(), run_id=run.name)
    stop = json.dumps({"root": 0, "run": run.name, "reviewer": "Kim"})
    for peer, sent_headers, kind in [
        (("192.168.0.7", 50000), headers, "application/json"),
        (local, {**headers, "Origin": "http://evil.example"}, "application/json"),
        (local, {**headers, "Sec-Fetch-Site": "cross-site"}, "application/json"),
        (local, {"Host": HOST}, "application/json"),
        (local, {**headers, "Host": "review.example:8188"}, "application/json"),
        (local, headers, "text/plain"),
    ]:
        answer = ask("post", "stop", FakeRequest("POST", peer, sent_headers, body=stop,
                                                 content_type=kind))
        assert answer["status"] == 403 and answer["json"]["reason"] == "forbidden"
    assert not (run / "stop-request.json").exists()
    answer = ask("post", "stop", FakeRequest("POST", local, headers, body=stop,
                                             content_type="application/json"))
    assert answer["status"] == 200 and answer["json"]["status"] == "requested"
    assert (run / "stop-request.json").is_file()


# --- the panel's own logic, when Node is at hand -------------------------------------------

@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_the_panel_s_logic_under_node(tmp_path: Path) -> None:
    """The functions of `review_model.js` under Node, and the syntax of the panel
    script. The panel itself needs ComfyUI's page and is not run here."""
    for name in ("review_model.js", "review_panel.js"):
        shutil.copy(PACKAGE / "web" / name, tmp_path / name.replace(".js", ".mjs"))
    checked = subprocess.run(["node", "--check", str(tmp_path / "review_panel.mjs")],
                             capture_output=True, text=True, check=False)
    assert checked.returncode == 0, checked.stderr
    done = subprocess.run(
        ["node", str(REPO / "tests" / "js" / "review_model_check.mjs"),
         (tmp_path / "review_model.mjs").as_uri(), str(PACKAGE / "web" / "texts.ko.json")],
        capture_output=True, text=True, encoding="utf-8", check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "review_model: ok" in done.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_the_panel_draws_and_sends_against_stand_ins_for_comfyui_s_page(tmp_path: Path) -> None:
    """The panel script itself under Node, with a stand-in `document`, `app` and
    `api` (tests/js/review_panel_check.mjs). A mock: it shows that the script
    runs, draws what the routes answer and sends what they read. It does not
    show that ComfyUI's frontend loads the script or offers these APIs."""
    review = tmp_path / "extensions" / "review"
    shutil.copytree(PACKAGE / "web", review)
    (tmp_path / "scripts").mkdir()
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "scripts" / "app.js").write_text(
        "export const app = globalThis.__app;\n", encoding="utf-8")
    (tmp_path / "scripts" / "api.js").write_text(
        "export const api = globalThis.__api;\n", encoding="utf-8")
    done = subprocess.run(
        ["node", str(REPO / "tests" / "js" / "review_panel_check.mjs"), str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8", timeout=120, check=False)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "review_panel: ok" in done.stdout



def test_a_symlinked_runs_directory_cannot_reach_another_output_root(
    root: Path, tmp_path_factory
) -> None:
    outside = tmp_path_factory.mktemp("outside-runs").resolve()
    other = gate_run(outside)
    link = root / "runs"
    try:
        link.symlink_to(outside / "runs", target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link),
                               str(outside / "runs")], capture_output=True, check=False)
        if made.returncode != 0:
            pytest.skip("neither a symbolic link nor a junction can be made here")

    settings = settings_of(root)
    with pytest.raises(service.Problem) as refused:
        service.locate(settings, 0, other.name)
    assert refused.value.reason == "not_found"
    listing = service.list_runs(settings, in_process, service.Pictures())
    assert listing["roots"][0]["runs"] == []


def test_an_input_file_symlink_cannot_escape_its_configured_root(
    root: Path, tmp_path_factory
) -> None:
    inputs = root / "inputs"
    inputs.mkdir()
    outside = tmp_path_factory.mktemp("outside-input").resolve() / "character.fbx"
    outside.write_bytes(b"outside")
    link = inputs / "character.fbx"
    try:
        link.symlink_to(outside)
    except OSError:
        if sys.platform != "win32":
            raise
        made = subprocess.run(["cmd", "/c", "mklink", str(link), str(outside)],
                              capture_output=True, check=False)
        if made.returncode != 0:
            pytest.skip("a file symbolic link cannot be made here")

    settings = settings_of(root, input_roots=(inputs.resolve(),))
    with pytest.raises(service.Problem) as refused:
        pipeline.input_file(settings, str(link), pipeline.ASSET_EXTENSIONS, "asset file")
    assert refused.value.reason == "outside_input_roots"


def test_a_picture_in_an_asset_workspace_is_served_and_none_beside_it(root: Path) -> None:
    """A conversion's pictures lie with the converted garment, not with the plan."""
    run, asset, identity = gate_run(root), "asset-" + "c" * 16, "review-" + "3" * 16
    places = {"served.png": root / asset / "review",
              "deeper.png": root / asset / "review" / "more",
              "beside.png": root / asset / "parts",
              "other.png": root / "assemblies" / "review",
              "nested.png": root / "elsewhere" / asset / "review",
              "listed.json": root / asset / "review"}
    for name, folder in places.items():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b"picture")

    def listed(arguments, settings):
        return 1, json.dumps({"state": "review_required", "requests": [{
            "request_id": identity, "state": "review_required", "pictures": [
                {"name": name, "path": str(folder / name)}
                for name, folder in places.items()]}]}), ""

    served = routes_of(root, listed)
    for name, folder in places.items():
        reply = served.picture(call({"root": 0, "run": run.name,
                                     "request": identity, "name": name}))
        if name == "served.png":
            assert reply.status == 200 and reply.file == folder / name
        else:
            assert reply.status == 404 and reply.file is None, name


def test_a_review_picture_symlink_cannot_serve_a_file_outside_the_run(root: Path) -> None:
    run = gate_run(root)
    secret = root / "outside-secret.png"
    secret.write_bytes(b"secret")
    link = run / "review" / "linked.png"
    try:
        link.symlink_to(secret)
    except OSError:
        if sys.platform != "win32":
            raise
        made = subprocess.run(["cmd", "/c", "mklink", str(link), str(secret)],
                              capture_output=True, check=False)
        if made.returncode != 0:
            pytest.skip("a file symbolic link cannot be made here")
    identity = "review-" + "2" * 16

    def forged(arguments, settings):
        return 1, json.dumps({"state": "review_required", "requests": [{
            "request_id": identity, "state": "review_required", "pictures": [
                {"name": "linked.png", "path": str(link)},
            ]}]}), ""

    served = routes_of(root, forged)
    reply = served.picture(call({"root": 0, "run": run.name,
                                 "request": identity, "name": "linked.png"}))
    assert reply.status == 404 and reply.file is None


def test_comfyui_review_service_can_decide_body_region_requests(tmp_path):
    run = make_body_review_run(tmp_path)
    settings = settings_of(run.parent.parent)
    pictures = service.Pictures()
    listing = service.reviews(settings, run, in_process, pictures)
    request = listing["requests"][0]
    assert request["subject"] == "body_reconstruction"
    status, answer = service.decide(
        settings, run, request["request_id"], "approve", "ComfyUI reviewer",
        "Checked the body region.", runner=in_process, pictures=pictures)
    assert status == 200
    assert answer["decision"] == "approved"
    updated = service.reviews(settings, run, in_process, pictures)
    assert updated["requests"][0]["state"] == "approved"
    assert str(Path("asset-workspace") / "body-region-approvals.json") in records(run.parent.parent)
