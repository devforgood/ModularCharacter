"""How the commands draw their pictures unless told otherwise. Tests in Blender draw with fewer
samples (`quick_pictures` in conftest.py), so a change of the shipped numbers would not show there."""
from __future__ import annotations

from conftest import SHIPPED_PICTURES

from modularcharacter import face_cli, segment_cli


def test_the_shipped_picture_settings() -> None:
    assert {(module.__name__.rsplit(".", 1)[-1], name): value
            for module, name, value in SHIPPED_PICTURES} == {
        ("face_cli", "VIEW_SIZE"): 768, ("face_cli", "VIEW_SAMPLES"): 8,
        ("closeup", "SIZE"): 1024, ("closeup", "SAMPLES"): 16,
        ("contamination_cli", "VIEW_SIZE"): 1024, ("contamination_cli", "VIEW_SAMPLES"): 8,
        ("segment_cli", "VIEW_SIZE"): 768, ("segment_cli", "VIEW_SAMPLES"): 4}


def test_the_options_start_from_them() -> None:
    segment = segment_cli.build_parser().parse_args(["a.blend"])
    assert (segment.view_size, segment.render_samples) == (768, 4)
    face = face_cli.build_parser().parse_args(["regions", "a.blend"])
    assert (face.view_size, face.render_samples) == (768, 8)
