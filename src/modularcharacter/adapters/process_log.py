"""Keep what the programs a stage starts (Blender, model runners) print."""
from __future__ import annotations

import shutil
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

LOGS_DIR = "logs"
REPOSITORY = Path(__file__).resolve().parents[3]
_written: ContextVar[list[Path] | None] = ContextVar("logs_written", default=None)


def without_paths(text: str, redact: Sequence[tuple[Path, str]]) -> str:
    """`text` with each given folder replaced by its label, longest folder first.

    A folder is found as Blender and Python print it: with backslashes, with forward
    slashes, and with doubled backslashes inside a quoted string. Any other spelling
    of it (another case, a short 8.3 name) stays in the text.
    """
    for folder, label in sorted(redact, key=lambda pair: len(str(pair[0])), reverse=True):
        plain = str(folder)
        for spelled in (plain.replace("\\", "\\\\"), plain, plain.replace("\\", "/")):
            text = text.replace(spelled, label)
    return text


def write_log(path: Path, program: str, exit_code: int, output: str, errors: str,
              redact: Sequence[tuple[Path, str]] = ()) -> str:
    """Write everything a program printed; returns the sentence that names the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(without_paths(
        f"# {program}, exit code {exit_code}\n"
        f"# standard output\n{output}\n# standard error\n{errors}", redact), encoding="utf-8")
    watching = _written.get()
    if watching is not None and path not in watching:
        watching.append(path)
    # Named without its folder: this sentence is copied into records.
    return f"The whole output is in {path.parent.name}/{path.name}."


@contextmanager
def logs_written() -> Iterator[list[Path]]:
    """The logs written while this is open, in the order they were first written."""
    paths: list[Path] = []
    token = _written.set(paths)
    try:
        yield paths
    finally:
        _written.reset(token)


class LogFolder:
    """The `logs` folder of one command's results.

    A new one is emptied: logs of an earlier run do not describe this one. `also`
    names further folders to replace by a label, besides the results' own folder,
    the output root, the repository, Blender's folder and the home folder.
    """

    def __init__(self, folder: Path, blender: Path, output_root: Path,
                 *also: tuple[Path, str], clear: bool = True) -> None:
        self.folder = folder / LOGS_DIR
        self.redact = [*also, (folder, "<workspace>"), (output_root, "<output>"),
                       (REPOSITORY, "<repository>"), (blender.resolve().parent, "<blender>"),
                       (Path.home(), "<home>")]
        self.used: dict[str, int] = {}
        if clear:
            shutil.rmtree(self.folder, ignore_errors=True)

    def keep(self, name: str, *also: tuple[Path, str]) -> dict[str, Any]:
        """Where to keep the output of one program, as arguments for its runner:
        `<name>.log`, then `<name>-2.log` when the command runs it again."""
        self.used[name] = number = self.used.get(name, 0) + 1
        return {"log_path": self.folder / (f"{name}.log" if number == 1
                                           else f"{name}-{number}.log"),
                "redact": [*also, *self.redact]}
