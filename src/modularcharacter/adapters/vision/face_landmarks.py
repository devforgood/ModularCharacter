"""Run MediaPipe Face Landmarker, in a Python of its own, over renders of a head.

MediaPipe is optional and is not imported here. Nothing leaves this machine.
"""
from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter.adapters.process import ProgramTimeout, run_program

PYTHON_VARIABLE = "FACE_LANDMARKER_PYTHON"
MODEL_VARIABLE = "FACE_LANDMARKER_MODEL"


class LandmarkError(RuntimeError):
    """The landmark model ran, or should have, and there is no usable answer."""


class LandmarkerUnavailable(LandmarkError):
    """No Python with MediaPipe, or no model file, was named."""


def find(given: Path | None, variable: str, what: str, option: str) -> Path:
    chosen = given or (Path(os.environ[variable]) if os.environ.get(variable) else None)
    if chosen is None:
        raise LandmarkerUnavailable(f"The face landmarker needs {what}: "
                                    f"give {option} or set {variable}.")
    chosen = chosen.expanduser().resolve()
    if not chosen.is_file():
        raise LandmarkerUnavailable(f"Not found: {what}, {chosen}")
    return chosen


def run_landmarker(python: Path, script: Path, job: Mapping[str, Any], job_path: Path,
                   result_path: Path, timeout_seconds: int = 600, *,
                   log_path: Path | None = None,
                   redact: Sequence[tuple[Path, str]] = ()) -> dict[str, Any]:
    """Run the model and return what the script reports. Raises LandmarkError."""
    job_path.write_text(json.dumps(job), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    try:
        completed, kept = run_program(
            [str(python), str(script), "--job", str(job_path), "--result", str(result_path)],
            script.name, timeout_seconds, log_path=log_path, redact=redact,
            # A Python whose output is not a console writes the code page of the system.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout).strip().splitlines()[-3:]
            raise LandmarkError(f"The face landmarker failed (exit {completed.returncode}): "
                                + " | ".join(tail) + (kept and " " + kept))
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if [view["view"] for view in result["views"]] != list(job["views"]):
            raise LandmarkError("The face landmarker did not answer for every view.")
        return result
    except ProgramTimeout as error:
        raise LandmarkError(f"The face landmarker did not finish within {timeout_seconds} "
                            f"seconds. {error.kept}") from error
    except (OSError, json.JSONDecodeError, KeyError) as error:
        raise LandmarkError(f"The face landmarker gave no readable result: {error}") from error
    finally:
        job_path.unlink(missing_ok=True)
        result_path.unlink(missing_ok=True)
