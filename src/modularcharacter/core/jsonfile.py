"""Writing a JSON record so that a reader never finds half of one, and so that two
writers do not undo each other without anybody noticing. Standard library only."""
from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def write_json(path: Path, data: Any, *, indent: int | None = 2) -> None:
    """Write `data` to `path` as JSON, complete or not at all.

    The text goes to a temporary file beside the target, which then takes the target's
    place in one step. A run that is stopped, or that fails, while writing leaves the
    file that was there before. On Windows the last step fails with PermissionError
    while another program holds the target open; the earlier file stays then, too.
    """
    path = Path(path)
    text = json.dumps(data, indent=indent, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


class ChangedSinceRead(Exception):
    """The file is not the one that was read, or another writer is at it: what was
    about to be written was worked out from something else than what is there now."""


def read_json_guarded(path: Path) -> tuple[Any, str | None]:
    """The JSON in `path` and a token of what was read, for `replace_json`. A file
    that is not there reads as None with the token None."""
    try:
        content = Path(path).read_bytes()
    except FileNotFoundError:
        return None, None
    return json.loads(content.decode("utf-8")), hashlib.sha256(content).hexdigest()


class LockHeld(Exception):
    """Another process, or another holder in this one, has the lock."""


def _take_lock(handle: int) -> bool | None:
    """Ask the system for the lock on an open file, without waiting. True: taken, and
    given back when the file is closed or this process ends, however it ends. False:
    somebody else has it. None: this file system has no such locks."""
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        return False if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) else None
    return True


def _is_open_file(handle: int, lock: Path) -> bool:
    """Whether the file that was opened is still the one at `lock`: whoever held it may
    have removed it in between, and a lock on a removed file keeps nobody out."""
    try:
        return os.path.samestat(os.fstat(handle), os.stat(lock))
    except OSError:
        return False


@contextlib.contextmanager
def hold_lock(path: Path) -> Iterator[None]:
    """Hold `.<name>.lock` beside `path`. Raises LockHeld when another holds it; it is
    not waited for.

    What counts is the system's lock on the file, not that the file is there. A process
    that is killed while it holds the lock leaves the file and not the lock, so the next
    one takes it over; nothing is guessed from an age or a process ID. Where the file
    system has no locks, the file itself is the lock, and one that was left behind is
    refused as held."""
    lock = path.with_name(f".{path.name}.lock")
    try:
        try:
            handle, made = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_RDWR), True
        except FileExistsError:
            handle, made = os.open(lock, os.O_RDWR), False
    except (FileNotFoundError, PermissionError) as error:
        if not path.parent.is_dir() or not os.access(path.parent, os.W_OK):
            raise
        # Its holder is removing it this moment.
        raise LockHeld(str(lock)) from error
    try:
        taken = _take_lock(handle)
        if taken is False or (taken is None and not made) or not _is_open_file(handle, lock):
            raise LockHeld(str(lock))
    except BaseException:
        os.close(handle)
        raise
    try:
        yield
    finally:
        if sys.platform == "win32":
            # An open file cannot be removed here. One that somebody else opened since
            # cannot either: it is theirs now, and they remove it.
            os.close(handle)
            with contextlib.suppress(OSError):
                lock.unlink()
        else:
            with contextlib.suppress(OSError):
                lock.unlink()
            os.close(handle)


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    """Hold the lock of a record while it is compared and replaced."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(hold_lock(path))
        except LockHeld as error:
            raise ChangedSinceRead(f"Another writer holds {error}. Try again.") from None
        yield


def replace_json(path: Path, data: Any, token: str | None, *, indent: int | None = 2) -> None:
    """Write `data` to `path` as `write_json` does, but only when the file is still
    what `read_json_guarded` returned `token` for (None: it was not there). Raises
    ChangedSinceRead otherwise, and leaves the file as it is.

    The comparison and the replacement happen under a lock file, so of two writers
    that both go through this function and read the same state, one is refused. A
    writer that does not go through it is noticed only if it wrote before the
    comparison."""
    path = Path(path)
    with _locked(path):
        if read_json_guarded(path)[1] != token:
            raise ChangedSinceRead(
                f"{path} was changed by somebody else since it was read; nothing was "
                "written. Read it again and decide again.")
        write_json(path, data, indent=indent)
