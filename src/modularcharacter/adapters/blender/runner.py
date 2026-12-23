"""Find Blender and run this repository's scripts in it, headless."""
from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "scripts"
_OUTPUT_TAIL_LINES = 25
ISOLATION_FLAGS = ("--factory-startup", "--offline-mode", "--disable-autoexec")


class BlenderNotFoundError(RuntimeError):
    """No Blender executable could be located."""


class BlenderRunError(RuntimeError):
    """Blender exited with an error."""


def find_blender(configured: Path | None = None) -> Path:
    """Locate Blender: the configured path, then BLENDER_BIN, then PATH."""
    if configured is not None:
        if not Path(configured).is_file():
            raise BlenderNotFoundError(f"Configured Blender executable not found: {configured}")
        return Path(configured)
    from_environment = os.environ.get("BLENDER_BIN")
    if from_environment:
        if not Path(from_environment).is_file():
            raise BlenderNotFoundError(f"BLENDER_BIN does not point to a file: {from_environment}")
        return Path(from_environment)
    on_path = shutil.which("blender")
    if on_path:
        return Path(on_path)
    raise BlenderNotFoundError(
        "Blender not found. Set blender.executable in the configuration, "
        "set BLENDER_BIN, or put blender on PATH."
    )


def script_path(name: str) -> Path:
    """Path of a script in this repository's scripts/ directory."""
    path = SCRIPTS_DIR / name
    if not path.is_file():
        raise FileNotFoundError(
            f"{path} not found. The pipeline must run from a checkout of the repository."
        )
    return path


def build_command(
    blender: Path, script: Path, script_args: Sequence[str], startup_file: Path | None = None
) -> list[str]:
    # A result must not depend on the Blender of the person running it: no preferences, no
    # add-ons they enabled, no network, and no script stored in a .blend somebody else made.
    # These come before the file, which Blender opens the moment it reads its name.
    command = [str(blender), "--background", *ISOLATION_FLAGS]
    if startup_file is not None:
        command.append(str(startup_file))
    # Without --python-exit-code Blender exits 0 even when the script raised.
    command += ["--python-exit-code", "1", "--python", str(script), "--", *script_args]
    return command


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


def run_blender_script(
    blender: Path,
    script: Path,
    script_args: Sequence[str],
    *,
    startup_file: Path | None = None,
    timeout_seconds: int = 1800,
    log_path: Path | None = None,
    redact: Sequence[tuple[Path, str]] = (),
) -> subprocess.CompletedProcess[str]:
    """Run a script in background-mode Blender; raise BlenderRunError on failure.

    With `log_path`, everything Blender printed is written there, whether the run
    succeeded or not: what an importer or exporter warned of is otherwise lost with a
    run that succeeds. `redact` names folders to replace in that file by a label.
    """
    command = build_command(blender, script, script_args, startup_file)
    if log_path is not None:
        log_path.unlink(missing_ok=True)  # an earlier log does not describe this run
    try:
        # Blender and its Python print UTF-8, whatever the code page of the console.
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_seconds, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise BlenderRunError(
            f"{script.name} did not finish within {timeout_seconds} seconds."
        ) from error
    kept = ""
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(without_paths(
            f"# {script.name}, exit code {completed.returncode}\n"
            f"# standard output\n{completed.stdout}\n# standard error\n{completed.stderr}",
            redact), encoding="utf-8")
        # Named without its folder: this message is copied into records.
        kept = f"\nThe whole output is in {log_path.parent.name}/{log_path.name}."
    if completed.returncode != 0:
        lines = (completed.stdout + completed.stderr).strip().splitlines()
        tail = "\n".join(lines[-_OUTPUT_TAIL_LINES:])
        raise BlenderRunError(
            f"{script.name} failed with exit code {completed.returncode}:\n{tail}{kept}"
        )
    return completed
