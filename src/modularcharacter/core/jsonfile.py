"""Writing a JSON record so that a reader never finds half of one, and so that two
writers do not undo each other without anybody noticing. Standard library only."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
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


@contextlib.contextmanager
def _locked(path: Path):
    """Hold `.<name>.lock` beside `path`, made so that only one writer can make it.
    A lock that is already there is not waited for and not taken away."""
    lock = path.with_name(f".{path.name}.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise ChangedSinceRead(
            f"Another writer holds {lock}. Try again; when no command is running, a stopped "
            "one left the lock behind and it can be deleted.") from None
    try:
        os.close(handle)
        yield
    finally:
        lock.unlink(missing_ok=True)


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
