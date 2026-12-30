"""What the review panel needs of a run, got from Core and from nothing else.

Core is called as a command of its own Python (`python -m modularcharacter
reviews|decide|resume|stop`), never imported: ComfyUI's Python is another
environment, and the pipeline has dependencies of its own (pydantic, PyYAML).
The commands print JSON and use exit codes for this (docs/COMFYUI_EXTENSION.md).

Nothing here decides anything about an approval. What may be approved, what an
approval binds and whether a run may go on are Core's; this module passes the
question on and the answer back. It adds three things of its own:

- which folders may be touched at all: runs under the output roots of the
  settings, named by root number and run ID, never by a path from a request;
  and, for work done a step at a time, the asset workspaces and the plans
  under those roots, named by root number and their ID in the same way;
- which pictures may be read: those Core listed for a request of that run, and
  only when they lie in the run's `review` folder, or in that of an asset
  workspace under the same roots (the pictures of a converted garment);
- the bookkeeping of `resume` processes it started (one per run at a time, the
  exit code and the last lines of output), in memory only, and the last lines
  of what a process started by a node printed (`Tails`).

A run is asked to stop through Core's `stop` command, which ends no process:
the run ends itself before its next stage. Nothing here ends a process either.

Standard library only. No import of ComfyUI, aiohttp or `modularcharacter`.
"""
from __future__ import annotations

import collections
import json
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .settings import Settings

REPORT_NAME = "run-report.json"
MARKER_NAME = "running.json"
RUNS_DIR = "runs"
ASSEMBLIES_DIR = "assemblies"
PLAN_NAME = "assembly-plan.json"
MANIFEST_NAME = "manifest.json"
# What the panel can look at: a run, or a plan or an asset workspace that no run made.
KINDS = ("run", "plan", "workspace")
PICTURES_DIR = "review"
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
ASSET_ID = re.compile(r"asset-[0-9a-f]{16}")
REQUEST_ID = re.compile(r"review-[0-9a-f]{16}")
DECISIONS = ("approve", "reject", "request-changes")
PASSED = ("approved", "completed")
# Of a plan or an asset workspace by itself: every request approved, or none asked.
STEP_PASSED = ("approved", "clear")
CALL_SECONDS = 120
RUNS_LISTED = 40
OUTPUT_LINES = 200
REVIEWER_LENGTH, COMMENT_LENGTH, PICTURES_NAMED = 200, 4000, 64

# (exit code, standard output, standard error) of `python -m modularcharacter <arguments>`.
Runner = Callable[[Sequence[str], Settings], tuple[int, str, str]]


class Problem(Exception):
    """Something that keeps a request from being answered: `reason` is one word
    for a program, `status` the HTTP status the route gives it. `detail` is a
    second word where one reason has several causes a person must tell apart
    (which rule refused a request)."""

    def __init__(self, reason: str, message: str, status: int,
                 detail: str | None = None) -> None:
        super().__init__(message)
        self.reason, self.status, self.detail = reason, status, detail

    def body(self) -> dict[str, Any]:
        body = {"status": "error" if self.status != 409 else "refused",
                "reason": self.reason, "message": str(self)}
        return body if self.detail is None else {**body, "detail": self.detail}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- calling Core --------------------------------------------------------------------------

def core_command(settings: Settings, arguments: Sequence[str]) -> list[str]:
    if not settings.python:
        raise Problem("not_configured",
                      "The Python of ModularCharacter is not set (`python` in the settings).",
                      503)
    return [settings.python, "-m", "modularcharacter", *arguments]


def core_environment(settings: Settings) -> dict[str, str]:
    """The environment of a Core process: this one's, with UTF-8 output, the
    source folder when one is set, and the Blender of the settings."""
    environment = dict(os.environ)
    environment["PYTHONIOENCODING"] = "utf-8"
    if settings.pythonpath:
        environment["PYTHONPATH"] = os.pathsep.join(
            part for part in (settings.pythonpath, environment.get("PYTHONPATH")) if part)
    if settings.blender:
        environment["BLENDER_BIN"] = settings.blender
    return environment


def _quiet() -> dict[str, Any]:
    """On Windows, no console window for a process started by a server without one."""
    flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return {"creationflags": flag} if sys.platform == "win32" and flag else {}


def run_core(arguments: Sequence[str], settings: Settings) -> tuple[int, str, str]:
    """Run one Core command to its end. For `reviews` and `decide`, which take
    moments; `resume` goes through `ResumeJobs`, and the nodes' long commands through
    `pipeline.run_long`."""
    command = core_command(settings, arguments)
    try:
        done = subprocess.run(
            command, capture_output=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, timeout=CALL_SECONDS, check=False,
            env=core_environment(settings), cwd=settings.cwd or None, **_quiet())
    except subprocess.TimeoutExpired as error:
        raise Problem("core_unavailable",
                      f"ModularCharacter did not answer within {CALL_SECONDS} seconds.",
                      502) from error
    except (OSError, ValueError) as error:
        raise Problem("core_unavailable",
                      f"ModularCharacter could not be started ({command[0]}): {error}",
                      502) from error
    return done.returncode, done.stdout, done.stderr


def answer_of(code: int, out: str, err: str) -> dict[str, Any]:
    """The JSON object a Core command printed. Anything else means that Core is
    not what was called (a Python without the package, a crash)."""
    try:
        answer = json.loads(out)
        if not isinstance(answer, dict):
            raise ValueError("not an object")
    except ValueError as error:
        last = (err or out).strip().splitlines()[-1:] or ["no output"]
        raise Problem("core_unavailable",
                      f"ModularCharacter gave no answer that can be read (exit code {code}): "
                      f"{last[0][:400]}", 502) from error
    return answer


# --- which folders -------------------------------------------------------------------------

def root_of(settings: Settings, index: Any) -> Path:
    """The output root with this number in the settings."""
    try:
        if isinstance(index, bool) or (isinstance(index, float) and index != int(index)):
            raise ValueError
        number = int(index)
    except (TypeError, ValueError) as error:
        raise Problem("bad_input", "`root` must be the number of an output root.",
                      400) from error
    if not 0 <= number < len(settings.output_roots):
        raise Problem("not_found", f"There is no output root number {number}.", 404)
    return settings.output_roots[number]


def is_run(folder: Path) -> bool:
    return (folder / REPORT_NAME).is_file() or (folder / MARKER_NAME).is_file()


def locate(settings: Settings, index: Any, run_id: Any) -> Path:
    """The folder of a run, from the number of its output root and its ID.

    The ID is a single name, and the folder must be `<root>/runs/<ID>` itself
    once every link is followed: no other place can be reached through here."""
    root = root_of(settings, index)
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id) or ".." in run_id:
        raise Problem("bad_input", "`run` must be the ID of a run.", 400)
    wanted = root / RUNS_DIR / run_id
    try:
        found = wanted.resolve()
    except OSError as error:
        raise Problem("not_found", f"There is no run {run_id}.", 404) from error
    if found != wanted or not found.is_dir() or not is_run(found):
        raise Problem("not_found", f"There is no run {run_id} under output root {index}.", 404)
    return found


def kind_of(kind: Any) -> str:
    """The kind a request names: `run` when it names none."""
    if kind in (None, ""):
        return "run"
    if kind not in KINDS:
        raise Problem("bad_input", f"`scope` must be one of {', '.join(KINDS)}.", 400)
    return kind


def locate_item(settings: Settings, index: Any, identity: Any, kind: Any = None) -> Path:
    """The folder of a run, of a plan (`<root>/assemblies/<ID>`) or of an asset
    workspace (`<root>/<ID>`), from the number of its output root and its ID.

    As for a run: the ID is a single name, and the folder must be that very
    folder once every link is followed, and hold the plan or the manifest."""
    kind = kind_of(kind)
    if kind == "run":
        return locate(settings, index, identity)
    root = root_of(settings, index)
    if not isinstance(identity, str) or not RUN_ID.fullmatch(identity) or ".." in identity \
            or identity in (RUNS_DIR, ASSEMBLIES_DIR):
        raise Problem("bad_input", f"`run` must be the ID of a {kind}.", 400)
    wanted = root / ASSEMBLIES_DIR / identity if kind == "plan" else root / identity
    try:
        found = wanted.resolve()
    except OSError as error:
        raise Problem("not_found", f"There is no {kind} {identity}.", 404) from error
    holds = PLAN_NAME if kind == "plan" else MANIFEST_NAME
    if found != wanted or not found.is_dir() or not (found / holds).is_file():
        raise Problem("not_found", f"There is no {kind} {identity} under output root {index}.",
                      404)
    return found


def target_of(kind: str, folder: Path) -> list[str]:
    """How Core's `reviews` and `decide` are told what is meant."""
    if kind == "plan":
        return ["--plan", str(folder / PLAN_NAME)]
    if kind == "workspace":
        return ["--workspace", str(folder)]
    return [str(folder)]


def locate_folder(settings: Settings, folder: Any) -> Path:
    """The folder of a run given as a path (the gate node): only a run under one
    of the output roots of the settings."""
    if not isinstance(folder, str) or not folder.strip() or "\x00" in folder:
        raise Problem("bad_input", "No run folder was given.", 400)
    # As written, before the file system is asked anything: a path in a workflow
    # somebody else made may name another computer, and looking there would
    # already send it this user's sign-in.
    written = Path(os.path.normpath(Path(folder.strip()).expanduser()))
    written = written.parent if written.name == REPORT_NAME else written
    if not any(written.parent == root / RUNS_DIR for root in settings.output_roots):
        raise Problem("forbidden", f"{written} is not a run under an output root of the "
                      "settings.", 403)
    try:
        found = Path(folder.strip()).expanduser().resolve()
    except OSError as error:
        raise Problem("not_found", f"{folder} cannot be read: {error}", 404) from error
    if found.name == REPORT_NAME:
        found = found.parent
    for index, root in enumerate(settings.output_roots):
        if found.parent == root / RUNS_DIR:
            return locate(settings, index, found.name)
    raise Problem("forbidden", f"{found} is not a run under an output root of the settings.",
                  403)


# --- what waits ----------------------------------------------------------------------------

class Pictures:
    """Where the pictures are that Core last listed for each run, by request and
    name. The route for a picture is given names and answers from here, so that
    no path ever comes from a request."""

    def __init__(self) -> None:
        self._known: dict[Path, dict[tuple[str, str], Path]] = {}
        self._lock = threading.Lock()

    def remember(self, run_dir: Path, listing: dict[str, Any]) -> None:
        found: dict[tuple[str, str], Path] = {}
        for request in listing.get("requests") or []:
            for picture in request.get("pictures") or []:
                try:
                    found[(request["request_id"], picture["name"])] = Path(picture["path"])
                except (KeyError, TypeError):
                    continue
        with self._lock:
            self._known[run_dir] = found

    def find(self, run_dir: Path, request_id: str, name: str) -> Path | None:
        with self._lock:
            return self._known.get(run_dir, {}).get((request_id, name))


PICTURES = Pictures()


def reviews(settings: Settings, run_dir: Path, runner: Runner = run_core,
            pictures: Pictures = PICTURES, kind: str = "run") -> dict[str, Any]:
    """What `modularcharacter reviews` says of a run, as it says it; with
    `kind`, of a plan or an asset workspace by itself (`run_dir` is its folder)."""
    code, out, err = runner(["reviews", *target_of(kind, run_dir)], settings)
    listing = answer_of(code, out, err)
    if "requests" not in listing or "state" not in listing:
        raise Problem(str(listing.get("reason") or "bad_input"),
                      str(listing.get("message") or "The run cannot be read."), 400)
    if kind != "run" and listing.get("scope") != kind:
        # A pipeline from before reviews 1.3 would have read the folder as a run.
        raise Problem("core_outdated", "This ModularCharacter does not list a plan or a "
                      f"workspace by itself (reviews {listing.get('reviews_version')}; 1.3 "
                      "does).", 502)
    pictures.remember(run_dir, listing)
    return listing


def summary(settings: Settings, run_dir: Path, runner: Runner, pictures: Pictures
            ) -> dict[str, Any]:
    """One line of the list of runs. A run that cannot be read is listed with why."""
    entry: dict[str, Any] = {
        "run_id": run_dir.name, "state": None, "run_status": None, "stopped_at": None,
        "requests": 0, "waiting": 0, "stale": None, "problem": None,
        "stage": None, "stage_since": None, "stop_asked": False,
        "modified": datetime.fromtimestamp(_modified(run_dir), timezone.utc).isoformat(
            timespec="seconds")}
    try:
        listing = reviews(settings, run_dir, runner, pictures)
    except Problem as problem:
        return {**entry, "state": "unreadable", "problem": str(problem),
                "reason": problem.reason}
    requests = listing["requests"]
    going = listing.get("running") or {}
    return {**entry, "state": listing["state"], "run_status": listing.get("run_status"),
            "stopped_at": listing.get("stopped_at"), "stale": listing.get("stale"),
            # While it goes: the stage the marker names, and when that stage began.
            "stage": going.get("stage") if listing["state"] == "running" else None,
            "stage_since": going.get("updated_at") if listing["state"] == "running" else None,
            "stop_asked": bool(going.get("stop_request")),
            "requests": len(requests),
            "waiting": sum(1 for request in requests
                           if request.get("state") == "review_required")}


def _modified(run_dir: Path) -> float:
    for name in (MARKER_NAME, REPORT_NAME):
        try:
            return (run_dir / name).stat().st_mtime
        except OSError:
            continue
    return 0.0


def list_runs(settings: Settings, runner: Runner = run_core, pictures: Pictures = PICTURES,
              limit: int = RUNS_LISTED) -> dict[str, Any]:
    """The runs under every output root, the newest first, each with its state
    as Core gives it. At most `limit` per root are asked about; `more` counts the
    rest."""
    roots = []
    for index, root in enumerate(settings.output_roots):
        entry: dict[str, Any] = {"index": index, "path": str(root), "runs": [], "more": 0,
                                 "problem": None}
        try:
            folders = [folder for folder in (root / RUNS_DIR).iterdir()
                       if folder.is_dir() and RUN_ID.fullmatch(folder.name)
                       and folder.resolve() == folder and is_run(folder)]
        except FileNotFoundError:
            folders = []
        except OSError as error:
            folders, entry["problem"] = [], f"{root / RUNS_DIR} cannot be read: {error}"
        folders.sort(key=_modified, reverse=True)
        entry["more"] = max(0, len(folders) - limit)
        if folders[:limit]:
            with ThreadPoolExecutor(max_workers=4) as pool:
                entry["runs"] = list(pool.map(
                    lambda folder: summary(settings, folder, runner, pictures),
                    folders[:limit]))
        # What was done a step at a time and no run made: one call of Core per root.
        entry["steps"] = list_steps(settings, root, runner, limit) if settings.python else {
            "items": [], "more": 0, "problem": None, "reason": None}
        roots.append(entry)
    return {"configured": bool(settings.output_roots) and bool(settings.python),
            "settings": settings.source, "problems": list(settings.problems),
            "allow_remote": settings.allow_remote, "roots": roots}


def list_steps(settings: Settings, root: Path, runner: Runner = run_core,
               limit: int = RUNS_LISTED) -> dict[str, Any]:
    """The asset workspaces and the plans under one output root, the one changed
    last first, as `modularcharacter reviews --steps` gives them in one call.
    A pipeline that cannot say gives none, and why."""
    try:
        answer = answer_of(*runner(["reviews", "--steps", str(root)], settings))
    except Problem as problem:
        return {"items": [], "more": 0, "problem": str(problem), "reason": problem.reason}
    items = answer.get("items")
    if answer.get("scope") != "steps" or not isinstance(items, list):
        return {"items": [], "more": 0, "reason": "core_outdated",
                "problem": str(answer.get("message") or "This ModularCharacter does not list "
                               "workspaces and plans (reviews 1.3 does).")}
    items = [item for item in items if isinstance(item, dict) and item.get("kind") in KINDS
             and isinstance(item.get("id"), str) and RUN_ID.fullmatch(item["id"])]
    return {"items": items[:limit], "more": max(0, len(items) - limit), "problem": None,
            "reason": None}


def picture(settings: Settings, run_dir: Path, request_id: Any, name: Any,
            runner: Runner = run_core, pictures: Pictures = PICTURES,
            kind: str = "run") -> Path:
    """The file of a picture Core listed for a request of this run.

    Looked up by request ID and name in the listing; the path the listing gives
    is served only when it is a PNG file inside the run's `review` folder, or directly
    in the `review` folder of an asset workspace under one of the output roots: there
    lie the pictures of a conversion, which a plan or a run only refers to."""
    if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id) \
            or not isinstance(name, str) or not name:
        raise Problem("bad_input", "A picture is named by `request` and `name`.", 400)
    path = pictures.find(run_dir, request_id, name)
    if path is None:
        reviews(settings, run_dir, runner, pictures, kind)
        path = pictures.find(run_dir, request_id, name)
    if path is None:
        raise Problem("not_found", f"Request {request_id} lists no picture {name}.", 404)
    try:
        found = path.resolve()
    except OSError as error:
        raise Problem("not_found", f"The picture {name} cannot be read.", 404) from error
    folder, workspace = run_dir / PICTURES_DIR, found.parent.parent
    of_an_asset = (found.parent.name == PICTURES_DIR and ASSET_ID.fullmatch(workspace.name)
                   and workspace.parent in settings.output_roots)
    if not (folder in found.parents or of_an_asset) or found.suffix.lower() != ".png" or not found.is_file():
        raise Problem("not_found", f"The picture {name} is not in the run's review folder.",
                      404)
    return found


# --- deciding ------------------------------------------------------------------------------

def _words(value: Any, name: str, limit: int, *, needed: bool = False) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if needed:
            raise Problem("bad_input", f"`{name}` is needed.", 400)
        return None
    if not isinstance(value, str) or "\x00" in value or len(value) > limit:
        raise Problem("bad_input", f"`{name}` must be text of at most {limit} characters.",
                      400)
    return value.strip()


def decide(settings: Settings, run_dir: Path, request_id: Any, decision: Any, reviewer: Any,
           comment: Any = None, reviewed: Any = None, runner: Runner = run_core,
           pictures: Pictures = PICTURES, kind: str = "run",
           keep_pairs: Any = None) -> tuple[int, dict[str, Any]]:
    """Pass one decision to `modularcharacter decide` and give back what it said,
    with the HTTP status that goes with it: 200 recorded, 409 refused by Core
    (`stale_request`, `conflict`, `not_approvable`, `running`), 400 bad input.

    Whether the decision is allowed is not judged here. Only its form is: the
    decision is one of three, the request ID looks like one, and the pictures
    said to have been looked at are pictures Core listed for this request. The
    kind is always `human`: the panel is a person pressing a button."""
    if decision not in DECISIONS:
        raise Problem("bad_input", f"`decision` must be one of {', '.join(DECISIONS)}.", 400)
    if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
        raise Problem("bad_input", "`request_id` is not the ID of a review request.", 400)
    reviewer = _words(reviewer, "reviewer", REVIEWER_LENGTH, needed=True)
    comment = _words(comment, "comment", COMMENT_LENGTH)
    names = [] if reviewed is None else reviewed
    if not isinstance(names, list) or len(names) > PICTURES_NAMED \
            or not all(isinstance(name, str) for name in names):
        raise Problem("bad_input", "`reviewed` must be a list of picture names.", 400)
    paths = [str(picture(settings, run_dir, request_id, name, runner, pictures, kind))
             for name in dict.fromkeys(names)]
    arguments = ["decide", *target_of(kind, run_dir), request_id, f"--decision={decision}",
                 f"--reviewer={reviewer}", "--kind=human"]
    if comment is not None:
        arguments.append(f"--comment={comment}")
    if keep_pairs is not None and not isinstance(keep_pairs, bool):
        raise Problem("bad_input", "`keep_pairs` must be true or false.", 400)
    if keep_pairs:
        arguments.append("--keep-pairs")
    if paths:
        arguments += ["--reviewed", *paths]
    code, out, err = runner(arguments, settings)
    answer = answer_of(code, out, err)
    status = {"recorded": 200, "refused": 409}.get(str(answer.get("status")), 400)
    return status, answer


# --- asking a run to stop ------------------------------------------------------------------

def stop(settings: Settings, run_dir: Path, who: Any, runner: Runner = run_core
         ) -> tuple[int, dict[str, Any]]:
    """Pass a request to stop to `modularcharacter stop` and give back what it
    said, with the HTTP status that goes with it: 200 the request was recorded
    (or the run had been asked before), 409 refused by Core because no run is
    going there (`not_running`, `interrupted`, `cannot_check`, `conflict`), 400
    bad input.

    No process is ended, here or by Core: the run reads the request before its
    next stage and ends itself with the status `cancelled`. Whether a run is
    going is Core's to say; only the name is checked here. It is the reviewer's
    name of the panel, free text, recorded as who asked."""
    who = _words(who, "reviewer", REVIEWER_LENGTH, needed=True)
    code, out, err = runner(["stop", str(run_dir), f"--by={who}"], settings)
    answer = answer_of(code, out, err)
    status = {"requested": 200, "already_requested": 200, "refused": 409}.get(
        str(answer.get("status")), 400)
    return status, answer


class Tails:
    """The last lines of what a process started by a node printed, by run: for
    the panel to show beside the stages while a node's `run` or `resume` goes.
    The node keeps the lines; this only knows where they are. In memory, gone
    with the server, and never more than the node kept."""

    def __init__(self) -> None:
        self._known: dict[Path, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def follow(self, run_dir: Path, lines: Any, pid: int) -> None:
        with self._lock:
            known = self._known.get(run_dir)
            if known is None or known["lines"] is not lines:
                self._known[run_dir] = {"pid": pid, "lines": lines, "started_at": now(),
                                        "ended_at": None}

    def ended(self, lines: Any) -> None:
        with self._lock:
            for known in self._known.values():
                if known["lines"] is lines and known["ended_at"] is None:
                    known["ended_at"] = now()

    def status(self, run_dir: Path) -> dict[str, Any]:
        """`state` is `none`, `running` or `ended`; `output` the lines kept."""
        with self._lock:
            known = self._known.get(run_dir)
            if known is None:
                return {"state": "none", "pid": None, "started_at": None, "ended_at": None,
                        "output": []}
            output: list[str] = []
            for _ in range(5):          # the node's reader may add a line meanwhile
                try:
                    output = [str(line).rstrip("\r\n") for line in list(known["lines"])]
                    break
                except RuntimeError:
                    continue
            return {"state": "running" if known["ended_at"] is None else "ended",
                    "pid": known["pid"], "started_at": known["started_at"],
                    "ended_at": known["ended_at"], "output": output[-OUTPUT_LINES:]}


TAILS = Tails()


# --- going on ------------------------------------------------------------------------------

def resume_command(settings: Settings, run_dir: Path) -> list[str]:
    """`resume --json`: Core then prints, last of all, one object that says how
    it ended, which tells a run that stopped again from one that was refused."""
    return core_command(settings, ["resume", str(run_dir), "--json"])


def result_in(lines: list[str]) -> tuple[dict[str, Any] | None, list[str]]:
    """The object `resume --json` printed at the end of its output, and the
    lines before it. None when there is none: another command, an older
    pipeline, or output cut off before it."""
    for start in range(len(lines) - 1, -1, -1):
        if lines[start] != "{":
            continue
        try:
            result = json.loads("\n".join(lines[start:]))
        except ValueError:
            continue
        if isinstance(result, dict) and "result_version" in result:
            return result, lines[:start]
    return None, lines


class ResumeJobs:
    """The `resume` processes this server started, one per run at a time.

    `resume` runs Blender and can take minutes, so it is started and not waited
    for: a thread reads what it prints and keeps the last lines and the exit
    code. All of this is in memory and gone when the server stops; what the run
    did is in Core's files, and a `resume` that is still going after a restart
    is seen through its marker (`running` in the listing), not through here.
    Nothing here stops a process."""

    def __init__(self, command_of: Callable[[Settings, Path], list[str]] = resume_command
                 ) -> None:
        self._command_of = command_of
        self._jobs: dict[Path, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def start(self, settings: Settings, run_dir: Path) -> dict[str, Any]:
        """Start `resume` for a run. Refused (`running`) while the one started
        here before has not ended; a run started elsewhere is refused by Core
        itself, which then shows as exit code 1 and its sentence in the output."""
        with self._lock:
            before = self._jobs.get(run_dir)
            if before is not None and before["exit_code"] is None:
                raise Problem("running", "A resume of this run started here has not ended.",
                              409)
            command = self._command_of(settings, run_dir)
            try:
                process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                    env=core_environment(settings), cwd=settings.cwd or None, **_quiet())
            except (OSError, ValueError) as error:
                raise Problem("core_unavailable",
                              f"ModularCharacter could not be started ({command[0]}): {error}",
                              502) from error
            job = {"pid": process.pid, "started_at": now(), "ended_at": None,
                   "exit_code": None, "output": collections.deque(maxlen=OUTPUT_LINES),
                   "result": None, "thread": None}
            job["thread"] = threading.Thread(target=self._follow, args=(process, job),
                                             name=f"resume-{run_dir.name}", daemon=True)
            self._jobs[run_dir] = job
        job["thread"].start()
        return self.status(run_dir)

    def _follow(self, process: subprocess.Popen, job: dict[str, Any]) -> None:
        try:
            for line in process.stdout or ():
                with self._lock:
                    job["output"].append(line.rstrip("\r\n"))
        finally:
            code = process.wait()
            with self._lock:
                job["result"], kept = result_in(list(job["output"]))
                job["output"] = collections.deque(kept, maxlen=OUTPUT_LINES)
                job["ended_at"], job["exit_code"] = now(), code

    def status(self, run_dir: Path) -> dict[str, Any]:
        """`state` is `none` (nothing was started here), `running` or `ended`.
        The exit code is `resume`'s: 0 the run completed, 1 it stopped again or
        was refused because the run is going, 2 it could not be given again.
        `result` is what `resume --json` said of it (its `status` and `reason`
        tell the two meanings of 1 apart), or None when it said nothing."""
        with self._lock:
            job = self._jobs.get(run_dir)
            if job is None:
                return {"state": "none", "pid": None, "started_at": None, "ended_at": None,
                        "exit_code": None, "output": [], "result": None}
            return {"state": "running" if job["exit_code"] is None else "ended",
                    "pid": job["pid"], "started_at": job["started_at"],
                    "ended_at": job["ended_at"], "exit_code": job["exit_code"],
                    "output": list(job["output"]), "result": job["result"]}

    def wait(self, run_dir: Path, seconds: float = 60) -> dict[str, Any]:
        """Wait for the process started for a run to end (for tests)."""
        with self._lock:
            job = self._jobs.get(run_dir)
        if job is not None and job["thread"] is not None:
            job["thread"].join(seconds)
        return self.status(run_dir)


JOBS = ResumeJobs()


# --- the gate ------------------------------------------------------------------------------

def gate(settings: Settings, folder: Any, runner: Runner = run_core,
         pictures: Pictures = PICTURES) -> tuple[Path, dict[str, Any], list[dict[str, Any]]]:
    """Whether a run may be passed on: its folder, its listing, and the requests
    that stand in the way. It may when Core gives the run the state `approved`
    or `completed` and every request listed is approved. Nothing is approved
    here, and nothing else opens the gate."""
    run_dir = locate_folder(settings, folder)
    listing = reviews(settings, run_dir, runner, pictures)
    open_requests = [request for request in listing["requests"]
                     if request.get("state") != "approved"]
    return run_dir, listing, open_requests


def gate_passes(listing: dict[str, Any], open_requests: list[dict[str, Any]]) -> bool:
    return listing.get("state") in PASSED and not open_requests
