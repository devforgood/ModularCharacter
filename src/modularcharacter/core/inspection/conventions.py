"""What a source file says about its own axes and unit. Standard library only.

Importers turn every file into Blender's frame and drop what the file said. FBX states
its axes and unit in its global settings, which are read here from the file itself;
glTF fixes them in its specification; OBJ says nothing. Nothing in the pipeline
converts by these values: they are recorded for whoever compares files.
"""
from __future__ import annotations

import re
import struct
from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO

from modularcharacter.core.inspection.files import FBX_BINARY_MAGIC

STATED, FIXED, NOT_STATED = "stated", "fixed_by_format", "not_stated"
# Settings are a few hundred bytes. More is a damaged file, not a longer list.
MAX_SETTINGS_BYTES = 1024 * 1024
MAX_NODES = 100_000
_SETTINGS = ("UpAxis", "UpAxisSign", "FrontAxis", "FrontAxisSign", "CoordAxis",
             "CoordAxisSign", "OriginalUpAxis", "OriginalUpAxisSign", "UnitScaleFactor",
             "OriginalUnitScaleFactor")
LEVELS = {("file", b"GlobalSettings"): "settings", ("file", b"Objects"): "objects",
          ("objects", b"GlobalSettings"): "settings"}
_ASCII_SETTING = re.compile(
    r'^\s*(?:P|Property):\s*"(' + "|".join(_SETTINGS) + r')"\s*,.*?([-+0-9.eE]+)\s*$')


class Unreadable(ValueError):
    """The file does not hold its settings where its format has them."""


def _exactly(stream: BinaryIO, count: int) -> bytes:
    data = stream.read(count)
    if len(data) != count:
        raise Unreadable("the file ends before its global settings do")
    return data


def _node(stream: BinaryIO, wide: bool) -> tuple[int, int, int, bytes] | None:
    """End offset, number and length of the properties and name of the node that starts
    here; None at the empty node that ends a list."""
    end, count, length = struct.unpack("<QQQ" if wide else "<III",
                                       _exactly(stream, 24 if wide else 12))
    name = _exactly(stream, _exactly(stream, 1)[0])
    if end == 0:
        return None
    if end < stream.tell() + length:
        raise Unreadable("a node of the file ends before it starts")
    return end, count, length, name


def _values(data: bytes, count: int) -> list[Any]:
    """The properties of a node, as far as settings use them: numbers and texts."""
    plain = {b"Y": "<h", b"C": "<?", b"I": "<i", b"F": "<f", b"D": "<d", b"L": "<q"}
    values, at = [], 0
    try:
        for _ in range(count):
            kind, at = data[at:at + 1], at + 1
            if kind in plain:
                values.append(struct.unpack_from(plain[kind], data, at)[0])
                at += struct.calcsize(plain[kind])
            elif kind in (b"S", b"R"):
                size = struct.unpack_from("<I", data, at)[0]
                values.append(data[at + 4:at + 4 + size].decode("utf-8", "replace"))
                at += 4 + size
            else:
                raise Unreadable("its global settings hold a value of an unknown kind")
    except struct.error as error:
        raise Unreadable("a value of its global settings is cut off") from error
    return values


def _binary_settings(path: Path) -> dict[str, float]:
    found: dict[str, float] = {}
    size = path.stat().st_size
    with path.open("rb") as stream:
        stream.seek(len(FBX_BINARY_MAGIC) + 2)
        wide = struct.unpack("<I", _exactly(stream, 4))[0] >= 7500
        seen = 0

        def walk(limit: int, level: str) -> bool:
            """Read the nodes up to `limit`; True once the settings were read. FBX 6 has
            them among the objects, FBX 7 beside them. No level is entered from itself, so
            a damaged file cannot nest without end."""
            nonlocal seen
            while stream.tell() < limit:
                node = _node(stream, wide)
                if node is None:
                    return False
                seen += 1
                if seen > MAX_NODES:
                    raise Unreadable("it has no global settings among its first nodes")
                end, count, length, name = node
                if end > limit:
                    raise Unreadable("a node of the file reaches past its end")
                below = (LEVELS.get((level, name)) if level != "settings"
                         else "values" if name.startswith(b"Properties") else None)
                if level == "values" and name in (b"P", b"Property"):
                    values = _values(_exactly(stream, length), count)
                    if len(values) > 1 and values[0] in _SETTINGS \
                            and isinstance(values[-1], int | float):
                        found[values[0]] = values[-1]
                elif below is not None:
                    if below == "settings" and end - stream.tell() > MAX_SETTINGS_BYTES:
                        raise Unreadable("its global settings are larger than settings can be")
                    stream.seek(length, 1)
                    if walk(end, below) or below == "settings":
                        return True
                stream.seek(end)
            return False

        if not walk(size, "file"):
            raise Unreadable("it has no global settings")
    return found


def _ascii_settings(path: Path) -> dict[str, float]:
    found: dict[str, float] = {}
    depth, inside = 0, False
    with path.open("r", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            text = line.strip()
            if not inside:
                inside = text.startswith("GlobalSettings:")
                if not inside:
                    continue
            elif match := _ASCII_SETTING.match(line):
                try:
                    found[match.group(1)] = float(match.group(2))
                except ValueError as error:
                    raise Unreadable(f"its {match.group(1)} is not a number") from error
                continue
            depth += text.count("{") - text.count("}")
            if depth <= 0 and "}" in text:
                return found
    raise Unreadable("it has no complete global settings")


def _axis(settings: Mapping[str, float], name: str) -> tuple[int, int] | None:
    """Which axis (0 to 2) and its sign; None when it is not given, as -1 says."""
    index, sign = settings.get(name), settings.get(name + "Sign", 1)
    return (int(index), int(sign)) if index in (0, 1, 2) and sign in (1, -1) else None


def _named(axis: tuple[int, int] | None) -> str | None:
    return None if axis is None else ("+" if axis[1] > 0 else "-") + "XYZ"[axis[0]]


def _handedness(right: tuple[int, int] | None, up: tuple[int, int] | None,
                front: tuple[int, int] | None) -> str | None:
    """Right when the coordinate axis, up and front follow each other as X, Y and Z do."""
    if right is None or up is None or front is None or len({right[0], up[0], front[0]}) < 3:
        return None
    turn = 1 if (up[0] - right[0]) % 3 == 1 else -1
    return "right" if turn * right[1] * up[1] * front[1] > 0 else "left"


def _metres(factor: float | None) -> float | None:
    """FBX gives its unit in centimetres."""
    return round(factor / 100.0, 12) if factor is not None and 0 < factor < float("inf") else None


def _record(status: str, *, up: str | None = None, front: str | None = None,
            handedness: str | None = None, metres: float | None = None,
            original: dict[str, Any] | None = None, reason: str | None = None
            ) -> dict[str, Any]:
    return {"status": status, "up_axis": up, "front_axis": front, "handedness": handedness,
            "unit_in_metres": metres, "original": original, "reason": reason}


def fbx_conventions(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as stream:
            binary = stream.read(len(FBX_BINARY_MAGIC)) == FBX_BINARY_MAGIC
        settings = _binary_settings(path) if binary else _ascii_settings(path)
    except Unreadable as error:
        return _record(NOT_STATED, reason=f"The FBX file does not say: {error}.")
    up, front, right = (_axis(settings, name) for name in ("UpAxis", "FrontAxis", "CoordAxis"))
    metres = _metres(settings.get("UnitScaleFactor"))
    if up is None and metres is None:
        return _record(NOT_STATED, reason="The FBX file's global settings name neither.")
    missing = [what for what, value in (("up axis", up), ("front axis", front),
                                        ("unit", metres)) if value is None]
    # What the file had before the program that wrote it converted it, where it says.
    original = {"up_axis": _named(_axis(settings, "OriginalUpAxis")),
                "unit_in_metres": _metres(settings.get("OriginalUnitScaleFactor"))}
    return _record(
        STATED, up=_named(up), front=_named(front), handedness=_handedness(right, up, front),
        metres=metres, original=original if any(original.values()) else None,
        reason=f"The FBX file does not name its {' and '.join(missing)}." if missing else None)


def source_conventions(path: Path | None, *, blend_unit: float | None = None) -> dict[str, Any]:
    """The axes and the unit of a source file. `blend_unit` is the length of a unit of an
    open .blend in metres, None where it has no unit system."""
    kind = path.suffix.lower() if path is not None else ".blend"
    if kind == ".fbx":
        return fbx_conventions(path)
    if kind in (".glb", ".gltf"):
        return _record(FIXED, up="+Y", front="+Z", handedness="right", metres=1.0)
    if kind == ".blend":
        return _record(FIXED, up="+Z", front="-Y", handedness="right", metres=blend_unit,
                       reason=None if blend_unit else "The .blend file has no unit system.")
    return _record(NOT_STATED, reason="An OBJ file names neither its axes nor its unit; "
                                      "Blender reads it as Y up and Z to the front.")
