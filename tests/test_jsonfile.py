"""A record is written whole or not at all."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

from modularcharacter import cli
from modularcharacter.core import jsonfile


def test_written_record_reads_back_and_leaves_nothing_else(tmp_path: Path) -> None:
    path = tmp_path / "deep" / "manifest.json"
    jsonfile.write_json(path, {"name": "갑옷", "parts": [1, 2]})
    assert json.loads(path.read_text(encoding="utf-8")) == {"name": "갑옷", "parts": [1, 2]}
    assert path.read_text(encoding="utf-8").endswith("]\n}\n")
    assert "갑옷" in path.read_text(encoding="utf-8")  # not escaped
    assert [entry.name for entry in path.parent.iterdir()] == ["manifest.json"]


def test_data_that_cannot_be_written_leaves_the_earlier_record(tmp_path: Path) -> None:
    path = tmp_path / "approvals.json"
    jsonfile.write_json(path, {"approvals": ["first"]})
    with pytest.raises(TypeError):
        jsonfile.write_json(path, {"approvals": [object()]})
    assert json.loads(path.read_text(encoding="utf-8")) == {"approvals": ["first"]}
    assert [entry.name for entry in tmp_path.iterdir()] == ["approvals.json"]


def test_failure_while_writing_leaves_the_earlier_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run stops between the text reaching the disk and the record taking its place."""
    path = tmp_path / "assembly-plan.json"
    jsonfile.write_json(path, {"status": "planned"})

    def stopped(source: object, target: object) -> None:
        raise OSError("stopped")

    monkeypatch.setattr(os, "replace", stopped)
    with pytest.raises(OSError, match="stopped"):
        jsonfile.write_json(path, {"status": "assembled"})
    assert json.loads(path.read_text(encoding="utf-8")) == {"status": "planned"}
    assert [entry.name for entry in tmp_path.iterdir()] == ["assembly-plan.json"]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses to replace an open file")
def test_a_record_another_program_holds_open_stays_as_it_was(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    jsonfile.write_json(path, {"status": "first"})
    with path.open(encoding="utf-8") as held:
        with pytest.raises(PermissionError):
            jsonfile.write_json(path, {"status": "second"})
        assert json.load(held) == {"status": "first"}
    assert [entry.name for entry in tmp_path.iterdir()] == ["manifest.json"]
    jsonfile.write_json(path, {"status": "second"})  # and is replaced once it is let go
    assert json.loads(path.read_text(encoding="utf-8")) == {"status": "second"}


def test_compact_form_for_large_arrays(tmp_path: Path) -> None:
    path = tmp_path / "labels.json"
    jsonfile.write_json(path, {"labels": [0, 1]}, indent=None)
    assert path.read_text(encoding="utf-8") == '{"labels": [0, 1]}\n'


def test_the_commands_write_their_records_this_way() -> None:
    assert cli.write_json is jsonfile.write_json


def test_only_job_files_are_written_directly() -> None:
    """A job file is read once by the process it is written for; any other JSON is a record."""
    source = Path(jsonfile.__file__).parents[1]
    direct = {(path.name, target) for path in source.rglob("*.py") for target in re.findall(
        r"(\S+)\.write_text\(\s*json\.dumps", path.read_text(encoding="utf-8"))}
    assert direct  # the pattern still finds the job files
    assert [found for found in sorted(direct) if "job" not in found[1]] == []
