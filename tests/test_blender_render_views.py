"""`tools/render_views.py` against a real Blender. Skipped where Blender cannot draw."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender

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


SCENE_OF_ITS_OWN = """
import sys
import bpy
source, target = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=source)
scene = bpy.context.scene
if hasattr(scene, "compositing_node_group"):  # Blender 5: one that gives out nothing
    scene.compositing_node_group = bpy.data.node_groups.new("Own", "CompositorNodeTree")
else:
    scene.use_nodes = True
    scene.node_tree.nodes.clear()
scene.render.use_compositing = True
scene.view_settings.exposure = 10.0
scene.render.use_border = True
scene.render.border_max_x = 0.1
scene.render.pixel_aspect_x = 2.0
bpy.ops.wm.save_as_mainfile(filepath=target)
"""


def test_the_scene_settings_of_a_blend_file_do_not_change_its_pictures(
        blender: str, assets: Path, tmp_path: Path) -> None:
    plain, own = assets / "humanoid_a_tex.blend", tmp_path / "own.blend"
    script = tmp_path / "own.py"
    script.write_text(SCENE_OF_ITS_OWN, encoding="utf-8")
    made = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script), "--", str(plain), str(own))
    assert made.returncode == 0, made.stdout + made.stderr
    try:
        [first] = render_views.render(blender, [("plain", plain)], tmp_path / "views",
                                      width=64, height=96)["files"]
    except BlenderRunError as error:
        pytest.skip(f"Blender cannot render here: {str(error)[-300:]}")
    [second] = render_views.render(blender, [("own", own)], tmp_path / "views",
                                   width=64, height=96)["files"]
    assert first["coverage"] == second["coverage"]
