"""The published sample character can be built again, and comes out as published.

With SAMPLE_OUTPUT set the sample is built there and stays; CI keeps it as an artifact.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

pytestmark = pytest.mark.blender


def test_the_sample_is_built_as_published(blender: str, tmp_path: Path) -> None:
    output = Path(os.environ.get("SAMPLE_OUTPUT") or tmp_path / "sample")
    done = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / "build_sample.py"), "--blender", blender,
         "--output", str(output), "--check"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        timeout=900, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert "The same as the published record." in done.stdout

    record = json.loads((output / "sample.json").read_text(encoding="utf-8"))
    names = [record["export"]["combined"], record["export"]["review"], "export.json",
             *(part["file"] for part in record["export"]["parts"]),
             *(texture["file"] for texture in record["export"]["textures"])]
    assert all((output / "export" / name).stat().st_size > 0 for name in names)
    assert (output / "runs").is_dir() and list((output / "runs").glob("*/review.html"))
