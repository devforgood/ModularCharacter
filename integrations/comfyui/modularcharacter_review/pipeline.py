"""What the nodes that start pipeline work need: references to assets and runs,
which files may be read, and Core's long commands as processes that can be
stopped.

A node passes no mesh to the next one. It passes a reference: a small
JSON-serialisable dict that names files on disk which Core owns.

- A source reference names one asset file under an input root of the settings,
  with its SHA-256. It is stale when the file no longer has that hash, and a
  node that is given a stale one refuses.
- A run reference names one run under an output root (root number and run ID)
  and carries a snapshot: the state Core gave it, and the hashes of its report
  and its plan as they were. Nothing here acts on the snapshot. Every function
  that takes a run reference asks Core again and gives back a new reference;
  `changed_since` tells whether the files moved on meanwhile.

Which files may be touched, and nothing else may: an input (an asset, a label
file, a configuration file) only under an input root of the settings once every
link is followed; an output only under an output root, by its number. The
arguments Core is given are built here from those and from a fixed set of
options; no text from a node is passed on as extra arguments.

Nothing here approves, and nothing exports: `run` and `resume` are Core's own
commands, which stop where a person is needed and never export an unvalidated
plan. Standard library only. No import of ComfyUI or `modularcharacter`.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from . import service
from .service import Problem
from .settings import Settings

SOURCE_KIND, RUN_KIND = "modularcharacter.source", "modularcharacter.run"
REFERENCE_VERSION = "1.0"
# Core's `IMPORT_EXTENSIONS` and `.blend` (a test holds the two together).
ASSET_EXTENSIONS = (".fbx", ".obj", ".glb", ".gltf", ".blend")
LABEL_EXTENSIONS = (".json",)
CONFIG_EXTENSIONS = (".yaml", ".yml")
# The kinds of label file `run` takes, as its options name them (`--segment-<kind>`).
LABEL_KINDS = ("labels", "shell-labels", "words")
MODES = ("objects", "materials")
# The stages of a run in Core's order, for the progress shown while one goes.
STAGES = ("materials", "extract", "segment", "convert", "plan", "assemble", "validate", "export")
INSPECTION_NAME = "inspection.json"
EXPORT_MANIFEST = "export/export.json"
SHA256 = re.compile(r"[0-9a-f]{64}")
NAME_LENGTH = 64
INSPECT_SECONDS = 900
POLL_SECONDS = 0.25
WATCH_SECONDS = 2.0
STOP_SECONDS = 10
ERROR_LINES = 200


# --- what the program that runs a node offers ----------------------------------------------

class Host:
    """What a long call asks of the program it runs in. This one is for running
    without ComfyUI: nobody interrupts, and progress goes nowhere. `__init__.py`
    puts ComfyUI's own in its place when ComfyUI is there."""

    def interrupted(self) -> bool:
        return False

    def raise_interrupted(self) -> None:
        """Raise the host's own exception for an interrupted execution, if it has
        one. Returning means it has none."""

    def progress(self, done: int, total: int) -> None:
        """`done` of `total` steps are behind."""


class Interrupted(Exception):
    """The host asked to stop; the process was ended. `run_dir` is the run that
    was going, when that was found out."""

    def __init__(self, message: str, run_dir: Path | None = None) -> None:
        super().__init__(message)
        self.run_dir = run_dir


# (command line, settings, seconds allowed, host, called with the process ID while it goes)
Long = Callable[[Sequence[str], Settings, int, Host, Callable[[int], None] | None],
                tuple[int, str, str]]


def _own_group() -> dict[str, Any]:
    """Start a process so that it and what it starts (Blender) can be ended
    together and apart from this program."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def stop_tree(process: subprocess.Popen) -> None:
    """End a process and every process it started.

    On POSIX the group is first interrupted as Ctrl-C would, so that Core
    removes its marker, and killed if it has not ended after `STOP_SECONDS`. On
    Windows there is no such signal for a process without this console: the tree
    is killed (`taskkill /T /F`), and Core's marker stays behind, which Core
    then reads as a run that was interrupted."""
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           check=False, **service._quiet())
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        for sent, waited in ((signal.SIGINT, STOP_SECONDS), (signal.SIGKILL, STOP_SECONDS)):
            try:
                os.killpg(process.pid, sent)
            except (ProcessLookupError, PermissionError):
                break
            try:
                process.wait(waited)
                break
            except subprocess.TimeoutExpired:
                continue
    if process.poll() is None:
        process.kill()
    try:
        process.wait(STOP_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def run_long(command: Sequence[str], settings: Settings, seconds: int, host: Host,
             watch: Callable[[int], None] | None = None) -> tuple[int, str, str]:
    """Run a command that may take minutes, to its end: exit code, standard
    output, and the last lines of standard error.

    While it goes the host is asked every quarter of a second whether to stop.
    If so, or after `seconds`, the process and what it started are ended
    (`stop_tree`) and `Interrupted` or `Problem("timeout")` is raised. `watch` is
    called with the process ID every two seconds, to look at how far it is."""
    try:
        process = subprocess.Popen(
            list(command), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
            env=service.core_environment(settings), cwd=settings.cwd or None, **_own_group())
    except (OSError, ValueError) as error:
        raise Problem("core_unavailable",
                      f"ModularCharacter could not be started ({command[0]}): {error}",
                      502) from error
    out: list[str] = []
    err: collections.deque[str] = collections.deque(maxlen=ERROR_LINES)
    attach = getattr(watch, "attach", None)
    if attach is not None:
        attach(err)              # so that the panel can show the lines while it goes
    readers = [threading.Thread(target=lambda: out.extend(process.stdout or ()), daemon=True),
               threading.Thread(target=lambda: err.extend(process.stderr or ()), daemon=True)]
    for reader in readers:
        reader.start()
    began = watched = time.monotonic()
    try:
        while True:
            try:
                process.wait(POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
            if host.interrupted():
                stop_tree(process)
                raise Interrupted("The execution was interrupted; the process was ended.")
            if time.monotonic() - began > seconds:
                stop_tree(process)
                raise Problem("timeout", f"ModularCharacter did not end within {seconds} "
                              "seconds; the process was ended.", 504)
            if watch is not None and time.monotonic() - watched >= WATCH_SECONDS:
                watched = time.monotonic()
                watch(process.pid)
    except BaseException:
        stop_tree(process)       # whatever stops the wait, nothing is left going
        raise
    finally:
        for reader in readers:
            reader.join(STOP_SECONDS)
    return process.returncode, "".join(out), "".join(err)


# --- which files may be read ---------------------------------------------------------------

def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def input_file(settings: Settings, given: Any, extensions: Sequence[str], what: str
               ) -> tuple[int, Path]:
    """A file a node was told to read: the number of the input root it lies
    under, and its path with every link followed.

    `given` is an absolute path, or a path from an input root (the first root
    that has it). It is taken only when the file itself, not just the name it
    was given by, lies under an input root: `..`, a link or a junction that
    leads elsewhere, and any other place are refused.

    A path that is not under an input root as written (with `..` worked out,
    no file looked at) is refused before anything is asked of the file system:
    a path in a workflow somebody else made may name another computer
    (`\\\\server\\share\\...`), and looking there would already send it this
    user's sign-in. The roots are known by their own names with links followed
    (as the settings load them), so a path through a link to a root is refused."""
    if not settings.input_roots:
        raise Problem("no_input_roots", "No input root is set (`input_roots` in the "
                      "settings); nothing is read.", 403)
    if not isinstance(given, str) or not given.strip() or "\x00" in given:
        raise Problem("bad_input", f"No {what} was given.", 400)
    wanted = Path(given.strip()).expanduser()
    candidates = [wanted] if wanted.is_absolute() else [
        root / wanted for root in settings.input_roots]
    outside = None
    for candidate in candidates:
        written = Path(os.path.normpath(candidate))
        if not any(root in written.parents for root in settings.input_roots):
            outside = outside or written
            continue
        try:
            found = written.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        for index, root in enumerate(settings.input_roots):
            if root in found.parents:
                if not found.is_file():
                    raise Problem("not_found", f"{found} is not a file.", 404)
                if found.suffix.lower() not in extensions:
                    raise Problem("unsupported_format",
                                  f"The {what} {found.name} is not one of "
                                  f"{', '.join(extensions)}.", 400)
                return index, found
        outside = found
    if outside is not None:
        raise Problem("outside_input_roots",
                      f"{outside} is not under an input root of the settings.", 403)
    raise Problem("not_found", f"The {what} {given.strip()} was not found.", 404)


# --- references ----------------------------------------------------------------------------

def source_reference(settings: Settings, given: Any) -> dict[str, Any]:
    """The reference to an asset file. Reads the file to hash it; changes nothing."""
    index, path = input_file(settings, given, ASSET_EXTENSIONS, "asset file")
    return {"kind": SOURCE_KIND, "version": REFERENCE_VERSION, "input_root": index,
            "path": path.relative_to(settings.input_roots[index]).as_posix(),
            "file_name": path.name, "sha256": sha256_of(path), "size": path.stat().st_size}


def _checked(reference: Any, kind: str, fields: dict[str, type]) -> dict[str, Any]:
    if not isinstance(reference, dict) or reference.get("kind") != kind:
        raise Problem("bad_reference", f"This is not a reference of the kind {kind}.", 400)
    if str(reference.get("version", "")).split(".")[0] != REFERENCE_VERSION.split(".")[0]:
        raise Problem("bad_reference", f"A reference of version {reference.get('version')} "
                      f"is not understood here ({REFERENCE_VERSION}).", 400)
    for name, of in fields.items():
        value = reference.get(name)
        if not isinstance(value, of) or isinstance(value, bool):
            raise Problem("bad_reference", f"The reference has no usable `{name}`.", 400)
    return reference


def source_file(settings: Settings, reference: Any) -> Path:
    """The file a source reference names, when it is still that file: under the
    same input root, with the same hash. Otherwise the reference is stale."""
    reference = _checked(reference, SOURCE_KIND, {"input_root": int, "path": str, "sha256": str})
    if not 0 <= reference["input_root"] < len(settings.input_roots) \
            or not SHA256.fullmatch(reference["sha256"]):
        raise Problem("bad_reference", "The reference names no input root of the settings.",
                      400)
    root = settings.input_roots[reference["input_root"]]
    try:
        index, path = input_file(settings, str(root / reference["path"]), ASSET_EXTENSIONS,
                                 "asset file")
    except Problem as problem:
        if problem.reason == "not_found":
            raise Problem("stale_reference", f"{reference['path']} is no longer there.",
                          409) from problem
        raise
    if index != reference["input_root"] or sha256_of(path) != reference["sha256"]:
        raise Problem("stale_reference", f"{path.name} is not the file this reference was "
                      "made of: it changed since.", 409)
    return path


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Problem("core_unavailable", f"{path} cannot be read: {error}", 502) from error


def _report(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The report of a run and the hash of its bytes; none while a first run goes."""
    path = run_dir / service.REPORT_NAME
    if not path.is_file():
        return None, None
    report = read_json(path)
    if not isinstance(report, dict):
        raise Problem("core_unavailable", f"{path} is not a run report.", 502)
    return report, sha256_of(path)


def _plan(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Where the report says the plan is and the hash it last gave it."""
    if not report or not isinstance(report.get("plan"), str):
        return None
    recorded = None
    for stage in report.get("stages") or []:
        for output in stage.get("outputs") or []:
            if output.get("path") == report["plan"] and output.get("sha256"):
                recorded = output["sha256"]
    return {"path": report["plan"], "sha256": recorded}


def run_reference(settings: Settings, index: Any, run_id: Any,
                  runner: service.Runner = service.run_core
                  ) -> tuple[dict[str, Any], dict[str, Any]]:
    """The reference to a run as it is now, and what Core lists of it.

    The state is the one `modularcharacter reviews` gives at this moment; the
    hashes are of the report and of the plan as the report records it."""
    run_dir = service.locate(settings, index, run_id)
    listing = service.reviews(settings, run_dir, runner)
    report, report_hash = _report(run_dir)
    reference = {
        "kind": RUN_KIND, "version": REFERENCE_VERSION, "output_root": int(index),
        "run_id": run_dir.name, "state": listing["state"],
        "run_status": listing.get("run_status"), "stopped_at": listing.get("stopped_at"),
        "report_sha256": report_hash, "plan": _plan(report),
        "inputs": [{"file_name": entry.get("file_name"), "sha256": entry.get("sha256")}
                   for entry in (report or {}).get("inputs") or []],
        "waiting": sum(1 for request in listing["requests"]
                       if request.get("state") == "review_required")}
    return reference, listing


def refresh(settings: Settings, reference: Any, runner: service.Runner = service.run_core
            ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A run reference as the run is now, and Core's listing. The snapshot in
    the one given is not used for anything."""
    reference = _checked(reference, RUN_KIND, {"output_root": int, "run_id": str})
    return run_reference(settings, reference["output_root"], reference["run_id"], runner)


def changed_since(reference: dict[str, Any], current: dict[str, Any]) -> bool:
    """Whether the run's report or plan is no longer what a reference recorded."""
    return (reference.get("report_sha256"), reference.get("plan")) != (
        current.get("report_sha256"), current.get("plan"))


def reference_of_folder(settings: Settings, folder: Any,
                        runner: service.Runner = service.run_core
                        ) -> tuple[dict[str, Any], dict[str, Any]]:
    """The reference to a run given as a folder under an output root."""
    run_dir = service.locate_folder(settings, folder)
    index = settings.output_roots.index(run_dir.parent.parent)
    return run_reference(settings, index, run_dir.name, runner)


# --- inspect -------------------------------------------------------------------------------

def blender_known(settings: Settings) -> bool:
    """Whether a Blender would be found by a command that is given no
    configuration file: the one of the settings, `BLENDER_BIN`, or `blender` on
    `PATH`, as Core looks for it."""
    given = settings.blender or os.environ.get("BLENDER_BIN")
    return Path(given).is_file() if given else shutil.which("blender") is not None


def _summary(report: dict[str, Any], asset_id: str) -> dict[str, Any]:
    source, scene = report.get("source") or {}, report.get("scene") or {}
    return {"asset_id": asset_id, "file_name": source.get("file_name"),
            "format": source.get("format"), "sha256": source.get("sha256"),
            "report_schema_version": report.get("schema_version"),
            "generated_at": report.get("generated_at"),
            "blender_version": (report.get("blender") or {}).get("version"),
            "scene": {key: scene.get(key) for key in (
                "unit_system", "scale_length", "object_count", "mesh_count", "armature_count",
                "material_count")},
            "image_count": len(report.get("images") or []),
            "action_count": len(report.get("actions") or []),
            "warnings": list(report.get("warnings") or [])}


def asset_info(settings: Settings, reference: Any, output_root: Any, host: Host | None = None,
               long: Long = run_long) -> dict[str, Any]:
    """What Core's `inspect` says of a source: the inspection report, where it
    is, and a summary of it.

    A report that is already in the asset's workspace and is of this very file
    is read and nothing is started: inspecting again would rewrite files of a
    workspace that approvals may rest on. Otherwise `inspect` is run, which
    starts Blender and writes the workspace `<output root>/<asset ID>`, as the
    command does. The source file is not changed either way."""
    source = source_file(settings, reference)
    root = service.root_of(settings, output_root)
    workspace = root / ("asset-" + reference["sha256"][:16])     # where Core will put it
    inspected = False
    if _inspection(workspace, reference["sha256"]) is None:
        if not blender_known(settings):
            raise Problem("blender_not_found", "Blender was not found: set `blender` in the "
                          "settings, or BLENDER_BIN, or put blender on PATH.", 503)
        command = service.core_command(settings, ["inspect", str(source),
                                                  f"--output-root={root}"])
        code, out, err = long(command, settings, INSPECT_SECONDS, host or Host(), None)
        if code != 0:
            last = (err or out).strip().splitlines()[-1:] or ["no output"]
            raise Problem("inspect_failed", f"`inspect` ended with exit code {code}: "
                          f"{last[0][:600]}", 502)
        said = [line[len("Workspace: "):].strip() for line in out.splitlines()
                if line.startswith("Workspace: ")]
        workspace, inspected = Path(said[-1]) if said else workspace, True
    try:
        found = workspace.resolve()
    except OSError as error:
        raise Problem("core_unavailable", f"{workspace} cannot be read: {error}", 502) from error
    report = _inspection(found, reference["sha256"]) if found.parent == root else None
    if report is None:
        raise Problem("core_unavailable", f"`inspect` left no report of this file in "
                      f"{workspace}.", 502)
    path = found / INSPECTION_NAME
    return {"asset_id": found.name, "workspace": str(found), "report_path": str(path),
            "report_sha256": sha256_of(path), "inspected": inspected,
            "summary": _summary(report, found.name), "report": report}


def _inspection(workspace: Path, sha256: str) -> dict[str, Any] | None:
    """The inspection report in a workspace when it is of the file with this hash."""
    try:
        report = json.loads((workspace / INSPECTION_NAME).read_text(encoding="utf-8"))
        return report if report["source"]["sha256"] == sha256 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


# --- run and resume ------------------------------------------------------------------------

def _marker_of(run_dir: Path) -> dict[str, Any] | None:
    try:
        marker = json.loads((run_dir / service.MARKER_NAME).read_text(encoding="utf-8"))
        return marker if isinstance(marker, dict) else None
    except (OSError, ValueError):
        return None


class Watch:
    """Looks at Core's marker while a run goes: which run folder it is and which
    stage it is at, and tells the host how far that is.

    For `run` the folder is not known before the run ends, so it is found as
    the run of the output root whose marker names the process started: as
    `pid`, or as `parent_pid` (marker 1.1) when the Python of the settings is a
    launcher that starts the interpreter as its child, as a virtual
    environment's is on Windows. A marker of another process is never taken
    for this run's; with a pipeline whose markers lack `parent_pid` there is
    then no progress and no run named after an interruption."""

    def __init__(self, host: Host, root: Path, run_dir: Path | None = None,
                 tails: service.Tails | None = None) -> None:
        self.host, self.root, self.run_dir = host, root, run_dir
        self.tails = service.TAILS if tails is None else tails
        self.lines: Any = None

    def attach(self, lines: Any) -> None:
        """The lines the process prints, as `run_long` keeps them."""
        self.lines = lines

    def done(self) -> None:
        if self.lines is not None:
            self.tails.ended(self.lines)

    def _ours(self, folder: Path, pid: int) -> dict[str, Any] | None:
        marker = _marker_of(folder) or {}
        return marker if pid in (marker.get("pid"), marker.get("parent_pid")) else None

    def __call__(self, pid: int) -> None:
        if self.run_dir is None:
            try:
                folders = [folder for folder in (self.root / service.RUNS_DIR).iterdir()
                           if self._ours(folder, pid)]
            except OSError:
                return
            if not folders:
                return
            self.run_dir = folders[0]
        if self.lines is not None:
            self.tails.follow(self.run_dir, self.lines, pid)
        marker = self._ours(self.run_dir, pid) or {}
        if marker.get("stage") in STAGES:
            self.host.progress(STAGES.index(marker["stage"]), len(STAGES))


def _findings(run_dir: Path, stage: Any) -> list[str]:
    report, _ = _report(run_dir)
    return [str(finding) for entry in (report or {}).get("stages") or []
            if entry.get("stage") == stage for finding in entry.get("findings") or []]


def _carried_out(settings: Settings, index: int, arguments: Sequence[str], seconds: int,
                 host: Host, watch: Watch, long: Long, runner: service.Runner
                 ) -> tuple[dict[str, Any], dict[str, Any]]:
    """Give Core a `run` or `resume` with `--json`, wait for it, and read what it
    says. A run that stopped for review or completed comes back as a reference;
    everything else is a `Problem` that says which it was: one that failed, one
    that a person asked to stop (`run_cancelled`), one that is going already."""
    try:
        code, out, err = long(service.core_command(settings, arguments), settings, seconds,
                              host, watch)
    except Interrupted as stop:
        raise Interrupted(str(stop), watch.run_dir) from stop
    finally:
        watch.done()
    result = service.answer_of(code, out, err)
    status, message = result.get("status"), str(result.get("message") or "")
    if status == "refused":
        raise Problem("running", message, 409)
    if status == "error":
        reason = result.get("reason")
        raise Problem("blender_not_found" if reason == "blender_not_found" else "bad_input",
                      message, 503 if reason == "blender_not_found" else 400)
    if status not in ("completed", "needs_review", "failed", "cancelled"):
        raise Problem("core_unavailable", "ModularCharacter did not say how the run ended "
                      "(`--json` needs a pipeline that has it).", 502)
    reference, listing = run_reference(settings, index, result.get("run_id"), runner)
    if status == "cancelled":
        # A problem and not a reference, as a failed run is: ComfyUI would answer
        # a reference from its cache, and the run would not be given again.
        asked = listing.get("stop_request") or {}
        raise Problem("run_cancelled", f"Run {reference['run_id']} was asked to stop by "
                      f"{asked.get('requested_by')} ({asked.get('requested_at')}) and ended "
                      f"before stage {result.get('stopped_at')}. Nothing failed.", 409)
    if status == "failed":
        run_dir = service.locate(settings, index, reference["run_id"])
        raise Problem("run_failed", f"Run {reference['run_id']} failed at stage "
                      f"{result.get('stopped_at')}: "
                      + " ".join(_findings(run_dir, result.get("stopped_at")))[:2000], 422)
    host.progress(len(STAGES), len(STAGES))
    return reference, listing


def _name(value: Any) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or len(value.strip()) > NAME_LENGTH \
            or any(ord(letter) < 32 for letter in value):
        raise Problem("bad_input", f"`name` must be text of at most {NAME_LENGTH} characters.",
                      400)
    return value.strip()


def start_run(settings: Settings, reference: Any, output_root: Any, *, name: Any = None,
              mode: Any = None, labels_kind: Any = None, labels_file: Any = None,
              config_file: Any = None, host: Host | None = None, long: Long = run_long,
              runner: service.Runner = service.run_core
              ) -> tuple[dict[str, Any], dict[str, Any]]:
    """Give Core's `run` for one source and wait for it: the run reference and
    Core's listing.

    The options are those `run` has and no others: a name, the extraction mode,
    one label file of one kind, a configuration file. The label and the
    configuration file must lie under an input root, like the asset; the output
    root is one of the settings, by its number, and takes the place of whatever
    the configuration file says. A run that stops for review is not an error
    here: its reference says `review_required`. A run that failed, one that is
    already going, and one that could not be given are `Problem`s."""
    host = host or Host()
    source = source_file(settings, reference)
    root = service.root_of(settings, output_root)
    arguments = ["run", str(source), "--json", f"--output-root={root}"]
    name = _name(name)
    if name is not None:
        arguments.append(f"--name={name}")
    if mode not in (None, "", *MODES):
        raise Problem("bad_input", f"`mode` must be one of {', '.join(MODES)}.", 400)
    if mode:
        arguments.append(f"--mode={mode}")
    if labels_kind not in (None, "", *LABEL_KINDS):
        raise Problem("bad_input", "The kind of the label file must be one of "
                      f"{', '.join(LABEL_KINDS)}.", 400)
    if labels_kind:
        _, labels = input_file(settings, labels_file, LABEL_EXTENSIONS, "label file")
        arguments.append(f"--segment-{labels_kind}={labels}")
    elif isinstance(labels_file, str) and labels_file.strip():
        raise Problem("bad_input", "A label file was given without saying of which kind.", 400)
    if isinstance(config_file, str) and config_file.strip():
        _, config = input_file(settings, config_file, CONFIG_EXTENSIONS, "configuration file")
        arguments.append(f"--config={config}")
    return _carried_out(settings, int(output_root), arguments, settings.run_timeout_seconds,
                        host, Watch(host, root), long, runner)


def continue_run(settings: Settings, reference: Any, host: Host | None = None,
                 long: Long = run_long, runner: service.Runner = service.run_core
                 ) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Go on with a run whose requests are all approved: Core's `resume`, waited
    for. The new reference, Core's listing, and whether anything was started.

    The state is asked of Core now; the one in the reference is not used. A run
    that is `completed` is passed on and nothing is started. Only `approved`
    starts `resume`, which is the same `run` command again and approves
    nothing; every other state is refused."""
    host = host or Host()
    current, listing = refresh(settings, reference, runner)
    if current["state"] == "completed":
        return current, listing, False
    if current["state"] != "approved":
        raise Problem("not_approved", f"Run {current['run_id']} is {current['state']}, not "
                      "approved; it is not given again from here.", 409)
    if not listing.get("resume_command"):
        raise Problem("not_resumable", "The report does not say how the run was given "
                      "(before run report 1.5); give the `run` command again.", 409)
    run_dir = service.locate(settings, current["output_root"], current["run_id"])
    after, listing = _carried_out(
        settings, current["output_root"], ["resume", str(run_dir), "--json"],
        settings.run_timeout_seconds, host,
        Watch(host, settings.output_roots[current["output_root"]], run_dir), long, runner)
    return after, listing, True


# --- what a completed run exported ---------------------------------------------------------

def export_info(settings: Settings, reference: Any, runner: service.Runner = service.run_core
                ) -> dict[str, Any]:
    """What a completed run exported, read from the manifest Core wrote.

    Nothing is exported here. The run must be `completed` as Core says now, its
    report must record an export stage that passed, and `export.json` must be
    under the output root and still have the hash the report gives it."""
    current, _ = refresh(settings, reference, runner)
    if current["state"] != "completed":
        raise Problem("not_completed", f"Run {current['run_id']} is {current['state']}, not "
                      "completed: there is no export of it to show.", 409)
    root = settings.output_roots[current["output_root"]]
    run_dir = service.locate(settings, current["output_root"], current["run_id"])
    report, _ = _report(run_dir)
    stage = next((entry for entry in (report or {}).get("stages") or []
                  if entry.get("stage") == "export"), None)
    recorded = next((output for output in (stage or {}).get("outputs") or []
                     if str(output.get("path", "")).endswith("/" + EXPORT_MANIFEST)), None)
    if stage is None or stage.get("status") != "passed" or recorded is None:
        raise Problem("not_completed", "The report records no export that passed.", 409)
    try:
        path = (root / recorded["path"]).resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise Problem("export_changed", f"{recorded['path']} is no longer there.",
                      409) from error
    if root not in path.parents or sha256_of(path) != recorded.get("sha256"):
        raise Problem("export_changed", f"{path} is not the manifest this run's report "
                      "describes: it changed since, or another export replaced it.", 409)
    manifest = read_json(path)
    folder = path.parent
    summary = {"run_id": current["run_id"], **export_summary(manifest, folder)}
    return {"reference": current, "folder": str(folder), "summary": summary,
            "validated": summary["validated"], "manifest": manifest}


def export_summary(manifest: Any, folder: Path) -> dict[str, Any]:
    """What an export manifest says, for a node to show: the name, whether the
    plan was validated, the approvals it rests on, the files, and which of them
    are not there."""
    path = folder / "export.json"
    try:
        files = [manifest["combined"]["file"], manifest["review"]["file"],
                 *(part["file"] for part in manifest.get("parts") or []),
                 *(texture["file"] for texture in manifest.get("textures") or [])]
    except (KeyError, TypeError, AttributeError) as error:
        raise Problem("core_unavailable", f"{path} is not an export manifest.", 502) from error
    return {
        "export_folder": str(folder), "manifest": str(path),
        "manifest_sha256": sha256_of(path), "name": manifest.get("name"),
        "assembly_id": manifest.get("assembly_id"), "exported_at": manifest.get("exported_at"),
        "validated": manifest.get("validated") is True,
        "validation_result": manifest.get("validation_result"),
        "experimental_override": bool(manifest.get("experimental_override")),
        "approvals_used": manifest.get("approvals_used") or [],
        "validation_approvals": manifest.get("validation_approvals") or [],
        "approved_pairs": manifest.get("approved_pairs") or [],
        "warnings": list(manifest.get("warnings") or []),
        "combined": manifest["combined"]["file"], "review": manifest["review"]["file"],
        "parts": [{"file": part.get("file"), "category": part.get("category"),
                   "mesh_name": part.get("mesh_name")} for part in manifest.get("parts") or []],
        "texture_count": len(manifest.get("textures") or []),
        "missing_files": sorted(name for name in files if not (folder / name).is_file())}


# --- reading a run: its report, and what its validation says --------------------------------

def _listed(settings: Settings, reference: Any, runner: service.Runner
            ) -> tuple[dict[str, Any], dict[str, Any]]:
    """A run as Core lists it now, for the nodes that only show. They need what
    `reviews` gives since 1.2 (the report's stages, the plan's validation)."""
    current, listing = refresh(settings, reference, runner)
    if "stages" not in listing or "validation" not in listing:
        raise Problem("core_outdated", "This ModularCharacter does not list a run's stages "
                      f"and validation (reviews {listing.get('reviews_version')}; 1.2 does).",
                      502)
    return current, listing


def report_view(settings: Settings, reference: Any, runner: service.Runner = service.run_core
                ) -> dict[str, Any]:
    """What the report of a run says, as Core's `reviews` gives it: where the run
    stands, every stage with its status, seconds and findings, and the next
    steps. Reads through Core; starts nothing and writes nothing.

    While the run is going the stages are those of the report on disk, which is
    of the run before; `running` then says so."""
    current, listing = _listed(settings, reference, runner)
    going = listing.get("running") if listing["state"] in ("running", "interrupted") else None
    view = {"run_id": current["run_id"], "state": listing["state"],
            "run_status": listing.get("run_status"), "stopped_at": listing.get("stopped_at"),
            "report": listing.get("report"), "finished_at": listing.get("finished_at"),
            "stale": listing.get("stale"), "stages": listing.get("stages"),
            "next_steps": list(listing.get("next_steps") or []),
            "stop_request": listing.get("stop_request"),
            "running": {key: going.get(key) for key in (
                "pid", "stage", "started_at", "updated_at", "alive", "stages", "stop_request")}
            if going else None}
    return {"reference": current, "view": view}


def validation_view(settings: Settings, reference: Any,
                    runner: service.Runner = service.run_core) -> dict[str, Any]:
    """What validation said of a run's assembly, check by check, as Core's
    `reviews` gives it: the status of every check, and for one that did not pass
    its findings, whether a person can approve it, the approval that stands, the
    last "no", and the names of the pictures drawn for it. Reads through Core;
    judges nothing. `result` is None when there is no validation to show (the
    run did not come that far, is going, or its report is stale)."""
    current, listing = _listed(settings, reference, runner)
    validation = listing.get("validation")
    view = {"run_id": current["run_id"], "state": listing["state"],
            "stale": listing.get("stale"),
            "result": (validation or {}).get("result"), "checks": checks_of(listing)}
    return {"reference": current, "view": view}


def checks_of(listing: dict[str, Any]) -> list[dict[str, Any]]:
    """The checks of a validation as Core lists them, of a run or of a plan by
    itself: the result of each, and for one that did not pass its request."""
    validation = listing.get("validation")
    requests = {request.get("check"): request for request in listing["requests"]
                if request.get("subject") == "validation"}
    checks = []
    for check, result in sorted(((validation or {}).get("checks") or {}).items()):
        request = requests.get(check) or {}
        approval = request.get("approval")
        checks.append({
            "check": check, "result": result, "state": request.get("state"),
            "findings": list(request.get("findings") or []),
            "approvable": request.get("approvable"), "refusal": request.get("refusal"),
            "pictures_required": bool(request.get("pictures_required")),
            "approval": {key: approval.get(key) for key in (
                "approval_id", "reviewer", "kind", "approved_at", "note")} if approval else None,
            "held_back": request.get("held_back"),
            "pictures": [picture.get("name") for picture in request.get("pictures") or []],
            "request_id": request.get("request_id")})
    return checks
