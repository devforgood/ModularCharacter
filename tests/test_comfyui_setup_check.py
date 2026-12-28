"""The setup check of the ComfyUI review extension, without ComfyUI and without Blender.

The folders are built by hand and the programs the settings name are stand-ins:
a small script in place of `python` and of `blender`, started as a real
process. Blender itself is never started here. Where a test uses the real
Python and the real pipeline (`python -m modularcharacter versions`), its name
says so. Nothing here shows that ComfyUI loads the extension.
"""
from __future__ import annotations

import importlib
import json
import logging
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest
from test_comfyui_review_extension import (
    HOST, PACKAGE, REPO, FakeRequest, FakeTable, FakeWeb, call, in_process,
)

import modularcharacter_review as extension
from modularcharacter import __version__, cli, run_cli
from modularcharacter.core import running
from modularcharacter.core.review.requests import REVIEWS_VERSION
from modularcharacter_review import routes, service, setup_check, texts, version
from modularcharacter_review.routes import Call, ReviewRoutes
from modularcharacter_review.settings import KEYS, PREFIX, Settings, load

VERSIONS = {"versions_version": "1.0", "tool": {"name": "modularcharacter", "version": "0.1.0"},
            "python": "3.11.4",
            "interfaces": {"reviews_version": "1.3", "result_version": "1.1",
                           "step_version": "1.0",
                           "run_report_version": "1.6", "marker_version": "1.2",
                           "stop_version": "1.0"},
            "commands": ["assemble", "decide", "export", "extract", "inspect", "plan", "pose",
                         "resume", "reviews", "run", "stop", "validate", "versions"]}

PYTHON = """
import json, sys
arguments = sys.argv[1:]
if arguments[:1] == ["-c"]:
    print({python_version!r})
elif arguments[:3] == ["-m", "modularcharacter", "versions"]:
    said = {versions!r}
    if said is None:
        sys.stderr.write("usage: modularcharacter [-h] [--version] ...\\n")
        sys.exit(2)
    print(said)
elif arguments[:3] == ["-m", "modularcharacter", "--version"]:
    print({plain!r})
    sys.exit({plain_code})
else:
    sys.stderr.write("stand-in: not expected: " + repr(arguments) + "\\n")
    sys.exit(9)
"""

BLENDER = """
import sys
if sys.argv[1:] == ["--version"]:
    print("Blender 4.2.1 LTS")
    print("\\tbuild date: 2024-08-19")
    sys.exit(0)
sys.exit(9)
"""


def program(folder: Path, name: str, code: str) -> Path:
    """An executable file that runs `code` with this Python: a stand-in for a
    program the settings name. A `.cmd` file on Windows, a shell script elsewhere."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{name}_stand_in.py"
    script.write_text(code, encoding="utf-8")
    if sys.platform == "win32":
        path = folder / f"{name}.cmd"
        path.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        path = folder / name
        path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n',
                        encoding="utf-8")
        path.chmod(0o755)
    return path


def python_stand_in(folder: Path, *, python_version: str = "3.11.4",
                    versions: dict | None | str = "default", plain: str = "0.1.0",
                    plain_code: int = 0) -> Path:
    said = VERSIONS if versions == "default" else versions
    return program(folder, "python", PYTHON.format(
        python_version=python_version,
        versions=said if said is None or isinstance(said, str) else json.dumps(said),
        plain=plain, plain_code=plain_code))


@pytest.fixture()
def place(tmp_path: Path) -> dict:
    """A working setup: a settings file that names two existing folders and two
    stand-in programs."""
    base = tmp_path.resolve()
    out, characters = base / "out", base / "characters"
    out.mkdir()
    characters.mkdir()
    (characters / "hero.fbx").write_bytes(b"not a real asset")
    values = {"output_roots": [str(out)], "input_roots": [str(characters)],
              "python": str(python_stand_in(base / "bin")), "pythonpath": None,
              "blender": str(program(base / "bin", "blender", BLENDER)), "cwd": None,
              "run_timeout_seconds": 7200, "allow_remote": False}
    path = base / "settings.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return {"base": base, "out": out, "characters": characters, "file": path,
            "values": values, "environ": {PREFIX + "SETTINGS": str(path)}}


def write(place: dict, **changes) -> dict:
    """The settings file with some values changed; a value of `...` removes the key."""
    values = {**place["values"], **changes}
    place["file"].write_text(json.dumps(
        {key: value for key, value in values.items() if value is not ...}), encoding="utf-8")
    return place["environ"]


def answers(versions: dict | None | str = "default", plain: str = "0.1.0",
            plain_code: int = 0):
    """In place of `setup_check.probe`, where a test is not about starting a
    program: what the stand-in programs would print, without the processes."""
    def call(command, seconds, environment, cwd):
        arguments = list(command[1:])
        if arguments[:1] == ["-c"]:
            return 0, "3.11.4\n", "", None
        if arguments == ["--version"]:
            return 0, "Blender 4.2.1 LTS\n\tbuild date: 2024-08-19\n", "", None
        if arguments == ["-m", "modularcharacter", "versions"]:
            said = VERSIONS if versions == "default" else versions
            if said is None:
                return 2, "", "usage: modularcharacter [-h] [--version] ...\n", None
            return 0, said if isinstance(said, str) else json.dumps(said), "", None
        if arguments == ["-m", "modularcharacter", "--version"]:
            return plain_code, plain + "\n", "", None
        raise AssertionError(f"not expected: {command}")
    return call


QUICK = answers()


def nowhere(name: str) -> None:
    """In place of `shutil.which`: nothing is on PATH."""
    return None


def check(environ: dict, **more) -> dict:
    return setup_check.run(environ=environ, **{"which": nowhere, **more})


def by_id(result: dict) -> dict:
    found = {entry["id"]: entry for entry in result["checks"]}
    assert len(found) == len(result["checks"])              # every check has an ID of its own
    return found


def statuses(result: dict) -> dict:
    return {entry["id"]: entry["status"] for entry in result["checks"]}


# --- all of it, on a working setup ---------------------------------------------------------

def test_a_working_setup_passes_every_check_and_says_what_it_found(place: dict) -> None:
    result = check(place["environ"])
    assert statuses(result) == {
        "settings_file": "ok", "python": "ok", "core": "ok", "blender": "ok",
        "output_root.0": "ok", "input_root.0": "ok", "comfyui_folder": "not_checked",
        "allow_remote": "ok", "listen": "not_checked", "models": "not_checked"}
    assert result["ok"] is True and result["configured"] is True
    assert result["check_version"] == "1.0"
    assert result["counts"] == {"ok": 7, "warning": 0, "problem": 0, "not_checked": 3}
    assert result["versions"] == {
        "extension": version.VERSION, "needs": {"reviews_version": "1.3",
                                                "result_version": "1.1",
                                                "step_version": "1.0"},
        "python": "3.11.4", "core": "0.1.0", "core_interfaces": VERSIONS["interfaces"],
        "blender": "4.2.1", "comfyui": None}
    assert result["settings"] == {
        "file": str(place["file"]), "file_found": True,
        "example": str(place["file"].with_name("settings.example.json")),
        "variables": [PREFIX + "SETTINGS"],
        "output_roots": [str(place["out"])], "input_roots": [str(place["characters"])],
        "python": place["values"]["python"], "pythonpath": None,
        "blender": place["values"]["blender"], "blender_from": "settings", "cwd": None,
        "run_timeout_seconds": 7200, "allow_remote": False}
    for entry in result["checks"]:
        assert set(entry) == {"id", "status", "message", "action", "detail"}
        assert entry["status"] in setup_check.STATUSES
        # A sentence of the texts file, not its key, and Korean.
        assert not entry["message"].startswith("check.") and "{" not in entry["message"]
        assert any("가" <= letter <= "힣" for letter in entry["message"]), entry
    found = by_id(result)
    assert "3.11.4" in found["python"]["message"] and "4.2.1" in found["blender"]["message"]
    # The models of the pipeline are not looked at, and the check says so.
    assert "SAM 2" in found["models"]["message"]
    # Whether the output root can be written to was tried, and nothing was left there.
    assert list(place["out"].iterdir()) == []
    assert [path.name for path in place["characters"].iterdir()] == ["hero.fbx"]
    assert json.loads(json.dumps(result)) == result          # it is what the route sends


def test_the_extension_has_a_version_and_names_what_it_needs_of_the_pipeline() -> None:
    assert extension.__version__ == version.VERSION == "0.1.0"
    # What it needs is what this pipeline prints.
    assert version.NEEDS == {"reviews_version": REVIEWS_VERSION,
                             "result_version": run_cli.RESULT_VERSION,
                             "step_version": cli.STEP_VERSION}
    assert version.NEEDS == {"reviews_version": "1.3", "result_version": "1.1",
                             "step_version": "1.0"}
    assert set(KEYS) == set(json.loads(
        (PACKAGE / "settings.example.json").read_text(encoding="utf-8")))
    # No requirements file and no install script: the extension installs nothing.
    assert not (PACKAGE / "requirements.txt").exists()
    assert not (PACKAGE / "install.py").exists()
    assert not (PACKAGE / "pyproject.toml").exists()


def test_every_sentence_of_the_check_is_in_the_texts_file() -> None:
    import re

    source = (PACKAGE / "setup_check.py").read_text(encoding="utf-8")
    named = set(re.findall(r'"((?:[a-z]+_)*[a-z]+(?:_do)?)"', source)) & set(
        texts.texts()["check"])
    assert len(named) > 40
    # Keys built from a kind or a source.
    for key in ("output_root_ok", "input_root_ok", "output_root_unusable",
                "input_root_unusable", "output_roots_none", "input_roots_none",
                "output_roots_none_do", "input_roots_none_do", "blender_from_settings",
                "blender_from_BLENDER_BIN", "blender_from_PATH", "title", "action", "detail",
                "summary_ok", "summary_problems"):
        assert isinstance(texts.texts()["check"].get(key), str), key
    used = set(re.findall(r'_entry\([^)]*?"(?:ok|warning|problem|not_checked)",\s*"(\w+)"',
                          source, re.DOTALL))
    used |= set(re.findall(r'"(\w+_do)"', source))
    missing = sorted(key for key in used if key not in texts.texts()["check"])
    assert missing == []
    assert set(texts.texts()["check_status"]) == set(setup_check.STATUSES)
    # A terminal of a Korean Windows must be able to print every sentence.
    for section in ("check", "check_status"):
        for sentence in texts.texts()[section].values():
            sentence.encode("cp949")


# --- the settings file ---------------------------------------------------------------------

def test_a_missing_broken_or_odd_settings_file_is_said_with_what_to_do(place: dict) -> None:
    def quick(environ: dict) -> dict:
        return check(environ, call=QUICK)

    missing = place["base"] / "elsewhere" / "settings.json"
    result = quick({PREFIX + "SETTINGS": str(missing)})
    found = by_id(result)
    assert found["settings_file"]["status"] == "problem"
    assert str(missing) in found["settings_file"]["message"]
    assert "settings.example.json" in found["settings_file"]["action"]
    assert "다시 시작할 필요는 없습니다" in found["settings_file"]["action"]
    assert result["ok"] is False and result["configured"] is False
    assert result["settings"]["file_found"] is False
    assert found["python"]["status"] == "problem" and found["core"]["status"] == "not_checked"
    assert found["output_roots"]["status"] == "problem"
    assert found["input_roots"]["status"] == "warning"       # the panel works without
    assert found["blender"]["status"] == "problem"

    # No file, and the documented variables in its place.
    environ = {PREFIX + "SETTINGS": str(missing), PREFIX + "PYTHON": place["values"]["python"],
               PREFIX + "OUTPUT_ROOTS": str(place["out"]),
               PREFIX + "BLENDER": place["values"]["blender"], "UNRELATED": "x",
               PREFIX + "NOT_A_KEY": "x"}
    result = quick(environ)
    found = by_id(result)
    assert found["settings_file"]["status"] == "ok"
    assert PREFIX + "PYTHON" in found["settings_file"]["message"]
    assert result["settings"]["variables"] == sorted([
        PREFIX + "SETTINGS", PREFIX + "PYTHON", PREFIX + "OUTPUT_ROOTS", PREFIX + "BLENDER"])
    assert result["ok"] is True and found["output_root.0"]["status"] == "ok"
    assert "UNRELATED" not in json.dumps(result) and "NOT_A_KEY" not in json.dumps(result)

    place["file"].write_text('{"output_roots": ["C:\\work\\out"], }', encoding="utf-8")
    found = by_id(quick(place["environ"]))
    assert found["settings_file"]["status"] == "problem"
    assert found["settings_file"]["detail"]                   # the parser's own words
    assert "C:/work/out" in found["settings_file"]["action"]
    place["file"].write_text("[1, 2]", encoding="utf-8")
    assert by_id(quick(place["environ"]))["settings_file"]["detail"] == "not a JSON object"

    environ = write(place, output_root=str(place["out"]), blender=7, allow_remote="yes",
                    run_timeout_seconds=-1)
    found = by_id(quick(environ))
    assert found["settings_file"]["status"] == "ok"
    assert found["settings_keys"]["status"] == "warning"
    assert "output_root" in found["settings_keys"]["message"]
    assert "output_roots" in found["settings_keys"]["action"]
    assert found["settings_values"]["status"] == "warning"
    assert [line.split("`")[1] for line in found["settings_values"]["detail"].splitlines()
            ] == ["run_timeout_seconds", "blender", "allow_remote"]
    assert found["allow_remote"]["status"] == "ok"            # only `true` opens it

    # A variable beside a file is named, never its value shown beyond the settings.
    found = by_id(quick({**write(place), PREFIX + "CWD": str(place["base"])}))
    assert PREFIX + "CWD" in found["settings_variables"]["message"]
    assert found["cwd"]["status"] == "ok"


# --- python and the pipeline ---------------------------------------------------------------

def test_python_is_set_exists_and_runs_or_the_check_says_which_it_is_not(place: dict) -> None:
    found = by_id(check(write(place, python=None), call=QUICK))
    assert found["python"]["status"] == "problem" and found["core"]["status"] == "not_checked"
    assert "python" in found["python"]["action"]

    gone = str(place["base"] / "bin" / "no-python.exe")
    found = by_id(check(write(place, python=gone), call=QUICK))
    assert found["python"]["status"] == "problem" and gone in found["python"]["message"]
    assert found["core"]["status"] == "not_checked"

    # A bare name is looked for on PATH, as the system would.
    found = by_id(check(write(place, python="python-of-nowhere"), call=QUICK))
    assert found["python"]["status"] == "problem"
    seen = []
    result = check(write(place, python="py"),
                   which=lambda name: seen.append(name) or "C:/somewhere/py.exe",
                   call=lambda *given: (0, "3.12.1\n", "", None))
    assert "py" in seen and by_id(result)["python"]["status"] == "ok"

    broken = program(place["base"] / "broken", "python",
                     "import sys\nsys.stderr.write('cannot start\\n')\nsys.exit(3)\n")
    found = by_id(check(write(place, python=str(broken))))
    assert found["python"]["status"] == "problem"
    assert found["python"]["detail"] == "exit code 3: cannot start"
    assert found["core"]["status"] == "not_checked"

    # Something that is no program at all.
    text_file = place["base"] / "python.txt"
    text_file.write_text("not a program", encoding="utf-8")
    found = by_id(check(write(place, python=str(text_file))))
    assert found["python"]["status"] == "problem" and found["python"]["detail"]


def test_a_pipeline_that_is_missing_older_or_newer_is_told_apart(place: dict) -> None:
    def core_of(*, process: bool = False, **how) -> dict:
        """What the check says of a pipeline that answers so: through a
        stand-in program when `process`, through its answers alone otherwise."""
        if process:
            folder = place["base"] / f"python-{len(list(place['base'].iterdir()))}"
            result = check(write(place, python=str(python_stand_in(folder, **how))))
        else:
            result = check(write(place), call=answers(**how))
        return {**by_id(result)["core"], "versions": result["versions"],
                "all_ok": result["ok"]}

    # No pipeline in that Python: neither command answers.
    core = core_of(process=True, versions=None, plain="", plain_code=1)
    assert core["status"] == "problem" and "pip install" in core["action"]
    assert "pythonpath" in core["action"] and core["detail"].startswith("exit code 2")
    assert core["versions"]["core"] is None and core["versions"]["python"] == "3.11.4"

    # A pipeline from before `versions`: it still prints its version.
    core = core_of(process=True, versions=None, plain="0.0.9")
    assert core["status"] == "problem" and "0.0.9" in core["message"]
    assert "versions" in core["message"] and core["versions"]["core"] == "0.0.9"
    assert core["versions"]["core_interfaces"] is None

    older = {**VERSIONS, "interfaces": {**VERSIONS["interfaces"], "reviews_version": "1.1"}}
    core = core_of(versions=older)
    assert core["status"] == "problem" and "reviews_version 1.1 (1.3)" in core["message"]
    assert "result_version" not in core["message"] and core["all_ok"] is False
    assert core["versions"]["core_interfaces"]["reviews_version"] == "1.1"

    lacking = {**VERSIONS, "interfaces": {"reviews_version": "1.3"},
               "commands": ["decide", "inspect", "resume", "reviews", "run"]}
    core = core_of(versions=lacking)
    assert core["status"] == "problem"
    assert "result_version None (1.1)" in core["message"] and "stop (-)" in core["message"]
    assert "step_version None (1.0)" in core["message"] and "plan (-)" in core["message"]

    newer = {**VERSIONS, "interfaces": {**VERSIONS["interfaces"], "reviews_version": "1.7",
                                        "result_version": "1.9"}}
    assert core_of(versions=newer)["status"] == "ok"         # a later 1.x only adds

    other = {**VERSIONS, "interfaces": {**VERSIONS["interfaces"], "reviews_version": "2.0"}}
    core = core_of(versions=other)
    assert core["status"] == "problem" and "reviews_version 2.0 (1.3)" in core["message"]
    assert "custom_nodes" in core["action"]                  # it is the extension that is old

    core = core_of(versions="this is not JSON", plain="", plain_code=1)
    assert core["status"] == "problem" and core["versions"]["core"] is None


def test_the_real_pipeline_through_a_real_process_is_new_enough(place: dict) -> None:
    """Not a stand-in: this Python and `python -m modularcharacter versions` of
    the repository, started as the extension starts them."""
    result = check(write(place, python=sys.executable, pythonpath=str(REPO / "src")))
    found = by_id(result)
    assert found["python"]["status"] == "ok" and found["core"]["status"] == "ok", found
    assert found["pythonpath"]["status"] == "ok"
    assert result["versions"]["python"] == ".".join(str(n) for n in sys.version_info[:3])
    assert result["versions"]["core"] == __version__
    assert result["versions"]["core_interfaces"] == {
        "reviews_version": REVIEWS_VERSION, "result_version": run_cli.RESULT_VERSION,
        "step_version": cli.STEP_VERSION, "run_report_version": run_cli.SCHEMA_VERSION,
        "marker_version": running.MARKER_VERSION, "stop_version": running.STOP_VERSION}
    assert result["ok"] is True

    found = by_id(check(write(place, python=sys.executable,
                              pythonpath=str(place["base"] / "no-src"),
                              cwd=str(place["base"] / "no-folder"))))
    assert found["pythonpath"]["status"] == "warning" and found["cwd"]["status"] == "problem"
    assert found["core"]["status"] == "problem"              # it cannot be started there


# --- Blender (a stand-in: Blender itself is never started here) ----------------------------

def test_blender_is_looked_for_as_the_pipeline_looks_for_it(place: dict, tmp_path: Path) -> None:
    blender = place["values"]["blender"]
    found = by_id(check(write(place)))["blender"]
    assert found["status"] == "ok" and "설정의 blender" in found["message"]

    # Without the setting: BLENDER_BIN, then PATH.
    result = check({**write(place, blender=None), "BLENDER_BIN": blender}, call=QUICK)
    assert by_id(result)["blender"]["status"] == "ok"
    assert "BLENDER_BIN" in by_id(result)["blender"]["message"]
    assert result["settings"]["blender"] == blender
    assert result["settings"]["blender_from"] == "BLENDER_BIN"
    asked = []

    def on_path(name: str) -> str | None:
        asked.append(name)
        return blender if name == "blender" else None

    result = check(write(place, blender=None), which=on_path, call=QUICK)
    assert asked == ["blender"] and result["settings"]["blender_from"] == "PATH"
    assert result["versions"]["blender"] == "4.2.1"
    # The setting comes before the variable.
    other = tmp_path / "other" / "blender.exe"
    result = check({**write(place), "BLENDER_BIN": str(other)}, call=QUICK)
    assert result["settings"]["blender_from"] == "settings"

    result = check(write(place, blender=None), call=QUICK)
    found = by_id(result)["blender"]
    assert found["status"] == "problem" and "blender" in found["action"]
    assert result["settings"]["blender"] is None and result["settings"]["blender_from"] is None
    assert result["ok"] is False

    found = by_id(check(write(place, blender=str(other)), call=QUICK))["blender"]
    assert found["status"] == "problem" and str(other) in found["message"]
    # As the pipeline: a BLENDER_BIN that names no file is not passed over for PATH.
    found = by_id(check({**write(place, blender=None), "BLENDER_BIN": str(other)},
                        which=on_path, call=QUICK))["blender"]
    assert found["status"] == "problem" and "BLENDER_BIN" in found["message"]

    odd = program(tmp_path / "odd", "blender", "print('Something else 1.0')\n")
    result = check(write(place, blender=str(odd)))
    found = by_id(result)["blender"]
    assert found["status"] == "warning" and "Something else 1.0" in found["detail"]
    assert result["versions"]["blender"] is None and result["ok"] is True


def test_a_blender_that_does_not_answer_in_time_is_ended_and_only_its_version_is_unknown(
    place: dict, tmp_path: Path, monkeypatch,
) -> None:
    """The stand-in sleeps; the check ends it, with what it started, and goes on."""
    mark = tmp_path / "started.txt"
    slow = program(tmp_path / "slow", "blender",
                   "import os, sys, time\n"
                   f"open({str(mark)!r}, 'w').write(str(os.getpid()))\n"
                   "time.sleep(120)\n")
    monkeypatch.setattr(setup_check, "BLENDER_SECONDS", 3)
    began = time.monotonic()
    result = check(write(place, blender=str(slow)))
    assert time.monotonic() - began < 60
    found = by_id(result)["blender"]
    assert found["status"] == "ok" and "3" in found["message"]
    assert result["versions"]["blender"] is None and result["ok"] is True
    pid = int(mark.read_text())
    for _ in range(100):
        if not running.pid_alive(pid):
            break
        time.sleep(0.1)
    assert not running.pid_alive(pid)


# --- the folders ---------------------------------------------------------------------------

def test_every_root_is_checked_as_it_was_written(place: dict, monkeypatch) -> None:
    base = place["base"]
    a_file = base / "a-file.txt"
    a_file.write_text("x", encoding="utf-8")
    second = base / "second-out"
    second.mkdir()
    environ = write(place, output_roots=["relative/out", str(place["out"]),
                                         str(base / "missing"), str(a_file), str(second),
                                         str(place["out"])],
                    input_roots=[str(place["characters"]), "", "  "])
    result = check(environ, call=QUICK)
    assert {key: value for key, value in statuses(result).items() if "_root." in key} == {
        "output_root.0": "problem", "output_root.1": "ok", "output_root.2": "problem",
        "output_root.3": "problem", "output_root.4": "ok", "output_root.5": "ok",
        "input_root.0": "ok", "input_root.1": "problem", "input_root.2": "problem"}
    found = by_id(result)
    assert "relative/out" in found["output_root.0"]["message"]
    assert "절대 경로" in found["output_root.0"]["message"]
    assert "폴더가 없어서" in found["output_root.2"]["message"]
    assert "폴더가 아니어서" in found["output_root.3"]["message"]
    assert result["settings"]["output_roots"][0] == "relative/out"
    assert result["ok"] is False and result["configured"] is True
    # What the settings use is what `load` keeps, and a node names an output
    # root by its number among those: the check says that number.
    assert load(environ).output_roots == (place["out"], second)
    assert "번호(output_root)는 0입니다" in found["output_root.1"]["message"]
    assert "번호(output_root)는 1입니다" in found["output_root.4"]["message"]
    assert "번호(output_root)는 0입니다" in found["output_root.5"]["message"]   # named twice
    assert list(place["out"].iterdir()) == [] and list(second.iterdir()) == []

    # A list that holds something that is no text is not used at all, as `load` has it.
    environ = write(place, output_roots=[str(place["out"]), 7])
    result = check(environ, call=QUICK)
    found = by_id(result)
    assert found["output_roots"]["status"] == "problem" and "output_root.0" not in found
    assert load(environ).output_roots == () and result["configured"] is False
    environ = write(place, output_roots="one folder is not a list " + str(place["out"]))
    assert by_id(check(environ, call=QUICK))["output_root.0"]["status"] == "problem"

    # A home folder that cannot be known leaves the path as written; nothing raises.
    def no_home(self):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "expanduser", no_home)
    environ = write(place, output_roots=["~/out"], input_roots=["~somebody/characters"])
    assert load(environ).output_roots == () and len(load(environ).problems) == 2
    found = by_id(check(environ, call=QUICK))
    assert found["output_root.0"]["status"] == "problem"
    assert found["input_root.0"]["status"] == "problem"
    monkeypatch.undo()

    # A folder that cannot be written to or read (the refusal is a stand-in for the system's).
    def refuse(*given, **named):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(setup_check.tempfile, "mkstemp", refuse)
    monkeypatch.setattr(setup_check.os, "scandir", refuse)
    found = by_id(check(write(place), call=QUICK))
    assert found["output_root.0"]["status"] == "problem"
    assert "만들 수 없습니다" in found["output_root.0"]["message"]
    assert "Permission denied" in found["output_root.0"]["detail"]
    assert found["input_root.0"]["status"] == "problem"
    assert "읽을 수 없습니다" in found["input_root.0"]["message"]
    monkeypatch.undo()

    found = by_id(check(write(place, output_roots=[], input_roots=[]), call=QUICK))
    assert found["output_roots"]["status"] == "problem"
    assert found["input_roots"]["status"] == "warning"
    assert "comfyui_folder" not in found                     # there is no root to place


def test_an_output_root_inside_an_input_root_or_inside_comfyui_is_warned_about(
    place: dict,
) -> None:
    base = place["base"]
    inner = place["characters"] / "out"
    inner.mkdir()
    comfy = base / "ComfyUI"
    installed = comfy / "custom_nodes" / "modularcharacter_review"
    inside = comfy / "output" / "characters"
    inside.mkdir(parents=True)
    installed.mkdir(parents=True)
    environ = write(place, output_roots=[str(place["out"]), str(inner), str(inside),
                                         str(place["characters"])])
    result = check(environ, call=QUICK, installed=installed)
    found = by_id(result)
    assert found["output_root.1.in_input"]["status"] == "warning"
    assert str(place["characters"]) in found["output_root.1.in_input"]["message"]
    assert found["output_root.3.in_input"]["status"] == "warning"      # the same folder
    assert found["output_root.2.in_comfyui"]["status"] == "warning"
    assert str(comfy) in found["output_root.2.in_comfyui"]["message"]
    assert "output_root.0.in_input" not in found and "output_root.0.in_comfyui" not in found
    assert "comfyui_folder" not in found
    assert result["comfyui"]["folder"] == str(comfy)
    assert result["ok"] is True                              # warnings are not problems
    assert result["counts"]["warning"] == 3

    # Not under `custom_nodes`: where ComfyUI is cannot be known, and that is said.
    found = by_id(check(environ, call=QUICK, installed=base / "integrations" / "modularcharacter_review"))
    assert found["comfyui_folder"]["status"] == "not_checked"
    assert not any(key.endswith("in_comfyui") for key in found)
    assert setup_check.comfy_folder_of(installed) == comfy
    assert setup_check.comfy_folder_of(PACKAGE) is None


# --- who can reach the routes --------------------------------------------------------------

def test_allow_remote_and_the_addresses_comfyui_listens_on_are_explained(place: dict) -> None:
    def reach(allow: bool, comfy: dict | None) -> dict:
        found = by_id(check(write(place, allow_remote=allow), comfy=comfy, call=QUICK))
        return {"allow_remote": found["allow_remote"], "listen": found["listen"]}

    closed = reach(False, None)
    assert closed["allow_remote"]["status"] == "ok"
    assert closed["listen"]["status"] == "not_checked"
    opened = reach(True, None)
    assert opened["allow_remote"]["status"] == "warning"
    assert "승인을 기록" in opened["allow_remote"]["message"]
    assert "false" in opened["allow_remote"]["action"]

    for listen in ("127.0.0.1", "127.0.0.1,::1", " 127.0.0.2 "):
        found = reach(False, {"listen": listen, "port": 8188, "version": "0.3.75"})
        assert found["listen"]["status"] == "ok", listen
        assert "이 컴퓨터에서만" in found["listen"]["message"]
    for listen in ("0.0.0.0,::", "192.168.0.5", "127.0.0.1,192.168.0.5", "studio-pc"):
        found = reach(False, {"listen": listen, "port": 8000, "version": None})
        assert found["listen"]["status"] == "ok", listen     # closed all the same
        assert "403" in found["listen"]["message"]
        assert "http://localhost:8000" in found["listen"]["message"]
        found = reach(True, {"listen": listen, "port": 8000, "version": None})
        assert found["listen"]["status"] == "warning", listen
    for nothing in ({}, {"listen": None}, {"listen": ""}, {"listen": 7}):
        assert reach(False, nothing)["listen"]["status"] == "not_checked"

    result = check(write(place), call=QUICK, comfy={"listen": "0.0.0.0,::", "port": 8188,
                                                    "version": "0.3.75"})
    assert result["versions"]["comfyui"] == "0.3.75"
    assert result["comfyui"]["listen"] == "0.0.0.0,::" and result["comfyui"]["port"] == 8188


def test_what_comfyui_says_of_itself_is_read_when_comfyui_is_there() -> None:
    """Stand-ins for `server`, `aiohttp`, `comfyui_version` and `comfy.cli_args`,
    with the names read in ComfyUI's source. This shows that `__init__.py`
    wires them; it does not show that a ComfyUI of any version has them."""
    table = FakeTable()
    server = types.ModuleType("server")
    server.PromptServer = types.SimpleNamespace(instance=types.SimpleNamespace(routes=table))
    aiohttp = types.ModuleType("aiohttp")
    aiohttp.web = FakeWeb
    comfyui_version = types.ModuleType("comfyui_version")
    comfyui_version.__version__ = "0.3.75"
    cli_args = types.ModuleType("comfy.cli_args")
    cli_args.args = types.SimpleNamespace(listen="0.0.0.0,::", port=8000)
    comfy = types.ModuleType("comfy")
    comfy.cli_args = cli_args
    fakes = {"server": server, "aiohttp": aiohttp, "comfyui_version": comfyui_version,
             "comfy": comfy, "comfy.cli_args": cli_args}
    kept = {name: sys.modules.get(name) for name in fakes}
    assert routes.COMFY is None and extension.ROUTES_ADDED == []
    sys.modules.update(fakes)
    try:
        importlib.reload(extension)
        assert routes.COMFY == {"version": "0.3.75", "listen": "0.0.0.0,::", "port": 8000}
        assert len(extension.ROUTES_ADDED) == 8
        assert "GET /modularcharacter/review/check" in extension.ROUTES_ADDED
        # A ComfyUI without one of them: that part is unknown and nothing fails.
        del sys.modules["comfyui_version"]
        sys.modules["comfyui_version"] = None                # makes the import fail
        cli_args.args = types.SimpleNamespace(listen=["a list"], port="8188")
        importlib.reload(extension)
        assert routes.COMFY == {"version": None, "listen": None, "port": None}
    finally:
        for name, module in kept.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module
        routes.COMFY = None
        importlib.reload(extension)
    assert routes.COMFY is None and extension.ROUTES_ADDED == []
    assert "server" not in sys.modules


# --- the route -----------------------------------------------------------------------------

def routes_with(settings: Settings, checker=None, refusals=None) -> ReviewRoutes:
    return ReviewRoutes(lambda: settings, in_process, service.ResumeJobs(), service.Pictures(),
                        service.Tails(), checker, refusals or routes.Refusals())


def test_the_check_route_answers_the_same_checks_and_takes_nothing_from_the_request(
    place: dict,
) -> None:
    served = ReviewRoutes(lambda: load(place["environ"]), in_process, service.ResumeJobs(),
                          service.Pictures(), service.Tails(),
                          lambda settings: setup_check.run(settings, place["environ"],
                                                           which=nowhere, call=QUICK))
    assert ("get", "/modularcharacter/review/check", served.check) in served.table()
    reply = served.check(call())
    assert reply.status == 200 and reply.body["ok"] is True
    assert statuses(reply.body)["core"] == "ok"
    # Nothing of a request is looked at: there is no way to name a path.
    elsewhere = str(place["base"] / "elsewhere")
    asked = served.check(call({"path": elsewhere, "python": elsewhere, "root": elsewhere,
                               "settings": elsewhere}))
    assert asked.status == 200 and json.dumps(elsewhere)[1:-1] not in json.dumps(asked.body)
    assert statuses(asked.body) == statuses(reply.body)
    # Guarded as every reading route is.
    for attempt, rule in ((call(peer="192.168.0.7"), "peer"),
                          (call(host="studio-pc:8188"), "host"),
                          (call(origin="http://evil.example"), "origin"),
                          (call(sec_fetch_site="cross-site"), "site"),
                          (call(x_modularcharacter_review=None), "header")):
        refused = served.check(attempt)
        assert refused.status == 403 and refused.body["reason"] == "forbidden"
        assert refused.body["detail"] == rule and "checks" not in refused.body
    # It is a GET and changes no setting: the file is as it was.
    assert json.loads(place["file"].read_text(encoding="utf-8")) == place["values"]

    # Through the server side, as registered.
    table = FakeTable()
    routes.register(table, FakeWeb, served)
    handler = table.added[("get", "/modularcharacter/review/check")]
    import asyncio

    answer = asyncio.run(handler(FakeRequest(
        "GET", ("127.0.0.1", 50000), {"Host": HOST, "X-ModularCharacter-Review": "1"})))
    assert answer["status"] == 200 and answer["json"]["ok"] is True
    assert answer["headers"]["Cache-Control"] == "no-store"
    answer = asyncio.run(handler(FakeRequest(
        "GET", ("192.168.0.7", 50000), {"Host": HOST, "X-ModularCharacter-Review": "1"})))
    assert answer["status"] == 403 and answer["json"]["detail"] == "peer"


def test_the_default_checker_is_the_setup_check_with_what_comfyui_said(
    place: dict, monkeypatch,
) -> None:
    seen = {}

    def stand_in(settings, environ=None, **named):
        seen.update(settings=settings, **named)
        return {"ok": True, "checks": []}

    monkeypatch.setattr(setup_check, "run", stand_in)
    monkeypatch.setattr(routes, "COMFY", {"version": "0.3.75", "listen": "127.0.0.1",
                                          "port": 8188})
    settings = load(place["environ"])
    served = ReviewRoutes(lambda: settings, in_process)
    assert served.check(call()).body == {"ok": True, "checks": []}
    assert seen == {"settings": settings, "comfy": {"version": "0.3.75",
                                                    "listen": "127.0.0.1", "port": 8188}}


def test_checks_asked_for_at_once_start_the_programs_once(place: dict, monkeypatch) -> None:
    import threading

    # A clock that counts how often it was read, so that the test knows when
    # every waiting call has asked.
    readings, counted = [0], threading.Lock()

    def clock() -> float:
        with counted:
            readings[0] += 1
            return float(readings[0])

    monkeypatch.setattr(routes, "time", types.SimpleNamespace(monotonic=clock))
    started, release, calls = threading.Event(), threading.Event(), []

    def slow(settings):
        calls.append(len(calls))
        started.set()
        assert release.wait(30)
        return {"ok": True, "checks": [], "number": calls[-1]}

    served = routes_with(load(place["environ"]), checker=slow)
    replies: list = []
    first = threading.Thread(target=lambda: replies.append(served.check(call())))
    first.start()
    assert started.wait(30)                  # the clock was read twice: asked, began
    others = [threading.Thread(target=lambda: replies.append(served.check(call())))
              for _ in range(5)]
    for thread in others:
        thread.start()
    for _ in range(3000):
        if readings[0] >= 7:                 # and once by each of the five
            break
        time.sleep(0.01)
    assert readings[0] == 7
    release.set()
    for thread in [first, *others]:
        thread.join(30)
    # The five that came while the first worked waited for one more check
    # between them (it began after they asked), not for five.
    assert len(replies) == 6 and len(calls) == 2
    assert sorted(reply.body["number"] for reply in replies) == [0, 1, 1, 1, 1, 1]
    # A call that comes later is a new check: "check again" is never answered from before.
    assert served.check(call()).body["number"] == 2


# --- a refusal says which rule, in the reply and in the log --------------------------------

def test_a_refusal_names_its_rule_and_nothing_the_caller_did_not_send(place: dict) -> None:
    settings = load(place["environ"])
    served = routes_with(settings)
    body = {"root": 0, "run": "run-0123456789abcdef"}
    cases = [(call(body=body, peer="192.168.0.7"), "peer"),
             (call(body=body, peer=None), "peer"),
             (call(body=body, host="evil.example:8188"), "host"),
             (call(body=body, host=None), "host"),
             (call(body=body, origin="http://evil.example"), "origin"),
             (call(body=body, origin="null"), "origin"),
             (call(body=body, sec_fetch_site="same-site"), "site"),
             (call(body=body, x_modularcharacter_review=None), "header"),
             (call(body=body, content_type="text/plain"), "content_type"),
             # The first rule that refuses is the one named.
             (call(body=body, peer="10.0.0.1", host="evil.example", content_type="text/plain"),
              "peer")]
    for attempt, rule in cases:
        for handler in (served.decision, served.resume, served.stop):
            reply = handler(attempt)
            assert reply.status == 403, rule
            assert reply.body["status"] == "error" and reply.body["reason"] == "forbidden"
            assert reply.body["detail"] == rule and rule in routes.RULES
            assert set(reply.body) == {"status", "reason", "message", "detail"}
            # Nothing of this machine: no path, no setting, no address but the caller's own.
            said = json.dumps(reply.body)
            assert json.dumps(str(place["base"]))[1:-1] not in said
            assert "127.0.0.1" not in said and "localhost" not in said.replace(
                "`localhost`", "")
    # The picture needs no header (an <img> cannot send one) and is still held to the others.
    picture = {"root": 0, "run": "run-0123456789abcdef", "request": "review-" + "0" * 16,
               "name": "x.png"}
    assert served.picture(call(picture, x_modularcharacter_review=None)).status == 404
    assert served.picture(call(picture, peer="192.168.0.7")).body["detail"] == "peer"
    # Other errors have no such field.
    missing = served.reviews(call({"root": 0, "run": "run-0123456789abcdef"}))
    assert missing.status == 404 and "detail" not in missing.body
    assert service.Problem("x", "y", 400).body() == {"status": "error", "reason": "x",
                                                     "message": "y"}
    # With remote calls allowed the first two rules are lifted and the others stand.
    opened = routes_with(Settings(output_roots=settings.output_roots, python=settings.python,
                                  allow_remote=True))
    far = {"peer": "192.168.0.7", "host": "studio-pc:8188"}
    assert opened.runs(call(**far)).status == 200
    assert opened.runs(call(**far, origin="http://evil.example")).body["detail"] == "origin"
    assert opened.runs(call(**far, x_modularcharacter_review=None)).body["detail"] == "header"


def test_a_refusal_is_logged_on_one_line_and_a_flood_of_them_is_not(place: dict, caplog) -> None:
    now = [1000.0]
    refusals = routes.Refusals(limit=3, seconds=60, clock=lambda: now[0])
    served = routes_with(load(place["environ"]), refusals=refusals)
    logger = logging.getLogger(routes.__name__)
    with caplog.at_level(logging.WARNING, logger=logger.name):
        hostile = Call(method="POST", path="/api/modularcharacter/review/decision",
                       peer="192.168.0.7",
                       headers={"host": "evil.example\r\nInjected: line", "origin": "x" * 500,
                                routes.HEADER: "1"}, content_type="text/plain", text="{}")
        assert served.decision(hostile).status == 403
        [record] = caplog.records
        line = record.getMessage()
        assert record.levelno == logging.WARNING and "\n" not in line and "\r" not in line
        assert "rule: peer" in line and "'192.168.0.7'" in line
        assert "/api/modularcharacter/review/decision" in line and "POST" in line
        assert "\\r\\nInjected" in line                       # shown, not obeyed
        assert "x" * 81 not in line                          # and cut short
        # No more than three lines in a minute, however many are refused.
        for _ in range(50):
            assert served.runs(call(peer="10.0.0.1")).status == 403
        assert len(caplog.records) == 3
        # An answered request is not logged, nor is an error that is no refusal.
        assert served.runs(call()).status == 200
        assert served.reviews(call({"root": 0, "run": "nothing"})).status == 404
        assert len(caplog.records) == 3
        # A minute later the next is written, with how many were left out.
        now[0] += 61
        assert served.runs(call(host="studio-pc")).status == 403
        assert len(caplog.records) == 4
        last = caplog.records[-1].getMessage()
        assert "rule: host" in last and "48 refusals before this were not logged" in last
        assert served.runs(call(host="studio-pc")).status == 403
        assert "not logged" not in caplog.records[-1].getMessage()
    # The routes of the package log through the limiter they share.
    assert ReviewRoutes()._refusals is routes.REFUSALS


def test_call_of_keeps_the_path_for_the_log() -> None:
    import asyncio

    request = FakeRequest("GET", ("127.0.0.1", 5), {"Host": HOST})
    assert asyncio.run(routes.call_of(request)).path == ""    # a request without one
    request.path = "/api/modularcharacter/review/runs"
    assert asyncio.run(routes.call_of(request)).path == "/api/modularcharacter/review/runs"


# --- the command for a terminal ------------------------------------------------------------

def script(folder: Path, *arguments: str, environ: dict | None = None
           ) -> subprocess.CompletedProcess:
    """`python check.py ...` as a real process, with this Python."""
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith(PREFIX) and name not in ("BLENDER_BIN", "PYTHONPATH")}
    environment.update({"PYTHONIOENCODING": "utf-8", **(environ or {})})
    return subprocess.run([sys.executable, str(folder / "check.py"), *arguments],
                          capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL,
                          timeout=180, check=False, env=environment, cwd=str(folder.parent))


def test_check_py_prints_the_checks_in_korean_and_exits_by_the_result(place: dict) -> None:
    """Through a real process: `python check.py <settings.json>`, the real
    Python and pipeline of the repository, a stand-in for Blender."""
    write(place, python=sys.executable, pythonpath=str(REPO / "src"))
    done = script(PACKAGE, str(place["file"]))
    assert done.returncode == 0, done.stdout + done.stderr
    printed = done.stdout.splitlines()
    assert printed[0] == f"ModularCharacter 검토 확장 {version.VERSION}: 설정 점검"
    assert f"[정상] 설정 파일을 읽었습니다: {place['file']}" in printed
    assert any(line.startswith("[정상] ModularCharacter " + __version__) for line in printed)
    assert any(line.startswith("[정상] Blender 4.2.1") for line in printed)
    assert any(line.startswith("[확인 안 함] ComfyUI가 어느 주소") for line in printed)
    assert printed[-1].startswith("문제는 없습니다.")
    assert done.stderr == ""

    # A problem: exit code 1, with what to do under it.
    write(place, python=sys.executable, pythonpath=str(REPO / "src"),
          output_roots=[str(place["base"] / "missing")])
    done = script(PACKAGE, str(place["file"]))
    assert done.returncode == 1, done.stdout + done.stderr
    printed = done.stdout.splitlines()
    at = next(index for index, line in enumerate(printed) if line.startswith("[문제] output_roots[0]"))
    assert printed[at + 1].startswith("    할 일: ")
    assert printed[-1].startswith("문제 1개")

    # `--json`: the object the route sends, in ASCII.
    done = script(PACKAGE, str(place["file"]), "--json")
    assert done.returncode == 1 and done.stdout.isascii()
    result = json.loads(done.stdout)
    assert result["ok"] is False and statuses(result)["output_root.0"] == "problem"
    assert result["versions"]["core"] == __version__

    # The settings file a variable names, and no file at all.
    done = script(PACKAGE, "--json", environ={PREFIX + "SETTINGS": str(place["file"])})
    assert json.loads(done.stdout)["settings"]["file"] == str(place["file"])
    done = script(PACKAGE, str(place["base"] / "no-settings.json"))
    assert done.returncode == 1 and "[문제] 설정 파일이 없습니다" in done.stdout
    assert script(PACKAGE, "--no-such-option").returncode == 2


def test_check_py_runs_from_a_copy_under_custom_nodes_whatever_the_folder_is_called(
    place: dict,
) -> None:
    """A copy of the package as a person would install it by hand, under a
    `custom_nodes` folder and by another name. Through a real process. There is
    no ComfyUI in that folder: this shows that the script finds its package and
    where it lies, not that ComfyUI loads it."""
    import shutil

    comfy = place["base"] / "ComfyUI"
    copy = comfy / "custom_nodes" / "modularcharacter-review-copy"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns(
        "__pycache__", "settings.json"))
    inside = comfy / "output" / "mc"
    inside.mkdir(parents=True)
    values = {**place["values"], "python": sys.executable, "pythonpath": str(REPO / "src"),
              "output_roots": [str(inside)]}
    # No argument: the settings.json beside the script.
    (copy / "settings.json").write_text(json.dumps(values), encoding="utf-8")
    done = script(copy, "--json")
    assert done.returncode == 0, done.stdout + done.stderr
    result = json.loads(done.stdout)
    assert result["settings"]["file"] == str(copy / "settings.json")
    assert result["comfyui"]["folder"] == str(comfy)
    assert statuses(result)["output_root.0.in_comfyui"] == "warning"
    assert statuses(result)["core"] == "ok" and result["versions"]["comfyui"] is None
    done = script(copy)
    assert done.returncode == 0 and "[주의] 출력 폴더" in done.stdout
    assert list(inside.iterdir()) == []


def test_the_lines_for_a_terminal_show_action_and_detail_under_a_check() -> None:
    result = {"ok": False, "versions": {"extension": "9.9.9"},
              "counts": {"ok": 1, "warning": 2, "problem": 1, "not_checked": 3},
              "checks": [
                  {"id": "a", "status": "ok", "message": "좋음", "action": None, "detail": None},
                  {"id": "b", "status": "problem", "message": "나쁨", "action": "고치세요",
                   "detail": "first\nsecond"}]}
    assert setup_check.lines(result) == [
        "ModularCharacter 검토 확장 9.9.9: 설정 점검", "",
        "[정상] 좋음", "[문제] 나쁨", "    할 일: 고치세요", "    프로그램의 말: first",
        "    프로그램의 말: second", "",
        "문제 1개, 주의 2개, 확인하지 않은 것 3개. 문제를 고친 뒤 다시 점검하세요."]
