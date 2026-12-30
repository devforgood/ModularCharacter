"""Axes, unit and animation targets read without Blender."""
from __future__ import annotations

import struct
from pathlib import Path

import pytest

from modularcharacter.core.inspection.animation import animated
from modularcharacter.core.inspection.conventions import source_conventions
from modularcharacter.core.inspection.files import FBX_BINARY_MAGIC

Y_UP = {"UpAxis": 1, "UpAxisSign": 1, "FrontAxis": 2, "FrontAxisSign": 1, "CoordAxis": 0,
        "CoordAxisSign": 1, "OriginalUpAxis": 2, "OriginalUpAxisSign": 1,
        "UnitScaleFactor": 1.0, "OriginalUnitScaleFactor": 2.54}
Z_UP = Y_UP | {"UpAxis": 2, "FrontAxis": 1, "FrontAxisSign": -1, "OriginalUpAxis": -1,
               "UnitScaleFactor": 100.0}


def node(name: bytes, values: bytes, count: int, children: list, at: int, wide: bool) -> bytes:
    """An FBX node as it lies at offset `at`."""
    head = (24 if wide else 12) + 1 + len(name)
    body = values
    for child in children:
        body += child(at + head + len(body))
    if children:
        body += bytes(25 if wide else 13)
    return struct.pack("<QQQ" if wide else "<III", at + head + len(body), count,
                       len(values)) + bytes([len(name)]) + name + body


def text(value: str) -> bytes:
    return b"S" + struct.pack("<I", len(value)) + value.encode()


def setting(name: str, value: float, version: int):
    number = b"D" + struct.pack("<d", value) if isinstance(value, float) \
        else b"I" + struct.pack("<i", value)
    words = [name, "double", ""] + ([""] if version >= 7000 else [])
    return lambda at: node(b"P" if version >= 7000 else b"Property",
                           b"".join(map(text, words)) + number, len(words) + 1, [], at,
                           version >= 7500)


def binary(path: Path, settings: dict, version: int = 7400) -> Path:
    wide = version >= 7500
    values = [setting(name, value, version) for name, value in settings.items()]

    def block(at: int) -> bytes:
        return node(b"GlobalSettings", b"", 0, [lambda inner: node(
            b"Properties70" if version >= 7000 else b"Properties60", b"", 0, values, inner,
            wide)], at, wide)

    def other(at: int) -> bytes:
        return node(b"Model", text("Hips"), 1, [], at, wide)

    start = FBX_BINARY_MAGIC + b"\x1a\x00" + struct.pack("<I", version)
    start += node(b"FBXHeaderExtension", b"", 0, [other], len(start), wide)
    if version >= 7000:
        start += block(len(start))
    start += node(b"Objects", b"", 0, [other] if version >= 7000 else [other, block],
                  len(start), wide)
    path.write_bytes(start + bytes(25 if wide else 13))
    return path


def ascii_file(path: Path, settings: dict) -> Path:
    lines = [f'\t\tP: "{name}", "int", "Integer", "",{value}' for name, value in settings.items()]
    path.write_text("; FBX 7.4.0 project file\nDefinitions:  {\n\tObjectType: \"GlobalSettings\" {\n"
                    "\t\tCount: 1\n\t}\n}\nGlobalSettings:  {\n\tVersion: 1000\n\tProperties70:  {\n"
                    + "\n".join(lines) + "\n\t}\n}\nObjects:  {\n}\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("version", [6100, 7400, 7700, "ascii"])
def test_fbx_states_its_axes_and_unit(tmp_path: Path, version) -> None:
    def read(settings: dict) -> dict:
        path = tmp_path / "a.fbx"
        return source_conventions(ascii_file(path, settings) if version == "ascii"
                                  else binary(path, settings, version))

    assert read(Y_UP) == {
        "status": "stated", "up_axis": "+Y", "front_axis": "+Z", "handedness": "right",
        "unit_in_metres": 0.01, "reason": None,
        "original": {"up_axis": "+Z", "unit_in_metres": 0.0254}}
    turned = read(Z_UP)
    assert (turned["up_axis"], turned["front_axis"], turned["handedness"]) == (
        "+Z", "-Y", "right")
    assert turned["unit_in_metres"] == 1.0 and turned["original"]["up_axis"] is None
    assert read(Z_UP | {"FrontAxisSign": 1})["handedness"] == "left"


def test_fbx_that_says_only_part_of_it(tmp_path: Path) -> None:
    found = source_conventions(binary(tmp_path / "a.fbx", {"UpAxis": 1, "UpAxisSign": 1}))
    assert (found["status"], found["up_axis"], found["unit_in_metres"]) == ("stated", "+Y", None)
    assert found["reason"] == "The FBX file does not name its front axis and unit."
    assert found["original"] is None and found["handedness"] is None
    # Two axes in one direction are no frame.
    broken = source_conventions(binary(tmp_path / "b.fbx", Y_UP | {"FrontAxis": 1}))
    assert broken["handedness"] is None


def test_a_damaged_fbx_is_not_an_error(tmp_path: Path) -> None:
    path = binary(tmp_path / "whole.fbx", Y_UP)
    whole = path.read_bytes()
    assert source_conventions(path)["status"] == "stated"
    end = whole.index(b"OriginalUnitScaleFactor")
    for size in range(len(FBX_BINARY_MAGIC), end, 7):
        path.write_bytes(whole[:size])
        found = source_conventions(path)
        assert found["status"] == "not_stated" and found["up_axis"] is None, size
        assert found["reason"].startswith("The FBX file does not say: ")
    for name, content in (("empty", b""), ("words", b"not an FBX file\n"),
                          ("open", b"GlobalSettings: {\n")):
        path = tmp_path / f"{name}.fbx"
        path.write_bytes(content)
        assert source_conventions(path)["status"] == "not_stated"
    none = source_conventions(binary(tmp_path / "none.fbx", {}))
    assert none["reason"] == "The FBX file's global settings name neither."


def test_other_formats_fix_them_or_do_not_say() -> None:
    gltf = source_conventions(Path("a.GLB"))
    assert (gltf["status"], gltf["up_axis"], gltf["front_axis"], gltf["unit_in_metres"]) == (
        "fixed_by_format", "+Y", "+Z", 1.0)
    obj = source_conventions(Path("a.obj"))
    assert obj["status"] == "not_stated" and obj["up_axis"] is None and obj["reason"]
    blend = source_conventions(None, blend_unit=0.01)
    assert (blend["up_axis"], blend["unit_in_metres"], blend["reason"]) == ("+Z", 0.01, None)
    assert source_conventions(None)["reason"] == "The .blend file has no unit system."


def test_an_action_is_told_by_what_it_animates() -> None:
    found = animated([
        ('pose.bones["Hips"].location', 0.0, 2.0), ('pose.bones["Hips"].location', 1.0, 1.0),
        ('pose.bones["Hips"].scale', 1.0, 1.0), ('pose.bones["a\\"b"].rotation_euler', 0.0, 0.0),
        ('key_blocks["Smile"].value', 0.0, 1.0), ("location", 0.0, 0.0),
        ('pose.bones["Hips"]["ik"]', 0.0, 1.0), ("hide_render", 0.0, 1.0)])
    assert found == {
        "bones": [{"name": "Hips", "channels": ['["ik"]', "location", "scale"],
                   "keys_differ": True},
                  {"name": 'a"b', "channels": ["rotation_euler"], "keys_differ": False}],
        "shape_keys": [{"name": "Smile", "keys_differ": True}],
        "object_transforms": [{"channel": "location", "keys_differ": False}],
        "other_properties": [{"path": "hide_render", "keys_differ": True}]}
