from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from modularcharacter.adapters import process_log
from modularcharacter.adapters.blender import runner
from modularcharacter.cli import main
from modularcharacter.core.running import pid_alive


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


STAND_IN = """
import sys
print("읽음 " + sys.argv[-1])
print(r"warned about {folder}\\head.png and {slashed}/arm.png", file=sys.stderr)
sys.exit({code})
"""


def stand_in(tmp_path: Path, code: int) -> Path:
    """A script that prints as Blender does, in UTF-8; Python runs it with Blender's flags."""
    script = tmp_path / "blender_stand_in.py"
    script.write_text(STAND_IN.format(folder=tmp_path, slashed=tmp_path.as_posix(), code=code),
                      encoding="utf-8")
    return script


def run_stand_in(tmp_path: Path, code: int, **options: object) -> Path:
    log = tmp_path / "work" / "logs" / "inspect.log"
    command = [sys.executable, str(stand_in(tmp_path, code)), "갑옷.fbx"]
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYTHONIOENCODING", "utf-8")
        patch.setattr(runner, "build_command", lambda *_: command)
        runner.run_blender_script(Path("blender"), Path("blender_inspect.py"), [],
                                  log_path=log, **options)
    return log


def test_the_whole_output_of_a_run_that_succeeded_is_kept(tmp_path: Path) -> None:
    log = run_stand_in(tmp_path, 0)
    text = log.read_text(encoding="utf-8")
    assert text.startswith("# blender_inspect.py, exit code 0\n# standard output\n")
    assert "읽음 갑옷.fbx" in text  # read as UTF-8, not in the console's code page
    assert "# standard error\nwarned about" in text and str(tmp_path) in text


def test_folders_of_this_machine_are_named_by_a_label(tmp_path: Path) -> None:
    log = run_stand_in(tmp_path, 0, redact=[(tmp_path, "<workspace>")])
    text = log.read_text(encoding="utf-8")
    assert "warned about <workspace>\\head.png and <workspace>/arm.png" in text
    assert str(tmp_path) not in text and tmp_path.as_posix() not in text


def test_a_failed_run_keeps_its_output_and_says_where(tmp_path: Path) -> None:
    (tmp_path / "work" / "logs").mkdir(parents=True)
    (tmp_path / "work" / "logs" / "inspect.log").write_text("an earlier run", encoding="utf-8")
    with pytest.raises(runner.BlenderRunError) as raised:
        run_stand_in(tmp_path, 3)
    assert "exit code 3" in str(raised.value) and "warned about" in str(raised.value)
    assert str(raised.value).endswith("The whole output is in logs/inspect.log.")
    text = (tmp_path / "work" / "logs" / "inspect.log").read_text(encoding="utf-8")
    assert text.startswith("# blender_inspect.py, exit code 3\n") and "an earlier run" not in text


def test_a_run_that_takes_too_long_is_ended_and_keeps_what_it_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, log = tmp_path / "slow.py", tmp_path / "logs" / "slow.log"
    script.write_text("import os, time\nprint('at', os.getpid(), flush=True)\ntime.sleep(120)\n",
                      encoding="utf-8")
    monkeypatch.setattr(runner, "build_command", lambda *_: [sys.executable, str(script)])
    with pytest.raises(runner.BlenderRunError) as raised:
        runner.run_blender_script(Path("blender"), Path("slow.py"), [], timeout_seconds=5,
                                  log_path=log)
    assert "did not finish within 5 seconds" in str(raised.value)
    assert str(raised.value).endswith("The whole output is in logs/slow.log.")
    text = log.read_text(encoding="utf-8")
    assert text.startswith("# slow.py, ended after 5 seconds\n")
    assert gone(int(text.split("at ")[1].split()[0]))


def gone(pid: int, seconds: float = 20) -> bool:
    waited = time.monotonic()
    while pid_alive(pid) and time.monotonic() - waited < seconds:
        time.sleep(0.05)
    return not pid_alive(pid)


@pytest.mark.skipif(sys.platform == "darwin", reason="the system offers nothing for it")
def test_a_program_does_not_outlive_the_stage_that_was_killed(tmp_path: Path) -> None:
    child, note = tmp_path / "child.py", tmp_path / "pid.txt"
    child.write_text("import os, pathlib, sys, time\n"
                     "whole = pathlib.Path(sys.argv[1] + '.tmp')\n"
                     "whole.write_text(f'{os.getpid()} {sys.argv[2]}')\n"
                     "whole.replace(sys.argv[1])\ntime.sleep(120)\n", encoding="utf-8")
    source = Path(runner.__file__).parents[3]
    parent = subprocess.Popen([sys.executable, "-c", (
        f"import os, sys; sys.path.insert(0, {str(source)!r})\n"
        "from modularcharacter.adapters.process import run_program\n"
        f"run_program([sys.executable, {str(child)!r}, {str(note)!r}, str(os.getpid())],"
        " 'child.py', 120)")])
    try:
        waited = time.monotonic()
        while not note.is_file() and time.monotonic() - waited < 60:
            time.sleep(0.05)
        program, stage = map(int, note.read_text().split())
        assert pid_alive(program) and pid_alive(stage)
        os.kill(stage, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
        assert gone(program)
    finally:
        parent.kill()
        parent.wait(30)


def test_paths_are_replaced_in_every_spelling_a_program_prints() -> None:
    folder = Path("C:/Assets/hero") if sys.platform == "win32" else Path("/assets/hero")
    plain = str(folder)
    text = f"{plain} | {plain.replace(chr(92), '/')} | {plain.replace(chr(92), chr(92) * 2)}"
    assert process_log.without_paths(text, [(folder, "<source>")]) == "<source> | <source> | <source>"
    inner = folder / "parts"
    assert process_log.without_paths(str(inner / "a.glb"), [
        (folder, "<source>"), (inner, "<parts>")]).startswith("<parts>")  # longest first


def test_a_command_numbers_the_logs_of_a_program_it_starts_again(tmp_path: Path) -> None:
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "old.log").write_text("an earlier run", encoding="utf-8")
    logs = process_log.LogFolder(tmp_path, Path(sys.executable), tmp_path.parent)
    assert not (tmp_path / "logs").exists()
    given = [logs.keep(name) for name in ("views", "head", "views")]
    assert [one["log_path"].name for one in given] == ["views.log", "head.log", "views-2.log"]
    process_log.write_log(given[0]["log_path"], "a.py", "exit code 0", str(tmp_path / "x"), "",
                          given[0]["redact"])
    assert "<workspace>" in given[0]["log_path"].read_text(encoding="utf-8")
    process_log.LogFolder(tmp_path, Path(sys.executable), tmp_path.parent, clear=False)
    assert given[0]["log_path"].is_file()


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
