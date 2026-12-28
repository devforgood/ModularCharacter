"""Shared fixtures for tests that need a real Blender.

Point BLENDER_BIN at the executable, or put `blender` on PATH. Without Blender the
tests that need it are skipped; set REQUIRE_BLENDER=1 to fail instead (used in CI).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = REPO_ROOT / "tests" / "blender" / "make_fixture.py"
ALL_FORMATS = ["fbx", "glb", "obj", "blend"]


def run_blender(blender: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [blender, "--background", *args],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )


@pytest.fixture(scope="session")
def blender() -> str:
    candidate = os.environ.get("BLENDER_BIN") or shutil.which("blender")
    if candidate and Path(candidate).is_file():
        return str(candidate)
    message = "Blender not found; set BLENDER_BIN or put blender on PATH."
    if os.environ.get("REQUIRE_BLENDER") == "1":
        pytest.fail(message)
    pytest.skip(message)


def pytest_terminal_summary(terminalreporter) -> None:
    """On GitHub, name every failure in an annotation: those can be read without
    signing in, the log cannot."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for outcome in ("failed", "error"):
        for report in terminalreporter.stats.get(outcome, []):
            said = str(report.longrepr)[-1500:]
            for sign, code in (("%", "%25"), ("\r", "%0D"), ("\n", "%0A")):
                said = said.replace(sign, code)
            terminalreporter.write_line(f"::error title={report.nodeid.replace('::', ' ')}::{said}")


@pytest.fixture(scope="session")
def assets(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The generated test asset in every supported format; see make_fixture.py."""
    out_dir = tmp_path_factory.mktemp("assets")
    result = run_blender(
        blender, "--factory-startup", "--python-exit-code", "1",
        "--python", str(MAKE_FIXTURE), "--", str(out_dir),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for extension in ALL_FORMATS:
        assert (out_dir / f"fixture.{extension}").is_file(), result.stdout + result.stderr
    return out_dir


def pending_registry(folder: Path) -> Path:
    """The model registry with nothing approved, whatever the owner decided in the real one."""
    data = json.loads((REPO_ROOT / "config" / "comfyui" / "models.json").read_text("utf-8"))
    for model in data["models"]:
        model.update(status="pending", approved_by=None, approved_on=None)
    path = folder / "models-pending.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path

def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Give Blender test modules stable CI groups without changing test behaviour."""
    groups = {
        "blender_face": lambda name: name.startswith("test_blender_face"),
        "blender_segmentation": lambda name: "segmentation" in name,
        "blender_pipeline": lambda name: name in {
            "test_blender_run.py", "test_blender_round_trip.py",
            "test_blender_plan.py", "test_blender_baseline.py",
        },
        "blender_rig": lambda name: any(token in name for token in (
            "pose", "skeleton", "extraction", "assembly", "customize",
            "validate", "export", "unreal", "convert",
        )),
        "blender_texture": lambda name: any(token in name for token in (
            "contamination", "material", "texture",
        )),
    }
    for item in items:
        if item.get_closest_marker("blender") is None:
            continue
        name = Path(str(item.path)).name
        group = next((marker for marker, matches in groups.items() if matches(name)),
                     "blender_assets")
        item.add_marker(getattr(pytest.mark, group))
