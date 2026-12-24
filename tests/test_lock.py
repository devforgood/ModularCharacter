"""The lock two writers of one record share, and what a killed one leaves of it."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from modularcharacter.core import jsonfile

HOLD = """
import os, sys, time
from pathlib import Path
from modularcharacter.core.jsonfile import hold_lock
with hold_lock(Path(sys.argv[1])):
    print(os.getpid(), flush=True)
    time.sleep(60)
"""
COUNT = """
import sys, time
from pathlib import Path
from modularcharacter.core.jsonfile import LockHeld, hold_lock
path, done = Path(sys.argv[1]), 0
deadline = time.monotonic() + 45
while done < 40 and time.monotonic() < deadline:
    try:
        with hold_lock(path):
            path.write_text(str(int(path.read_text()) + 1))
            done += 1
    except LockHeld:
        time.sleep(0.001)
print(done)
"""


def test_a_lock_is_one_holders_until_the_holder_lets_go(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    lock = tmp_path / ".record.json.lock"
    with jsonfile.hold_lock(path):
        for _ in range(2):          # being refused does not take it from its holder
            with pytest.raises(jsonfile.LockHeld, match="record.json.lock"):
                with jsonfile.hold_lock(path):
                    pass
        assert lock.is_file()
    assert not lock.exists()
    with pytest.raises(RuntimeError), jsonfile.hold_lock(path):
        raise RuntimeError
    assert not lock.exists()
    with pytest.raises(FileNotFoundError), jsonfile.hold_lock(tmp_path / "no" / "record.json"):
        pass


def test_a_killed_holder_leaves_the_file_and_not_the_lock(tmp_path: Path) -> None:
    path = tmp_path / "record.json"
    process = subprocess.Popen([sys.executable, "-c", HOLD, str(path)],
                               stdout=subprocess.PIPE, text=True)
    try:
        assert process.stdout is not None
        # Not `process.pid`: a virtual environment's python.exe on Windows only starts
        # the interpreter, and killing it would leave the holder alive.
        holder = int(process.stdout.readline())
        with pytest.raises(jsonfile.ChangedSinceRead, match="Another writer holds"):
            jsonfile.replace_json(path, {"by": "me"}, None)
        assert not path.exists()
        os.kill(holder, signal.SIGTERM)         # on Windows this is TerminateProcess
        process.wait(timeout=20)
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
    assert (tmp_path / ".record.json.lock").is_file()
    # Windows gives back the locks of an ended process soon, not at once.
    deadline = time.monotonic() + 10
    while True:
        try:
            jsonfile.replace_json(path, {"by": "me"}, None)
            break
        except jsonfile.ChangedSinceRead:
            assert time.monotonic() < deadline
            time.sleep(0.05)
    assert [entry.name for entry in tmp_path.iterdir()] == ["record.json"]


def test_processes_that_take_turns_never_hold_it_together(tmp_path: Path) -> None:
    path = tmp_path / "count"
    path.write_text("0")
    writers = [subprocess.Popen([sys.executable, "-c", COUNT, str(path)],
                                stdout=subprocess.PIPE, text=True) for _ in range(4)]
    done = [int(writer.communicate(timeout=60)[0]) for writer in writers]
    # Two at once would have read the same number, and one count would be lost.
    assert sum(done) > 40 and path.read_text() == str(sum(done))


def test_without_locks_in_the_file_system_the_file_is_the_lock(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(jsonfile, "_take_lock", lambda handle: None)
    path = tmp_path / "record.json"
    with jsonfile.hold_lock(path):
        with pytest.raises(jsonfile.LockHeld), jsonfile.hold_lock(path):
            pass
    lock = tmp_path / ".record.json.lock"
    assert not lock.exists()
    lock.write_text("")             # whose it is cannot be known: not taken over
    with pytest.raises(jsonfile.LockHeld), jsonfile.hold_lock(path):
        pass
    assert lock.is_file()
