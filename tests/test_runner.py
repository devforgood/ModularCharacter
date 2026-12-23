from __future__ import annotations

import sys
from pathlib import Path

import pytest

from modularcharacter.adapters.blender import runner
from modularcharacter.cli import main


def test_configured_path_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    configured = tmp_path / "blender.exe"
    configured.write_bytes(b"")
    monkeypatch.setenv("BLENDER_BIN", str(tmp_path / "other.exe"))
    assert runner.find_blender(configured) == configured


def test_environment_variable_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    executable = tmp_path / "blender.exe"
    executable.write_bytes(b"")
    monkeypatch.setenv("BLENDER_BIN", str(executable))
    assert runner.find_blender() == executable


def test_missing_blender_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(runner.BlenderNotFoundError, match="Configured"):
        runner.find_blender(tmp_path / "missing.exe")
    monkeypatch.setenv("BLENDER_BIN", str(tmp_path / "missing.exe"))
    with pytest.raises(runner.BlenderNotFoundError, match="BLENDER_BIN"):
        runner.find_blender()
    monkeypatch.delenv("BLENDER_BIN")
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    with pytest.raises(runner.BlenderNotFoundError, match="PATH"):
        runner.find_blender()


def test_command_always_sets_the_python_exit_code() -> None:
    command = runner.build_command(Path("blender"), Path("s.py"), ["--output", "o.json"])
    assert command == [
        "blender", "--background", "--factory-startup", "--offline-mode", "--disable-autoexec",
        "--python-exit-code", "1", "--python", "s.py", "--", "--output", "o.json",
    ]


def test_command_shuts_the_users_blender_out_before_it_opens_a_file() -> None:
    """Blender opens a file where it is named: a flag after it comes too late for that file."""
    command = runner.build_command(Path("blender"), Path("s.py"), [], Path("a.blend"))
    opened = command.index("a.blend")
    for flag in ("--factory-startup", "--offline-mode", "--disable-autoexec"):
        assert command.index(flag) < opened
    assert opened < command.index("--python")


def test_repository_scripts_are_found() -> None:
    assert runner.script_path("blender_inspect.py").is_file()
    assert runner.script_path("blender_extract.py").is_file()
    with pytest.raises(FileNotFoundError, match="checkout"):
        runner.script_path("no_such_script.py")


def test_failing_process_raises_with_its_output(tmp_path: Path) -> None:
    """Any executable works as a stand-in: this runs Python with Blender's arguments."""
    with pytest.raises(runner.BlenderRunError, match="exit code"):
        runner.run_blender_script(Path(sys.executable), tmp_path / "missing.py", [])


def test_cli_reports_bad_input_without_starting_blender(tmp_path: Path, capsys) -> None:
    assert main(["inspect", str(tmp_path / "missing.fbx")]) == 2
    assert "Input file not found" in capsys.readouterr().err

    unsupported = tmp_path / "model.usd"
    unsupported.write_bytes(b"")
    assert main(["extract", str(unsupported)]) == 2
    assert "Unsupported input format" in capsys.readouterr().err

    asset = tmp_path / "model.fbx"
    asset.write_bytes(b"")
    config = tmp_path / "bad.yaml"
    config.write_text("extraction: {mode: bones}\n", encoding="utf-8")
    assert main(["extract", str(asset), "--config", str(config)]) == 2
    assert "extraction.mode" in capsys.readouterr().err
