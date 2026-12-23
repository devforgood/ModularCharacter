"""Run the baseline measurement of an asset's parts in Blender."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from modularcharacter.adapters.blender.runner import run_blender_script, script_path


def measure_parts(blender: Path, parts: list[tuple[str, Path]], *,
                  timeout_seconds: int) -> dict[str, Any]:
    """Where the given part files ((part ID, file) pairs) cut into each other.

    Measured in the order of the part IDs, so that the same parts give the same
    record: of a pair, `a` is the part whose ID sorts first."""
    parts = sorted(parts)
    with tempfile.TemporaryDirectory() as scratch:
        job, result = Path(scratch) / "job.json", Path(scratch) / "result.json"
        job.write_text(json.dumps({"parts": [
            {"part_id": part_id, "file": str(file)} for part_id, file in parts]}),
            encoding="utf-8")
        run_blender_script(blender, script_path("blender_crossing_baseline.py"),
                           ["--job", str(job), "--result", str(result)],
                           timeout_seconds=timeout_seconds)
        return json.loads(result.read_text(encoding="utf-8"))
