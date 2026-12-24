"""The settings of the review extension: where runs are, and how Core is called.

Read from a JSON file and from environment variables, on every request, so that
a change needs no restart. Standard library only; nothing here imports ComfyUI
or the pipeline.

The file is `settings.json` in this package's folder, or the file
`MODULARCHARACTER_REVIEW_SETTINGS` names:

    {
      "output_roots": ["C:/work/out"],
      "python": "C:/Projects/ModularCharacter/.venv/Scripts/python.exe",
      "pythonpath": null,
      "blender": null,
      "cwd": null,
      "allow_remote": false
    }

Environment variables, when set, take the place of the file's value:
`MODULARCHARACTER_REVIEW_OUTPUT_ROOTS` (several separated as `PATH` is),
`MODULARCHARACTER_REVIEW_PYTHON`, `MODULARCHARACTER_REVIEW_PYTHONPATH`,
`MODULARCHARACTER_REVIEW_BLENDER`, `MODULARCHARACTER_REVIEW_CWD`,
`MODULARCHARACTER_REVIEW_ALLOW_REMOTE` (`1` or `true`).

Nothing has a default that reaches anything: without output roots no run is
listed, and without `python` Core is not called.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
SETTINGS_NAME = "settings.json"
PREFIX = "MODULARCHARACTER_REVIEW_"
TRUE = ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    """`problems` says what of the file or the variables could not be used; a
    setting that could not be read counts as not given."""
    output_roots: tuple[Path, ...] = ()
    python: str | None = None
    pythonpath: str | None = None
    blender: str | None = None
    cwd: str | None = None
    allow_remote: bool = False
    source: str | None = None
    problems: tuple[str, ...] = field(default=())


def settings_path(environ: Mapping[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    given = environ.get(PREFIX + "SETTINGS")
    return Path(given).expanduser() if given else PACKAGE_DIR / SETTINGS_NAME


def _text(value: Any, name: str, problems: list[str]) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        problems.append(f"`{name}` must be text.")
        return None
    return value


def load(environ: Mapping[str, str] | None = None) -> Settings:
    """The settings as the file and the environment give them now. Never raises:
    what cannot be read is named in `problems` and left out."""
    environ = os.environ if environ is None else environ
    path, problems, data = settings_path(environ), [], {}
    source = None
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("not a JSON object")
            source = str(path)
        except (OSError, ValueError) as error:
            problems.append(f"{path} cannot be read: {error}")
            data = {}
    roots: Any = data.get("output_roots") or []
    if PREFIX + "OUTPUT_ROOTS" in environ:
        roots = [part for part in environ[PREFIX + "OUTPUT_ROOTS"].split(os.pathsep) if part]
    if isinstance(roots, str):
        roots = [roots]
    if not isinstance(roots, list) or not all(isinstance(root, str) for root in roots):
        problems.append("`output_roots` must be a list of folders.")
        roots = []
    found = []
    for root in roots:
        folder = Path(root).expanduser()
        if not folder.is_absolute():
            problems.append(f"The output root {root} is not an absolute path; left out.")
        elif not folder.is_dir():
            problems.append(f"The output root {root} is not a folder; left out.")
        elif folder.resolve() not in found:
            found.append(folder.resolve())
    values = {name: _text(environ.get(PREFIX + name.upper(), data.get(name)), name, problems)
              for name in ("python", "pythonpath", "blender", "cwd")}
    # Remote access is opened by exactly `true` in the file or a clear yes in the
    # variable; anything else leaves it closed.
    allow = data.get("allow_remote", False)
    if not isinstance(allow, bool):
        problems.append("`allow_remote` must be true or false; taken as false.")
        allow = False
    if PREFIX + "ALLOW_REMOTE" in environ:
        allow = environ[PREFIX + "ALLOW_REMOTE"].strip().lower() in TRUE
    return Settings(output_roots=tuple(found), allow_remote=allow, source=source,
                    problems=tuple(problems), **values)
