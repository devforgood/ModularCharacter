"""The marker of a run that is going (`running.json`)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from modularcharacter.core import running

RUN = "run-0123456789abcdef"
WHEN = "2026-12-24T03:00:00+00:00"


def gone_pid() -> int:
    """The ID of a process that has ended."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


def left_marker(folder: Path, pid: int, **changes) -> Path:
    """A marker as a run of process `pid` on this host would have left it."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / running.MARKER_NAME
    path.write_text(json.dumps({
        "marker_version": "1.0", "run_id": RUN, "command": "run", "pid": pid,
        "host": socket.gethostname(), "started_at": WHEN, "stage": "assemble",
        "updated_at": WHEN, "tool": {"name": "modularcharacter", "version": "0.1.0"},
        **changes}), encoding="utf-8")
    return path


def test_a_process_is_looked_up_without_touching_it() -> None:
    assert running.pid_alive(os.getpid())
    assert not running.pid_alive(gone_pid())
    for nothing in (0, -1, True, None, "12"):
        assert not running.pid_alive(nothing)       # type: ignore[arg-type]
    assert running.pid_alive(os.getpid())           # and this process is still here


def test_a_marker_is_there_while_the_run_works_and_gone_after(tmp_path: Path) -> None:
    folder = tmp_path / "runs" / RUN
    assert running.look(folder) is None
    marker = running.take(folder, RUN, WHEN, "0.1.0")
    assert marker.interrupted is None
    seen = running.look(folder)
    assert seen["alive"] is True and seen["pid"] == os.getpid() and seen["run_id"] == RUN
    assert seen["host"] == socket.gethostname() and seen["stage"] is None
    assert seen["marker"] == str(folder / "running.json") and seen["problem"] is None
    marker.stage("extract", "2026-12-24T03:00:05+00:00")
    seen = running.look(folder)
    assert seen["stage"] == "extract" and seen["updated_at"].endswith("03:00:05+00:00")
    assert seen["started_at"] == WHEN
    marker.release()
    assert running.look(folder) is None
    # The folder was made for the marker and nothing else came into it.
    assert not folder.exists()


def test_a_folder_with_something_in_it_stays(tmp_path: Path) -> None:
    marker = running.take(tmp_path / RUN, RUN, WHEN, "0.1.0")
    (tmp_path / RUN / "run-report.json").write_text("{}", encoding="utf-8")
    marker.release()
    assert [path.name for path in (tmp_path / RUN).iterdir()] == ["run-report.json"]


def test_a_run_that_is_going_is_not_started_again(tmp_path: Path) -> None:
    first = running.take(tmp_path, RUN, WHEN, "0.1.0")
    first.stage("validate", WHEN)
    before = (tmp_path / "running.json").read_bytes()
    with pytest.raises(running.RunInProgress, match="This run is going") as refused:
        running.take(tmp_path, RUN, "2026-12-24T04:00:00+00:00", "0.1.0")
    assert str(tmp_path / "running.json") in str(refused.value)
    assert "validate" in str(refused.value) and refused.value.sighting["alive"] is True
    assert (tmp_path / "running.json").read_bytes() == before
    assert not (tmp_path / ".running.json.lock").exists()
    first.release()
    running.take(tmp_path, RUN, WHEN, "0.1.0").release()


def test_a_marker_whose_process_is_gone_is_an_interrupted_run_and_is_replaced(
    tmp_path: Path
) -> None:
    dead = gone_pid()
    left_marker(tmp_path, dead)
    seen = running.look(tmp_path)
    assert seen["alive"] is False and seen["stage"] == "assemble"
    marker = running.take(tmp_path, RUN, "2026-12-24T04:00:00+00:00", "0.1.0", "resume")
    assert marker.interrupted["pid"] == dead and marker.interrupted["stage"] == "assemble"
    now = json.loads((tmp_path / "running.json").read_text(encoding="utf-8"))
    assert now["pid"] == os.getpid() and now["command"] == "resume" and now["stage"] is None
    # Who started this process is noted too (marker 1.1), for a program that starts a run.
    assert now["parent_pid"] == os.getppid() and now["marker_version"] == "1.1"
    marker.release()
    assert not (tmp_path / "running.json").exists()


def test_a_marker_that_cannot_be_checked_is_not_guessed_at(tmp_path: Path) -> None:
    path = left_marker(tmp_path, gone_pid(), host="another-machine")
    seen = running.look(tmp_path)
    assert seen["alive"] is None and "another host (another-machine)" in seen["problem"]
    with pytest.raises(running.RunInProgress, match="delete the marker"):
        running.take(tmp_path, RUN, WHEN, "0.1.0")
    for content in ("", "{", "[]", '{"pid": "7", "host": "x"}', '{"host": "x"}'):
        path.write_text(content, encoding="utf-8")
        seen = running.look(tmp_path)
        assert seen["alive"] is None and "not a marker" in seen["problem"]
        with pytest.raises(running.RunInProgress, match="delete the marker"):
            running.take(tmp_path, RUN, WHEN, "0.1.0")
        assert path.read_text(encoding="utf-8") == content


def test_two_runs_do_not_both_replace_a_marker_that_was_left(tmp_path: Path) -> None:
    path = left_marker(tmp_path, gone_pid())
    lock = tmp_path / ".running.json.lock"
    lock.write_text("", encoding="utf-8")      # the other run is looking at it right now
    with pytest.raises(running.RunInProgress, match="is starting"):
        running.take(tmp_path, RUN, WHEN, "0.1.0")
    assert lock.is_file() and json.loads(path.read_text(encoding="utf-8"))["stage"] == "assemble"


def test_a_run_removes_only_its_own_marker(tmp_path: Path) -> None:
    marker = running.take(tmp_path, RUN, WHEN, "0.1.0")
    # Somebody deleted it, and another run took its place.
    other = left_marker(tmp_path, os.getpid(), started_at="2026-12-24T05:00:00+00:00")
    marker.stage("export", WHEN)
    marker.release()
    assert json.loads(other.read_text(encoding="utf-8"))["stage"] == "assemble"
    assert [entry.name for entry in tmp_path.iterdir()] == ["running.json"]
