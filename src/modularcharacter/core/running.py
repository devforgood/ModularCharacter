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

MARKER_NAME = "running.json"
# 1.1 added `parent_pid`: the process that started this one. A program that starts
# a run through a launcher (a virtual environment's `python.exe` on Windows starts
# the interpreter as a child) knows that number and not `pid`, and finds its run by it.
MARKER_VERSION = "1.1"
# Attempts to replace or remove the marker while a reader holds it open (Windows).
ATTEMPTS, PAUSE_SECONDS = 20, 0.05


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
    if host != socket.gethostname():
        return {**seen, "problem": f"The marker was written on another host ({host}); whether "
                                   "its process lives cannot be known from here."}
    return {**seen, "alive": pid_alive(pid)}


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
def _locked(path: Path) -> Iterator[None]:
    """Hold `.<name>.lock` beside the marker while it is looked at and taken, so
    that two runs that both find a left-behind marker do not both replace it."""
    lock = path.with_name(f".{path.name}.lock")
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise RunInProgress(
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

    def stage(self, name: str, at: str) -> None:
        """Say which stage the run is at. The marker is for people and programs to
        read; a run does not fail because it could not be rewritten."""
        self.content = {**self.content, "stage": name, "updated_at": at}
        text = json.dumps(self.content, indent=2, ensure_ascii=False) + "\n"
        temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
        try:
            temporary.write_text(text, encoding="utf-8")
            if not self._mine() or not _insist(lambda: os.replace(temporary, self.path)):
                temporary.unlink(missing_ok=True)
        except OSError:
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)

    def release(self) -> None:
        """Remove the marker if it is still this process's. A folder made for it
        and left empty goes with it."""
        if self._mine():
            _insist(self.path.unlink)
        if self._made_folder:
            with contextlib.suppress(OSError):
                self.path.parent.rmdir()


def take(folder: Path, run_id: str, started_at: str, tool_version: str,
         command: str = "run") -> Marker:
    """Write the marker of a run that starts now, or raise RunInProgress.

    The file is created so that only one process can create it. A marker that is
    there and whose process lives, or cannot be looked up, is left alone. One
    whose process is gone is replaced, and returned as `interrupted`."""
    folder = Path(folder)
    made_folder = not folder.is_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / MARKER_NAME
    content = {"marker_version": MARKER_VERSION, "run_id": run_id, "command": command,
               "pid": os.getpid(), "parent_pid": os.getppid(),
               "host": socket.gethostname(), "started_at": started_at,
               "stage": None, "updated_at": started_at,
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
