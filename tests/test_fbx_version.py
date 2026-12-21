"""FBX files Blender cannot import are refused with a reason, before Blender starts."""

from __future__ import annotations

from pathlib import Path

import pytest

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import fbx_version, unreadable_fbx_reason


def binary(path: Path, version: int) -> Path:
    path.write_bytes(b"Kaydara FBX Binary  \x00\x1a\x00" + version.to_bytes(4, "little")
                     + b"\x00" * 64)
    return path


def test_version_of_binary_and_ascii_files(tmp_path: Path) -> None:
    assert fbx_version(binary(tmp_path / "new.fbx", 7700)) == 7700
    assert fbx_version(binary(tmp_path / "old.fbx", 6100)) == 6100
    text = tmp_path / "ascii.fbx"
    text.write_text("; FBX 7.4.0 project file\nFBXHeaderExtension:  {\n\tFBXVersion: 7400\n}\n")
    assert fbx_version(text) == 7400
    empty = tmp_path / "empty.fbx"
    empty.write_bytes(b"")
    assert fbx_version(empty) is None


def test_reasons(tmp_path: Path) -> None:
    assert unreadable_fbx_reason(binary(tmp_path / "new.fbx", 7100)) is None
    old = unreadable_fbx_reason(binary(tmp_path / "old.fbx", 6100))
    assert old is not None and "FBX version 6.1 (6100)" in old and "7.1 (7100)" in old
    text = tmp_path / "ascii.fbx"
    text.write_text("FBXVersion: 7400\n")
    assert "ASCII" in (unreadable_fbx_reason(text) or "")


@pytest.mark.parametrize("command", ["inspect", "pose", "extract"])
def test_an_old_fbx_is_refused_without_starting_blender(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = binary(tmp_path / "old.fbx", 6100)
    code = main([command, str(source), "--output-root", str(tmp_path / "out"),
                 "--blender", str(tmp_path / "no-such-blender")])
    assert code == 2
    assert "old.fbx cannot be read: it is FBX version 6.1 (6100)" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
