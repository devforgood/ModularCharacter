"""The Unreal import check without Unreal: its Blender side and its verdicts."""
from __future__ import annotations

import array
import copy
import json
import sys
from pathlib import Path

import pytest

from modularcharacter.cli import main
from conftest import REPO_ROOT, run_blender

sys.path.insert(0, str(REPO_ROOT / "tools"))
from verify_unreal import import_warnings, judge, renamed  # noqa: E402

EXPECTED = {
    "bones": {"rig:Root": {"parent": None, "head": [0, 0, 1]},
              "rig:Tip": {"parent": "rig:Root", "head": [0, 0.5, 1]}},
    "meshes": {"SK_A": {"triangles": 2, "bone_influences": 2, "materials": ["Skin.001"],
                        "morph_targets": ["Wide"]}},
    "poses": [{"name": "rest", "moves": [], "morphs": [], "meshes": ["SK_A"]},
              {"name": "turn", "moves": [{}], "morphs": [], "meshes": ["SK_A"]},
              {"name": "morph Wide", "moves": [], "morphs": ["Wide"], "meshes": ["SK_A"]}],
}
FOUND = {"skeleton": "S", "triangles": 2, "bone_influences": 2, "materials": ["Skin_001"],
         "morph_targets": ["Wide"],
         "bones": {"Root": {"parent": None, "head": [0, 0, 100]},
                   "Tip": {"parent": "Root", "head": [0, -50, 100]}}}
UNREAL = {"parts": {"SK_A": FOUND}, "combined": [FOUND]}


def distances(rest: float = 0.0, turn: float = 0.0, morph: float = 0.0) -> dict:
    return {"SK_A": {name: {"largest_distance_cm": value, "vertices_over_0.01_cm": 1}
                     for name, value in (("rest", rest), ("turn", turn), ("morph Wide", morph))}}


def failed(unreal: dict, compared: dict) -> set[str]:
    return {name for name, problems in judge(EXPECTED, unreal, compared).items() if problems}


def test_verdicts() -> None:
    assert failed(UNREAL, distances(turn=0.06)) == set()  # what 8-bit weights cost
    assert failed(UNREAL, distances(rest=0.06)) == {"rest"}
    assert failed(UNREAL, distances(turn=0.2, morph=0.02)) == {"poses", "morph_shapes"}
    assert failed(UNREAL, {}) == {"rest", "poses", "morph_shapes"}  # not measured, not passed
    changed = copy.deepcopy(UNREAL)
    changed["parts"]["SK_A"]["bones"]["Armature"] = {"parent": None, "head": [0, 0, 0]}
    changed["parts"]["SK_A"]["bones"]["Tip"]["head"][1] = 50  # Y not flipped
    changed["parts"]["SK_A"]["bone_influences"] = 1
    changed["combined"] = []
    assert failed(changed, distances()) == {
        "bones", "bone_positions", "bone_influences", "combined"}
    assert renamed(EXPECTED) == {"bones": {"rig:Root": "Root", "rig:Tip": "Tip"},
                                 "materials": {"Skin.001": "Skin_001"}, "morph_targets": {}}


def test_a_warning_on_import_is_a_problem() -> None:
    log = ("LogInterchangeEngine: Warning: [D:/out/a/export/SK_A.fbx : 'Skeleton'] bind pose\n"
           "LogInit: Display: LogInterchangeEngine: Warning: [D:/out/a/export/SK_A.fbx : "
           "'Skeleton'] bind pose\nLogTemp: Warning: something else\n")
    found = import_warnings(log, Path("D:/out/a/export"))
    assert found == ["[D:/out/a/export/SK_A.fbx : 'Skeleton'] bind pose"]
    assert import_warnings(log, Path("D:/out/ab/export")) == []
    checks = judge(EXPECTED, UNREAL, distances(), warnings=found)
    assert {name for name, problems in checks.items() if problems} == {"import_warnings"}


@pytest.mark.blender
def test_blender_measures_and_compares(blender: str, assets: Path, tmp_path: Path) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: body, category: body, applies_to: object}\n"
                      "    - {match: sleeve, category: clothing, applies_to: object}\n",
                      encoding="utf-8")
    rooted = ["--output-root", str(tmp_path), "--blender", blender, "--config", str(config)]
    common = rooted[2:]
    assert main(["extract", str(assets / "humanoid_a_morph.fbx"), *rooted]) == 0
    workspace, = tmp_path.glob("asset-*")
    plan = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan)]) == 0
    assert main(["assemble", str(plan), *rooted]) == 0
    assert main(["export", str(plan), *common, "--name", "Hero", "--allow-unvalidated"]) == 0

    work = tmp_path / "work"
    work.mkdir()
    script = str(REPO_ROOT / "scripts" / "blender_unreal_check.py")

    def step(*arguments: str) -> None:
        done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", script, "--", *arguments, "--work", str(work))
        assert done.returncode == 0, done.stdout + done.stderr

    step("measure", "--export", str(plan.parent / "export"))
    expected = json.loads((work / "expected.json").read_text(encoding="utf-8"))
    assert len(expected["bones"]) == 19
    assert expected["meshes"]["SK_Hero_Body01"]["morph_targets"] == ["Wide", "Tall"]
    names = [pose["name"] for pose in expected["poses"]]
    assert names[0] == "rest" and "morph Wide" in names
    assert sum(name.startswith("turn ") for name in names) == 4

    # Stand in for Unreal: the same points in its axes, one of them wrong.
    for path in work.glob("blender_*.f32"):
        values = array.array("f", path.read_bytes())
        for index in range(len(values)):
            values[index] *= -100 if index % 3 == 1 else 100
        if path.name == "blender_0_SK_Hero_Body01.f32":
            values[2] -= 3
        (work / path.name.replace("blender_", "unreal_")).write_bytes(values.tobytes())
    step("compare")
    compared = json.loads((work / "compared.json").read_text(encoding="utf-8"))
    assert compared["SK_Hero_Body01"]["rest"]["largest_distance_cm"] == pytest.approx(3, abs=1e-3)
    assert compared["SK_Hero_Body01"]["morph Wide"]["largest_distance_cm"] < 1e-3
    assert compared["SK_Hero_Body01"]["morph Wide"]["bounds_unreal_cm"][1][0] == pytest.approx(20)
    assert compared["SK_Hero_Clothing01"]["rest"]["largest_distance_cm"] < 1e-3
