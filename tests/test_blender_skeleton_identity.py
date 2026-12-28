"""The same rig saved in another format or at another armature scale is the same
skeleton for the gate; another character on the same bone names is not (issue #7)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SOURCE = "humanoid_a_cm.fbx"  # an armature at 0.01 over bones a little over 100 times larger
COPIES = ["copy.blend", "copy.glb", "applied.fbx", "other.fbx"]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def workspaces(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    root = tmp_path_factory.mktemp("identity")
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1", "--python",
                       str(REPO_ROOT / "tests" / "blender" / "resave_rig.py"), "--",
                       str(assets / SOURCE), str(root / "files"))
    assert done.returncode == 0, done.stdout + done.stderr
    config = root / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: '*', category: body, applies_to: object}\n",
                      encoding="utf-8")
    found = {}
    for name, path in [(SOURCE, assets / SOURCE),
                       *((name, root / "files" / name) for name in COPIES)]:
        out = root / name.replace(".", "_")
        assert main(["extract", str(path), "--output-root", str(out), "--blender", blender,
                     "--config", str(config)]) == 0
        found[name] = next(path for path in out.iterdir() if path.is_dir())
    return found


def planned(workspaces: dict, name: str, tmp_path: Path) -> tuple[int, list[dict]]:
    output = tmp_path / "plan.json"
    code = main(["plan", str(workspaces[name]), "--target", str(workspaces[SOURCE]),
                 "--allow-unknown-pose", "--output", str(output)])
    return code, read(output)["parts"]


@pytest.mark.parametrize("name", ["copy.blend", "copy.glb", "applied.fbx"])
def test_the_same_rig_from_another_file_is_the_same_skeleton(
    workspaces: dict, name: str, tmp_path: Path
) -> None:
    code, parts = planned(workspaces, name, tmp_path)
    assert code == 0 and parts
    for part in parts:
        assert part["compatibility_class"] == "exact", part["reasons"]
        match = part["bind_pose_match"]
        assert match["by"] in ("fingerprint", "tolerance")
        if match["by"] == "tolerance":
            assert match["position_error"] < 1e-4 and match["axis_error"] < 1e-3


def test_another_character_on_the_same_bone_names_is_not(
    workspaces: dict, tmp_path: Path
) -> None:
    code, parts = planned(workspaces, "other.fbx", tmp_path)
    assert code == 1
    for part in parts:
        assert part["reason_codes"][:1] == ["bind_pose_mismatch"]
        assert part["bind_pose_match"]["by"] == "tolerance"
        assert part["bind_pose_match"]["position_error"] > 0.01
        assert part["skeleton_size"]["ratio"] == pytest.approx(1.037, abs=0.001)
