"""The settings of the extension: where runs are, where inputs may lie, and how
Core is called.

Read from a JSON file and from environment variables, on every request, so that
a change needs no restart. Standard library only; nothing here imports ComfyUI
or the pipeline.

The file is `settings.json` in this package's folder, or the file
`MODULARCHARACTER_REVIEW_SETTINGS` names:

    {
      "output_roots": ["C:/work/out"],
      "input_roots": ["C:/work/characters"],
      "python": "C:/Projects/ModularCharacter/.venv/Scripts/python.exe",
      "pythonpath": null,
      "blender": null,
      "cwd": null,
      "run_timeout_seconds": 7200,
      "allow_remote": false
    }

Environment variables, when set, take the place of the file's value:
`MODULARCHARACTER_REVIEW_OUTPUT_ROOTS` and `MODULARCHARACTER_REVIEW_INPUT_ROOTS`
(several separated as `PATH` is), `MODULARCHARACTER_REVIEW_RUN_TIMEOUT_SECONDS`,
`MODULARCHARACTER_REVIEW_PYTHON`, `MODULARCHARACTER_REVIEW_PYTHONPATH`,
`MODULARCHARACTER_REVIEW_BLENDER`, `MODULARCHARACTER_REVIEW_CWD`,
`MODULARCHARACTER_REVIEW_ALLOW_REMOTE` (`1` or `true`).

Nothing has a default that reaches anything: without output roots no run is
listed and nothing is written, without input roots no node reads a file, and
without `python` Core is not called.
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
RUN_TIMEOUT_SECONDS = 7200
# Every key the file may hold; each has a variable `PREFIX + <KEY in upper case>`.
KEYS = ("output_roots", "input_roots", "python", "pythonpath", "blender", "cwd",
        "run_timeout_seconds", "allow_remote")


@dataclass(frozen=True)
class Settings:
    """`problems` says what of the file or the variables could not be used; a
    setting that could not be read counts as not given."""
    output_roots: tuple[Path, ...] = ()
    input_roots: tuple[Path, ...] = ()
    python: str | None = None
    pythonpath: str | None = None
    blender: str | None = None
    cwd: str | None = None
    run_timeout_seconds: int = RUN_TIMEOUT_SECONDS
    allow_remote: bool = False
    source: str | None = None
    problems: tuple[str, ...] = field(default=())


def expanded(written: str) -> Path:
    """A path as it was written, with `~` put for the home folder where that
    can be known. Where it cannot (no home, an unknown user), the path stays
    as written and is then simply not absolute."""
    try:
        return Path(written).expanduser()
    except RuntimeError:
        return Path(written)


def settings_path(environ: Mapping[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    given = environ.get(PREFIX + "SETTINGS")
    return expanded(given) if given else PACKAGE_DIR / SETTINGS_NAME


def _text(value: Any, name: str, problems: list[str]) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        problems.append(f"`{name}` must be text.")
        return None
    return value


def _roots(data: dict[str, Any], environ: Mapping[str, str], name: str, called: str,
           problems: list[str]) -> list[Path]:
    """The folders of one list of roots: absolute, existing, with every link
    followed, each once. What is not such a folder is left out and named."""
    roots: Any = data.get(name) or []
    if PREFIX + name.upper() in environ:
        roots = [part for part in environ[PREFIX + name.upper()].split(os.pathsep) if part]
    if isinstance(roots, str):
        roots = [roots]
    if not isinstance(roots, list) or not all(isinstance(root, str) for root in roots):
        problems.append(f"`{name}` must be a list of folders.")
        roots = []
    found: list[Path] = []
    for root in roots:
        folder = expanded(root)
        if not folder.is_absolute():
            problems.append(f"The {called} {root} is not an absolute path; left out.")
        elif not folder.is_dir():
            problems.append(f"The {called} {root} is not a folder; left out.")
        elif folder.resolve() not in found:
            found.append(folder.resolve())
    return found


def read_file(environ: Mapping[str, str] | None = None
              ) -> tuple[Path, dict[str, Any] | None, str | None]:
    """The settings file as it is: its path, what it holds, and why it could
    not be read. No file gives neither content nor reason."""
    environ = os.environ if environ is None else environ
    path = settings_path(environ)
    if not path.is_file():
        return path, None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as error:
        return path, None, str(error)
    return path, data, None


def given_roots(data: Mapping[str, Any], environ: Mapping[str, str], name: str) -> list[Any]:
    """One list of roots as it was written, before anything is left out: from
    the variable when there is one, from the file otherwise."""
    roots: Any = data.get(name) or []
    if PREFIX + name.upper() in environ:
        roots = [part for part in environ[PREFIX + name.upper()].split(os.pathsep) if part]
    if isinstance(roots, str):
        roots = [roots]
    return roots if isinstance(roots, list) else []


def load(environ: Mapping[str, str] | None = None) -> Settings:
    """The settings as the file and the environment give them now. Never raises:
    what cannot be read is named in `problems` and left out."""
    environ = os.environ if environ is None else environ
    problems: list[str] = []
    path, read, unreadable = read_file(environ)
    data = read or {}
    source = str(path) if read is not None else None
    if unreadable is not None:
        problems.append(f"{path} cannot be read: {unreadable}")
    found = _roots(data, environ, "output_roots", "output root", problems)
    inputs = _roots(data, environ, "input_roots", "input root", problems)
    seconds = data.get("run_timeout_seconds", RUN_TIMEOUT_SECONDS)
    if PREFIX + "RUN_TIMEOUT_SECONDS" in environ:
        given = environ[PREFIX + "RUN_TIMEOUT_SECONDS"].strip()
        seconds = int(given) if given.isdigit() else given
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds <= 0:
        problems.append("`run_timeout_seconds` must be a whole number above 0; taken as "
                        f"{RUN_TIMEOUT_SECONDS}.")
        seconds = RUN_TIMEOUT_SECONDS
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
    return Settings(output_roots=tuple(found), input_roots=tuple(inputs),
                    run_timeout_seconds=seconds, allow_remote=allow, source=source,
                    problems=tuple(problems), **values)
