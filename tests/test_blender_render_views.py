"""`tools/render_views.py` against a real Blender. Skipped where Blender cannot draw."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT

from modularcharacter.adapters.blender.runner import BlenderRunError

sys.path.insert(0, str(REPO_ROOT / "tools"))
import render_views  # noqa: E402

pytestmark = pytest.mark.blender


def test_labels_and_plain_paths(tmp_path: Path) -> None:
    file = tmp_path / "Hero One.fbx"
    assert render_views.labelled(f"source={file}") == ("source", file.resolve())
    assert render_views.labelled(str(file)) == ("Hero_One", file.resolve())
    assert render_views.labelled(f"a={file}") == ("a", file.resolve())
    odd = tmp_path / "x=y.fbx"
    assert render_views.labelled(str(odd)) == ("x_y", odd.resolve())


def test_bad_input_is_refused_before_blender_starts(tmp_path: Path) -> None:
    assert render_views.main([str(tmp_path / "missing.fbx"), "--output", str(tmp_path / "o"),
                              "--blender", sys.executable]) == 2
    assert not (tmp_path / "o").exists()


def test_three_views_and_a_sheet_per_file(blender: str, assets: Path, tmp_path: Path) -> None:
    files = [("rig_fbx", assets / "humanoid_a.fbx"), ("rig_blend", assets / "humanoid_a_tex.blend")]
    try:
        done = render_views.render(blender, files, tmp_path / "views", width=64, height=96)
    except BlenderRunError as error:  # no display driver, as on a headless CI runner
        pytest.skip(f"Blender cannot render here: {str(error)[-300:]}")
    assert json.loads((tmp_path / "views" / "views.json").read_text(encoding="utf-8")) == done
    assert [entry["sheet"] for entry in done["files"]] == ["rig_fbx.png", "rig_blend.png"]
    for entry in done["files"]:
        assert entry["meshes"] == ["Body"]
        assert set(entry["views"]) == {"front", "side", "back"}
        for name in [entry["sheet"], *entry["views"].values()]:
            assert (tmp_path / "views" / name).read_bytes().startswith(b"\x89PNG")
        # The box is drawn, and it does not fill the picture.
        assert all(0.3 < share < 0.9 for share in entry["coverage"].values())
        low, high = entry["bounds"]["min"], entry["bounds"]["max"]
        assert high[2] - low[2] == pytest.approx(0.3, abs=1e-3)
