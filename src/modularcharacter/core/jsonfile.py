"""Writing a JSON record so that a reader never finds half of one. Standard library only."""
from __future__ import annotations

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
