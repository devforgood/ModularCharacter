"""The marker of a run that is going: `running.json` in the run's folder.

A run writes it before its first stage, says in it which stage it is at, and
removes it when it ends, however it ends. While it is there and the process
that wrote it lives, a second run of the same ID is refused, and nothing is
decided about files that may be about to change.

What the marker can tell, and what it cannot:

- It names a process by its ID and the host's name. On the same host the
  process is looked up; one that is gone left the marker behind (it was killed,
  it crashed, the machine went down), and the run is then called interrupted.
  A marker cannot tell why.
- A process ID is given out again by the system. A marker whose process is gone
  and whose number another program got looks alive; it is then refused, never
  guessed at, and the message says which file to delete.
- A marker of another host is not judged at all: nothing here can look at that
  host's processes.

A run can be asked to stop: `stop-request.json` beside the marker, written by
`request_stop` and read by the run before each stage begins. The request names
the marker it is for (process, host, start time), so that one left behind can
never stop another run: a request is only written for a run whose process lives
on this host, a run consumes the request that is its own and removes one that
is not. Nothing here ends a process: the run ends itself between two stages.

Standard library only.
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from modularcharacter.core.jsonfile import write_json

MARKER_NAME = "running.json"
# 1.1 added `parent_pid`: the process that started this one. A program that starts
# a run through a launcher (a virtual environment's `python.exe` on Windows starts
# the interpreter as a child) knows that number and not `pid`, and finds its run by it.
# 1.2 added `stages`: every stage of this run in order with where it stands
# (`skipped`, `pending`, `running`, or the status it ended with), as of `updated_at`.
# 1.3 added `given`: what the run was given, as its report will say it, so that a run
# that was killed before it wrote a report can be given again from its marker.
MARKER_VERSION = "1.3"
STOP_NAME = "stop-request.json"
STOP_VERSION = "1.0"
# What a stop request copies from the marker it is for.
BOUND_BY = ("pid", "host", "started_at")
# Attempts to replace or remove the marker while a reader holds it open (Windows).
ATTEMPTS, PAUSE_SECONDS = 20, 0.05


class NotStoppable(Exception):
    """A stop was asked of a run that is not going, or cannot be known to be.
    `reason` is one word for a program."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class RunInProgress(Exception):
    """The run is going in another process, or a marker says so and cannot be checked."""

    def __init__(self, message: str, sighting: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.sighting = sighting


def pid_alive(pid: int) -> bool:
    """Whether a process with this ID exists on this machine now.

    Sends nothing to the process. On Windows `os.kill(pid, 0)` would end it, so
    the process is opened for a query instead."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5             # access denied: it is there
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True                                 # it is there; not known to have ended
            return code.value == 259                        # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                                         # somebody else's process
    except OSError:
        return False
    return True


def look(folder: Path) -> dict[str, Any] | None:
    """What the marker in a run's folder says, or None when there is none.

    `alive` is True when its process lives on this host, False when it is gone,
    and None when that cannot be known (another host, or a marker that cannot
    be read); `problem` then says why. Nothing is written or removed."""
    path = Path(folder) / MARKER_NAME
    seen: dict[str, Any] = {"marker": str(path), "run_id": None, "pid": None, "host": None,
                            "started_at": None, "stage": None, "updated_at": None,
                            "stages": None, "stop_request": None,
                            "alive": None, "problem": None}
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        return {**seen, "problem": f"The marker cannot be read: {error}"}
    try:
        data = json.loads(content.decode("utf-8"))
        pid, host = data["pid"], data["host"]
        if not isinstance(pid, int) or isinstance(pid, bool) or not isinstance(host, str):
            raise TypeError("pid or host")
    except (ValueError, KeyError, TypeError):
        return {**seen, "problem": "The marker is empty or not a marker: a run may be just "
                                   "starting, or one was stopped while it wrote the file."}
    seen.update({key: data.get(key) for key in ("run_id", "started_at", "stage", "updated_at")},
                pid=pid, host=host)
    if isinstance(data.get("stages"), list):
        seen["stages"] = data["stages"]
    seen["stop_request"] = stop_request_for(Path(folder), seen)
    if host != socket.gethostname():
        return {**seen, "problem": f"The marker was written on another host ({host}); whether "
                                   "its process lives cannot be known from here."}
    return {**seen, "alive": pid_alive(pid)}


def given_to(folder: Path) -> dict[str, Any] | None:
    """What the run was given whose marker lies in a folder though its process is gone:
    the entries of its report that say so, with its `run_id`. None when there is no
    such marker, or it does not say (before 1.3, or a program started the run)."""
    seen = look(folder)
    if seen is None or seen["alive"] is not False:
        return None
    try:
        data = json.loads((Path(folder) / MARKER_NAME).read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    given = data.get("given")
    return {**given, "run_id": seen["run_id"]} if isinstance(given, dict) else None


def refusal(seen: dict[str, Any]) -> str:
    """The sentence for a marker that stands in the way."""
    if seen["alive"]:
        return (f"This run is going: process {seen['pid']} on this host, since "
                f"{seen['started_at']}, at stage {seen['stage'] or '(none yet)'} "
                f"({seen['marker']}). Wait for it to end. If that process is not a run (the "
                "number can have gone to another program after a crash), delete the marker.")
    return (f"{seen['problem']} The run is taken to be going ({seen['marker']}). When you "
            "are sure that no run of these inputs is going anywhere, delete the marker.")


@contextlib.contextmanager
def _locked(path: Path, held: Exception | None = None) -> Iterator[None]:
    """Hold `.<name>.lock` beside the marker while it is looked at and taken, so
    that two runs that both find a left-behind marker do not both replace it.
    `held` is raised in place of `RunInProgress` when another holds the lock."""
    lock = path.with_name(f".{path.name}.lock")
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise held or RunInProgress(
            f"Another run of the same inputs is starting ({lock}). Try again; when no "
            "command is running, a stopped one left the lock behind and it can be "
            "deleted.") from None
    try:
        os.close(handle)
        yield
    finally:
        lock.unlink(missing_ok=True)


def _insist(action) -> bool:
    """Do something to the marker that Windows refuses while a reader has it open."""
    for attempt in range(ATTEMPTS):
        try:
            action()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            if attempt + 1 < ATTEMPTS:
                time.sleep(PAUSE_SECONDS)
    return False


class Marker:
    """The marker this process holds. `interrupted` is what an earlier marker said
    whose process was gone and which this one replaced, or None."""

    def __init__(self, path: Path, content: dict[str, Any],
                 interrupted: dict[str, Any] | None, made_folder: bool) -> None:
        self.path, self.content, self.interrupted = path, content, interrupted
        self._made_folder = made_folder

    def _mine(self) -> bool:
        try:
            there = json.loads(self.path.read_bytes().decode("utf-8"))
            return all(there.get(key) == self.content[key]
                       for key in ("pid", "host", "started_at"))
        except (OSError, ValueError, AttributeError):
            return False

    def stage(self, name: str, at: str, stages: list[dict[str, Any]] | None = None) -> None:
        """Say which stage the run is at, and where every stage stands (`stages`).
        The marker is for people and programs to read; a run does not fail
        because it could not be rewritten."""
        self.content = {**self.content, "stage": name, "updated_at": at,
                        "stages": stages if stages is not None else self.content["stages"]}
        text = json.dumps(self.content, indent=2, ensure_ascii=False) + "\n"
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            if not self._mine() or not _insist(lambda: os.replace(temporary, self.path)):
                temporary.unlink(missing_ok=True)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)

    def stop_request(self) -> dict[str, Any] | None:
        """The request to stop this very run, or None. One for another marker
        (an earlier run of the same inputs) is not this run's."""
        return stop_request_for(self.path.parent, self.content)

    def consume_stop_request(self) -> dict[str, Any] | None:
        """Take the request to stop this run out of its folder; what it said."""
        asked = self.stop_request()
        if asked is not None:
            _insist((self.path.parent / STOP_NAME).unlink)
        return asked

    def clear_stale_stop_request(self) -> bool:
        """Remove a stop request that is not for this run: it was asked of a run
        that has ended since, and must not stop this one. Whether one was there."""
        path = self.path.parent / STOP_NAME
        if not path.is_file() or self.stop_request() is not None:
            return False
        _insist(path.unlink)
        return True

    def release(self) -> None:
        """Remove the marker if it is still this process's, and with it a request
        to stop this run that came too late to be read. A folder made for the
        marker and left empty goes with it."""
        if self._mine():
            self.consume_stop_request()
            _insist(self.path.unlink)
        if self._made_folder:
            with contextlib.suppress(OSError):
                self.path.parent.rmdir()


def take(folder: Path, run_id: str, started_at: str, tool_version: str,
         command: str = "run", given: dict[str, Any] | None = None) -> Marker:
    """Write the marker of a run that starts now, or raise RunInProgress.

    The file is created so that only one process can create it. A marker that is
    there and whose process lives, or cannot be looked up, is left alone. One
    whose process is gone is replaced, and returned as `interrupted`. `given` is what
    the run was given; only `given_to` reads it."""
    folder = Path(folder)
    made_folder = not folder.is_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MARKER_NAME
    content = {"marker_version": MARKER_VERSION, "run_id": run_id, "command": command,
               "pid": os.getpid(), "parent_pid": os.getppid(),
               "host": socket.gethostname(), "started_at": started_at,
               "stage": None, "updated_at": started_at, "stages": None, "given": given,
               "tool": {"name": "modularcharacter", "version": tool_version}}
    try:
        with _locked(path):
            seen = look(folder)
            if seen is not None:
                if seen["alive"] is not False:
                    raise RunInProgress(refusal(seen), seen)
                if not _insist(path.unlink) and path.exists():
                    raise RunInProgress(f"The marker a stopped run left ({path}) cannot be "
                                        "removed.", seen)
            try:
                handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                raise RunInProgress(f"Another run of the same inputs just started ({path}).",
                                    look(folder)) from None
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(content, indent=2, ensure_ascii=False) + "\n")
    except BaseException:
        if made_folder:
            with contextlib.suppress(OSError):
                folder.rmdir()
        raise
    return Marker(path, content, seen, made_folder)


# --- asking a run to stop ------------------------------------------------------------------

def read_stop_request(folder: Path) -> dict[str, Any] | None:
    """The stop request in a run's folder as it is written, or None when there is
    none or it cannot be read as one."""
    try:
        data = json.loads((Path(folder) / STOP_NAME).read_bytes().decode("utf-8"))
        bound = data["marker"]
        if not isinstance(data["requested_by"], str) or not isinstance(bound, dict):
            raise TypeError("requested_by or marker")
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return data


def stop_request_for(folder: Path, marker: dict[str, Any]) -> dict[str, Any] | None:
    """The stop request in a folder when it is for the run this marker is of:
    who asked, when, and with what note. None otherwise."""
    data = read_stop_request(folder)
    if data is None or any(marker.get(key) is None or data["marker"].get(key) != marker.get(key)
                           for key in BOUND_BY):
        return None
    return {"requested_by": data["requested_by"], "requested_at": data.get("requested_at"),
            "note": data.get("note")}


def request_stop(folder: Path, requested_by: str, at: str, tool_version: str,
                 note: str | None = None) -> tuple[dict[str, Any], bool]:
    """Ask the run that is going in `folder` to stop before its next stage.

    Returns what the request says and whether it was written now (False: the
    same run was asked before, and that request stands). Raises `NotStoppable`
    when no run is going there (`not_running`), when its process is gone
    (`interrupted`), or when the marker cannot be checked from here
    (`cannot_check`): a request is never left for a run that is not known to be
    going. The request names the marker's process, host and start time, and is
    for no other run. It stops nothing by itself: the run reads it between two
    stages, so the stage that is being worked on is finished first."""
    folder = Path(folder)
    requested_by = requested_by.strip() if isinstance(requested_by, str) else ""
    if not requested_by:
        raise ValueError("A stop request names who asked.")
    note = note.strip() if isinstance(note, str) and note.strip() else None
    seen = look(folder)
    if seen is None:
        raise NotStoppable("not_running", f"No run is going in {folder}: there is nothing to "
                           "stop. Nothing was written.")
    if seen["alive"] is False:
        raise NotStoppable("interrupted", "The process of this run is gone and its marker "
                           f"was left behind ({seen['marker']}): there is nothing to stop. "
                           "Nothing was written.")
    if seen["alive"] is None:
        raise NotStoppable("cannot_check", f"{seen['problem']} A run that cannot be seen to "
                           "be going is not asked to stop from here. Nothing was written.")
    path = folder / STOP_NAME
    busy = NotStoppable("conflict", f"Somebody else is asking this run to stop right now "
                        f"(.{STOP_NAME}.lock in {folder}). Try again; when no command is "
                        "running, a stopped one left the lock behind and it can be deleted.")
    with _locked(path, busy):
        before = stop_request_for(folder, seen)
        if before is not None:
            return before, False
        content = {"stop_request_version": STOP_VERSION, "run_id": seen["run_id"],
                   "requested_by": requested_by, "requested_at": at, "note": note,
                   "marker": {key: seen[key] for key in BOUND_BY},
                   "tool": {"name": "modularcharacter", "version": tool_version}}
        # Whole or not at all; tried again while a reader holds the file (Windows).
        if not _insist(lambda: write_json(path, content)):
            raise OSError(f"{path} could not be written.")
        # The run may have ended while this was written. Its marker is then gone
        # or another run's, and the request must not lie there for that one.
        after = look(folder)
        if after is None or any(after.get(key) != seen[key] for key in BOUND_BY):
            if stop_request_for(folder, seen) is not None:
                _insist(path.unlink)
            raise NotStoppable("not_running", "The run ended before it could be asked to "
                               "stop. Nothing was left behind.")
    return stop_request_for(folder, seen) or {
        "requested_by": requested_by, "requested_at": at, "note": note}, True
