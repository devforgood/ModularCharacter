"""The marker of a run that is going (`running.json`)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import sys
from pathlib import Path

import pytest

from modularcharacter.core import running
from modularcharacter.core.jsonfile import hold_lock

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
    assert seen["stages"] is None and seen["stop_request"] is None
    marker.stage("extract", "2026-12-24T03:00:05+00:00")
    seen = running.look(folder)
    assert seen["stage"] == "extract" and seen["updated_at"].endswith("03:00:05+00:00")
    assert seen["started_at"] == WHEN and seen["stages"] is None
    # Marker 1.2: where every stage stands, as the run says when a stage begins.
    standing = [{"stage": "extract", "status": "passed", "seconds": 1.5},
                {"stage": "plan", "status": "running", "seconds": None},
                {"stage": "assemble", "status": "pending", "seconds": None}]
    marker.stage("plan", "2026-12-24T03:00:07+00:00", standing)
    assert running.look(folder)["stages"] == standing
    marker.stage("assemble", "2026-12-24T03:00:09+00:00")      # not said again: kept
    assert running.look(folder)["stages"] == standing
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
    assert now["parent_pid"] == os.getppid() and now["marker_version"] == "1.3"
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
    with hold_lock(path):                      # the other run is looking at it right now
        with pytest.raises(running.RunInProgress, match="is starting"):
            running.take(tmp_path, RUN, WHEN, "0.1.0")
        assert lock.is_file()
        assert json.loads(path.read_text(encoding="utf-8"))["stage"] == "assemble"
    # One killed at that moment leaves the file. Nobody holds it, and the run starts.
    lock.write_text("", encoding="utf-8")
    running.take(tmp_path, RUN, WHEN, "0.1.0").release()
    assert not lock.exists()


def test_a_run_removes_only_its_own_marker(tmp_path: Path) -> None:
    marker = running.take(tmp_path, RUN, WHEN, "0.1.0")
    # Somebody deleted it, and another run took its place.
    other = left_marker(tmp_path, os.getpid(), started_at="2026-12-24T05:00:00+00:00")
    marker.stage("export", WHEN)
    marker.release()
    assert json.loads(other.read_text(encoding="utf-8"))["stage"] == "assemble"
    assert [entry.name for entry in tmp_path.iterdir()] == ["running.json"]


# --- asking a run to stop ------------------------------------------------------------------

def test_a_run_that_is_going_is_asked_to_stop_and_takes_the_request(tmp_path: Path) -> None:
    marker = running.take(tmp_path, RUN, WHEN, "0.1.0")
    assert marker.stop_request() is None and marker.consume_stop_request() is None
    asked, written = running.request_stop(tmp_path, " Kim ", "2026-12-24T03:01:00+00:00",
                                          "0.1.0", " the wrong labels ")
    assert written and asked == {"requested_by": "Kim", "note": "the wrong labels",
                                 "requested_at": "2026-12-24T03:01:00+00:00"}
    document = json.loads((tmp_path / "stop-request.json").read_text(encoding="utf-8"))
    assert document["stop_request_version"] == "1.0" and document["run_id"] == RUN
    # It names the run it is for: this process, this host, this start.
    assert document["marker"] == {"pid": os.getpid(), "host": socket.gethostname(),
                                  "started_at": WHEN}
    assert not (tmp_path / ".stop-request.json.lock").exists()
    assert running.look(tmp_path)["stop_request"] == asked
    # Asked again, the first request stands and nothing is written.
    before = (tmp_path / "stop-request.json").read_bytes()
    again, written = running.request_stop(tmp_path, "Lee", "2026-12-24T03:02:00+00:00", "0.1.0")
    assert not written and again == asked
    assert (tmp_path / "stop-request.json").read_bytes() == before
    # The run takes it, once.
    assert marker.stop_request() == asked and marker.consume_stop_request() == asked
    assert not (tmp_path / "stop-request.json").exists()
    assert marker.consume_stop_request() is None and running.look(tmp_path)["stop_request"] is None
    marker.release()
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


def test_a_run_that_is_not_going_is_not_asked_to_stop(tmp_path: Path) -> None:
    def refused(reason: str, fragment: str) -> None:
        with pytest.raises(running.NotStoppable, match=fragment) as error:
            running.request_stop(tmp_path, "Kim", WHEN, "0.1.0")
        assert error.value.reason == reason
        assert not (tmp_path / "stop-request.json").exists()
        assert not (tmp_path / ".stop-request.json.lock").exists()

    refused("not_running", "No run is going")                 # no marker at all
    left_marker(tmp_path, gone_pid())
    refused("interrupted", "process of this run is gone")     # a marker that was left
    left_marker(tmp_path, os.getpid(), host="another-machine")
    refused("cannot_check", "another host")
    (tmp_path / "running.json").write_text("{", encoding="utf-8")
    refused("cannot_check", "not a marker")
    left_marker(tmp_path, os.getpid())
    with pytest.raises(ValueError, match="who asked"):
        running.request_stop(tmp_path, "  ", WHEN, "0.1.0")
    # Two at once: the second does not go past the first one's lock.
    lock = tmp_path / ".stop-request.json.lock"
    with hold_lock(tmp_path / "stop-request.json"):
        with pytest.raises(running.NotStoppable, match="right now") as error:
            running.request_stop(tmp_path, "Kim", WHEN, "0.1.0")
        assert error.value.reason == "conflict" and lock.is_file()
        assert not (tmp_path / "stop-request.json").exists()
    # A lock file whose holder is gone stops nobody.
    lock.write_text("", encoding="utf-8")
    assert running.request_stop(tmp_path, "Kim", WHEN, "0.1.0")[1] and not lock.exists()


def test_a_request_for_an_earlier_run_does_not_stop_the_next_one(tmp_path: Path) -> None:
    first = running.take(tmp_path, RUN, WHEN, "0.1.0")
    running.request_stop(tmp_path, "Kim", WHEN, "0.1.0")
    # The run is killed before it reads the request: marker and request stay.
    (tmp_path / "running.json").write_text(json.dumps(
        {**first.content, "pid": gone_pid()}), encoding="utf-8")
    seen = running.look(tmp_path)
    assert seen["alive"] is False and seen["stop_request"] is None      # not that process's
    with pytest.raises(running.NotStoppable):
        running.request_stop(tmp_path, "Lee", WHEN, "0.1.0")
    # The next run of the same inputs, in the same process, a moment later.
    second = running.take(tmp_path, RUN, "2026-12-24T04:00:00+00:00", "0.1.0", "resume")
    assert second.interrupted is not None
    assert (tmp_path / "stop-request.json").is_file()
    assert second.stop_request() is None and second.consume_stop_request() is None
    assert second.clear_stale_stop_request() is True
    assert not (tmp_path / "stop-request.json").exists()
    assert second.clear_stale_stop_request() is False
    # A request for this run is not taken for a stale one.
    asked, _ = running.request_stop(tmp_path, "Lee", WHEN, "0.1.0")
    assert second.clear_stale_stop_request() is False and second.stop_request() == asked
    # One that cannot be read is nobody's, and goes the same way.
    (tmp_path / "stop-request.json").write_text("{", encoding="utf-8")
    assert second.stop_request() is None and second.clear_stale_stop_request() is True
    # A request that comes too late to be read goes with the marker.
    running.request_stop(tmp_path, "Lee", WHEN, "0.1.0")
    second.release()
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


def test_a_run_that_ends_while_it_is_asked_is_left_no_request(tmp_path: Path, monkeypatch) -> None:
    marker = running.take(tmp_path, RUN, WHEN, "0.1.0")
    written = running.write_json

    def write_and_end(path, content):
        written(path, content)
        marker.path.unlink()          # the run ended in this very moment

    monkeypatch.setattr(running, "write_json", write_and_end)
    with pytest.raises(running.NotStoppable, match="ended before") as error:
        running.request_stop(tmp_path, "Kim", WHEN, "0.1.0")
    assert error.value.reason == "not_running"
    assert list(tmp_path.iterdir()) == []


def test_two_processes_cannot_take_the_same_run_concurrently(tmp_path: Path) -> None:
    """The filesystem lock, not a server-local thread lock, arbitrates two starters."""
    folder = tmp_path / "runs" / RUN
    ready_dir, result_dir = tmp_path / "ready", tmp_path / "results"
    ready_dir.mkdir()
    result_dir.mkdir()
    start, release = tmp_path / "start", tmp_path / "release"
    source = Path(__file__).resolve().parents[1] / "src"
    child = r'''
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from modularcharacter.core import running

folder, ready, start, release, results = map(Path, sys.argv[2:7])
label, run_id, when = sys.argv[7:10]
(ready / label).write_text("ready", encoding="utf-8")
while not start.exists():
    time.sleep(0.005)
try:
    marker = running.take(folder, run_id, when, "0.1.0")
    (results / label).write_text("started", encoding="utf-8")
    while not release.exists():
        time.sleep(0.005)
    marker.release()
except running.RunInProgress:
    (results / label).write_text("refused", encoding="utf-8")
'''
    processes = [
        subprocess.Popen([
            sys.executable, "-c", child, str(source), str(folder), str(ready_dir),
            str(start), str(release), str(result_dir), label, RUN, WHEN,
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for label in ("first", "second")
    ]
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if all((ready_dir / label).is_file() for label in ("first", "second")):
                break
            time.sleep(0.01)
        assert all((ready_dir / label).is_file() for label in ("first", "second"))
        start.write_text("go", encoding="utf-8")

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if all((result_dir / label).is_file() for label in ("first", "second")):
                break
            if any(process.poll() not in (None, 0) for process in processes):
                break
            time.sleep(0.01)
        outcomes = [
            (result_dir / label).read_text(encoding="utf-8")
            for label in ("first", "second") if (result_dir / label).is_file()
        ]
        assert sorted(outcomes) == ["refused", "started"]
        assert running.look(folder)["alive"] is True
    finally:
        start.write_text("go", encoding="utf-8")
        release.write_text("go", encoding="utf-8")
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=10)

    assert [process.returncode for process in processes] == [0, 0]
    assert running.look(folder) is None
