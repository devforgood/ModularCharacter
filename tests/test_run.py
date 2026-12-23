"""The parts of `modularcharacter run` that need no Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.cli import main
from modularcharacter.run_cli import run_id, unchanged


def test_the_same_inputs_name_and_mode_are_the_same_run() -> None:
    first = run_id(["a" * 64, "b" * 64], "Hero", None)
    assert first == run_id(["a" * 64, "b" * 64], "Hero", None) and first.startswith("run-")
    assert len({first, run_id(["b" * 64, "a" * 64], "Hero", None),     # the first gives the rig
                run_id(["a" * 64, "b" * 64], "Other", None),
                run_id(["a" * 64, "b" * 64], "Hero", "materials")}) == 4


def test_a_missing_input_is_bad_input_and_leaves_nothing(tmp_path: Path, capsys) -> None:
    assert main(["run", str(tmp_path / "nothing.fbx"), "--output-root", str(tmp_path)]) == 2
    assert "Input not found" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_a_workspace_is_reused_only_as_extraction_left_it(tmp_path: Path) -> None:
    settings = {"extraction": {"mode": "objects"}}
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "part.json").write_text("{}", encoding="utf-8")
    digest = hashlib.sha256(b"{}").hexdigest()

    def manifest(**changes) -> None:
        document = {"source": {"sha256": "1" * 64}, "config": settings,
                    "tool": {"name": "modularcharacter", "version": __version__},
                    "files": {"parts/part.json": digest, "approvals.json": "0" * 64,
                              "segmentation/report.json": "0" * 64}}
        document.update(changes)
        (tmp_path / "manifest.json").write_text(json.dumps(document), encoding="utf-8")

    manifest()
    # What a person or a later command added does not make it another extraction.
    assert unchanged(tmp_path, "1" * 64, settings) is not None
    assert unchanged(tmp_path, "2" * 64, settings) is None                 # another source
    assert unchanged(tmp_path, "1" * 64, {"extraction": {"mode": "materials"}}) is None
    manifest(tool={"name": "modularcharacter", "version": "0.0.0"})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # another tool
    manifest(files={"parts/part.json": "f" * 64})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # a part changed
    manifest(files={"parts/part.json": digest, "parts/gone.blend": digest})
    assert unchanged(tmp_path, "1" * 64, settings) is None                 # a part missing
    (tmp_path / "manifest.json").unlink()
    assert unchanged(tmp_path, "1" * 64, settings) is None
