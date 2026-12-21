"""File identity helpers."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

_CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    """Return the SHA-256 of a file as lowercase hex, reading it in chunks."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


MIN_FBX_VERSION = 7100  # FBX 7.1 (2011); Blender's standard importer refuses anything older
_FBX_BINARY_MAGIC = b"Kaydara FBX Binary  \x00"


def fbx_version(path: Path) -> int | None:
    """The version an FBX file declares, such as 7400 for 7.4; None when it states none.

    Binary files carry it after a fixed header, ASCII files as `FBXVersion: 7400`
    near the top.
    """
    with Path(path).open("rb") as stream:
        head = stream.read(4096)
    if head.startswith(_FBX_BINARY_MAGIC):
        start = len(_FBX_BINARY_MAGIC) + 2
        return int.from_bytes(head[start:start + 4], "little") if len(head) >= start + 4 else None
    match = re.search(rb"FBXVersion:\s*(\d+)", head)
    return int(match.group(1)) if match else None


def old_fbx_reason(path: Path) -> str | None:
    """Why Blender's standard FBX importer cannot read this file; None when it can.

    Such a file is read with Blender's newer importer instead, where the Blender
    in use has one (adapters/blender/scene.py).
    """
    with Path(path).open("rb") as stream:
        binary = stream.read(len(_FBX_BINARY_MAGIC)) == _FBX_BINARY_MAGIC
    version = fbx_version(path)
    if not binary:
        return "it is an ASCII FBX file" + (
            f" (version {version // 1000}.{version % 1000 // 100})" if version else "")
    if version is not None and version < MIN_FBX_VERSION:
        return f"it is FBX version {version // 1000}.{version % 1000 // 100} ({version})"
    return None
