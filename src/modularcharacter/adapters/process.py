"""Run a program a stage needs to its end, and never leave it behind.

A stage that is killed (Task Manager, a crash) does not get to end the Blender it
started. That Blender would go on writing into the workspace while the next run
works in it. The system is therefore asked to end the program with this process:
a job object on Windows, the parent-death signal on Linux. Elsewhere, and where
the system refuses, a program can outlive a stage that was killed.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter.adapters.process_log import write_log


class ProgramTimeout(subprocess.TimeoutExpired):
    """The program was ended for taking too long. `kept` names its log, if it has one."""

    kept = ""


def run_program(command: Sequence[str], name: str, timeout_seconds: float, *,
                log_path: Path | None = None, redact: Sequence[tuple[Path, str]] = (),
                env: Mapping[str, str] | None = None
                ) -> tuple[subprocess.CompletedProcess[str], str]:
    """Run `command` and return how it ended and the sentence that names its log.

    With `log_path`, everything it printed is written there, also when it failed or
    was ended for taking too long (`ProgramTimeout`). Its output is read as UTF-8."""
    if log_path is not None:
        log_path.unlink(missing_ok=True)  # an earlier log does not describe this run
    with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            encoding="utf-8", errors="replace", env=env, **_dies_with_us()) as process:
        _bind(process)
        try:
            output, errors = process.communicate(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            process.kill()
            output, errors = process.communicate()
            late = ProgramTimeout(list(command), timeout_seconds, output, errors)
            if log_path is not None:
                late.kept = write_log(log_path, name, f"ended after {timeout_seconds} seconds",
                                      output, errors, redact)
            raise late from None
        except BaseException:             # Ctrl-C
            process.kill()
            raise
    kept = "" if log_path is None else write_log(
        log_path, name, f"exit code {process.returncode}", output, errors, redact)
    return subprocess.CompletedProcess(list(command), process.returncode, output, errors), kept


# --- ended with this process ---------------------------------------------------------------

_job: int | None = None     # held open as long as this process lives


def _dies_with_us() -> dict[str, Any]:
    """What to start the program with on Linux; nothing elsewhere."""
    if not sys.platform.startswith("linux"):
        return {}
    import ctypes

    prctl: Callable[..., int] = ctypes.CDLL(None, use_errno=True).prctl
    parent = os.getpid()

    def ask() -> None:
        prctl(1, signal.SIGKILL)           # PR_SET_PDEATHSIG
        if os.getppid() != parent:         # it ended before it could be asked for
            os._exit(1)

    return {"preexec_fn": ask}


def _bind(process: subprocess.Popen) -> bool:
    """Put the program into this process's job on Windows, which ends what is in it when
    its last handle closes, however this process ends. Whether that was done."""
    global _job
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                                 ctypes.c_void_p, wintypes.DWORD)
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    if _job is None:
        class Limits(ctypes.Structure):    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("minimum_set", ctypes.c_size_t),
                        ("maximum_set", ctypes.c_size_t), ("processes", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD), ("io", ctypes.c_uint64 * 6),
                        ("memory", ctypes.c_size_t * 4)]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return False
        limits = Limits(flags=0x2000)      # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(limits),
                                                ctypes.sizeof(limits)):
            kernel32.CloseHandle(job)
            return False
        _job = job
    return bool(kernel32.AssignProcessToJobObject(_job, int(process._handle)))  # noqa: SLF001
