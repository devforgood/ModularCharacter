"""FBX files the standard importer cannot read are recognized, and read another way."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import run_blender

from modularcharacter.core.inspection.files import fbx_version, old_fbx_reason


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


def test_which_files_the_standard_importer_cannot_read(tmp_path: Path) -> None:
    assert old_fbx_reason(binary(tmp_path / "new.fbx", 7100)) is None
    assert old_fbx_reason(binary(tmp_path / "old.fbx", 6100)) == "it is FBX version 6.1 (6100)"
    text = tmp_path / "ascii.fbx"
    text.write_text("FBXVersion: 7400\n")
    assert old_fbx_reason(text) == "it is an ASCII FBX file (version 7.4)"
    text.write_text("; no version stated\n")
    assert old_fbx_reason(text) == "it is an ASCII FBX file"


IMPORT_BOTH_WAYS = """
import json, sys
from pathlib import Path
import bpy
sys.path.insert(0, sys.argv[-3])
from modularcharacter.adapters.blender.scene import import_asset, reset_to_empty_scene
source, result = Path(sys.argv[-2]), {}
for importer in ("standard", "new"):
    reset_to_empty_scene()
    note = import_asset(source, fbx_importer=importer)
    result[importer] = {"note": note, "objects": sorted(
        (o.type, o.name, len(o.data.vertices) if o.type == "MESH" else len(o.data.bones))
        for o in bpy.data.objects)}
reset_to_empty_scene()
try:
    import_asset(Path(sys.argv[-2]).with_name("empty.fbx"), fbx_importer="auto")
    result["empty"] = "imported"
except RuntimeError as error:
    result["empty"] = str(error)
Path(sys.argv[-1]).write_text(json.dumps(result))
"""


@pytest.mark.blender
def test_the_newer_importer_reads_the_same_objects(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """The path old files take, tried on a file both importers can read."""
    source = tmp_path / "humanoid_a.fbx"
    source.write_bytes((assets / "humanoid_a.fbx").read_bytes())
    binary(tmp_path / "empty.fbx", 6100)  # declares an old version and holds nothing
    script, out = tmp_path / "both.py", tmp_path / "out.json"
    script.write_text(IMPORT_BOTH_WAYS, encoding="utf-8")
    src = Path(__file__).resolve().parents[1] / "src"
    done = run_blender(blender, "--python", str(script), "--", str(src), str(source), str(out))
    assert out.is_file(), done.stdout + done.stderr
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["standard"]["note"] is None
    assert result["new"]["note"] == "Read with Blender's newer FBX importer."
    assert result["new"]["objects"] == result["standard"]["objects"] == [
        ["ARMATURE", "Rig", 19], ["MESH", "Body", 8]]
    assert "empty.fbx cannot be read" in result["empty"]
