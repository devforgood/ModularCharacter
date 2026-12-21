"""Textures taken from a list beside the asset instead of the paths in it."""
from __future__ import annotations

import hashlib
import json
import shutil
import struct
import zlib
from pathlib import Path

import pytest

from modularcharacter.cli import main

pytestmark = pytest.mark.blender


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def picture(path: Path, colour: tuple[int, int, int], size: int) -> None:
    """A PNG of one colour, written without a library."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    rows = (b"\0" + bytes(colour) * size) * size
    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


@pytest.fixture
def asset(assets: Path, tmp_path: Path) -> Path:
    folder = tmp_path / "in"
    (folder / "right").mkdir(parents=True)
    picture(folder / "right" / "Cloth.png", (200, 10, 10), 8)
    picture(folder / "right" / "Packed.png", (255, 128, 0), 16)
    return Path(shutil.copy(assets / "fixture.fbx", folder / "character.fbx"))


def extract(blender: str, asset: Path, root: Path) -> tuple[int, dict]:
    code = main(["extract", str(asset), "--output-root", str(root), "--blender", blender])
    name = "asset-" + hashlib.sha256(asset.read_bytes()).hexdigest()[:16]
    report = root / name / "inspection.json"
    return code, read(report) if report.is_file() else {}


def test_a_list_beside_the_asset_replaces_its_textures(
    blender: str, asset: Path, tmp_path: Path
) -> None:
    asset.with_suffix(".textures.json").write_text(json.dumps({
        "images": {"cloth_color.png": "right/Cloth.png"},
        "occlusion_roughness_metallic": "right/Packed.png"}), encoding="utf-8")
    code, report = extract(blender, asset, tmp_path / "out")
    assert code == 0
    sizes = {image["name"]: list(image["size"]) for image in report["images"]}
    assert sizes["Cloth.png"] == [8, 8] and sizes["Packed.png"] == [16, 16]
    assert not any("cloth_color" in name for name in sizes)
    assert any("character.textures.json" in warning for warning in report["warnings"])


def test_without_a_list_nothing_changes(blender: str, asset: Path, tmp_path: Path) -> None:
    code, report = extract(blender, asset, tmp_path / "out")
    assert code == 0
    assert not any("textures.json" in warning for warning in report["warnings"])


@pytest.mark.parametrize(("listing", "message"), [
    ({"images": {"cloth_color.png": "right/Gone.png"}}, "texture not found"),
    ({"images": {"other.png": "right/Cloth.png"}}, "uses no image named other.png"),
    ({"image": {}}, "unknown entries"),
])
def test_a_list_that_does_not_fit_stops_the_run(
    blender: str, asset: Path, tmp_path: Path, capsys: pytest.CaptureFixture,
    listing: dict, message: str
) -> None:
    asset.with_suffix(".textures.json").write_text(json.dumps(listing), encoding="utf-8")
    assert extract(blender, asset, tmp_path / "out")[0] != 0
    printed = capsys.readouterr()
    assert message in printed.out + printed.err
