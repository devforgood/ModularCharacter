"""Run the baseline measurement of an asset's parts in Blender."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from modularcharacter.adapters.blender.runner import run_blender_script, script_path


def measure_parts(blender: Path, parts: list[tuple[str, Path]], *,
                  timeout_seconds: int,
                  converted: tuple[Path, Path] | None = None,
                  asset: Path | None = None, weld_tolerance: float = 1e-5,
                  **log: Any) -> dict[str, Any]:
    """Where the given part files ((part ID, file) pairs) cut into each other.

    Measured in the order of the part IDs, so that the same parts give the same
    record: of a pair, `a` is the part whose ID sorts first.

    `converted` names the asset as it was given and the copy of it, in a converted
    pose, that the parts were cut from: the parts are then also measured as they
    were before the conversion, where that can be done. `asset` names the asset as
    it was given when the parts were cut from that file itself: the open edges of the
    parts are then compared with its own, by place. `log` is passed to the
    runner (`log_path`, `redact`), which then keeps what Blender printed."""
    parts = sorted(parts)
    with tempfile.TemporaryDirectory() as scratch:
        job, result = Path(scratch) / "job.json", Path(scratch) / "result.json"
        job.write_text(json.dumps({"parts": [
            {"part_id": part_id, "file": str(file)} for part_id, file in parts],
            "weld_tolerance": weld_tolerance,
            **({"asset": str(asset)} if asset and not converted else {}),
            **({"before": {"original": str(converted[0]), "copy": str(converted[1])}}
               if converted else {})}), encoding="utf-8")
        run_blender_script(blender, script_path("blender_crossing_baseline.py"),
                           ["--job", str(job), "--result", str(result)],
                           timeout_seconds=timeout_seconds, **log)
        return json.loads(result.read_text(encoding="utf-8"))
