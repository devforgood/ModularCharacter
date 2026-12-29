"""What tools/verify_unreal.py --motion expects of a character that moves, before Unreal."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import REPO_ROOT, run_blender
from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCRIPTS = REPO_ROOT / "scripts"
CLIP_TOOL = REPO_ROOT / "tests" / "blender" / "measure_clip.py"
READ = """
import json, sys
import numpy
work, out = sys.argv[-2:]
expected = json.load(open(work + "/expected.json"))
found = {}
for pose in [expected["poses"][0], *expected["motion"]]:
    points = numpy.concatenate([numpy.fromfile(
        f"{work}/blender_{pose['index']}_{name}.f32", dtype=numpy.float32).reshape(-1, 3)
        for name in pose["meshes"]])
    found[pose["name"]] = [points.min(0).tolist(), points.max(0).tolist()]
json.dump(found, open(out, "w"))
"""


def run(blender: str, script: Path, *arguments: str) -> None:
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script), "--", *arguments)
    assert done.returncode == 0, done.stdout + done.stderr


def test_an_exported_character_is_expected_where_its_clips_put_it(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_a_every_bone.fbx"  # a box along each bone
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  category_rules:\n"
                      "    - {match: '*', category: body, applies_to: object}\n", encoding="utf-8")
    shared = "--output-root", str(tmp_path / "out"), "--blender", blender
    assert main(["extract", str(source), *shared, "--config", str(config)]) == 0
    workspace, = (tmp_path / "out").glob("asset-*")
    plan = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan)]) == 0
    assert main(["assemble", str(plan), *shared]) == 0
    main(["validate", str(plan), "--blender", blender])
    assert main(["export", str(plan), "--blender", blender, "--name", "Mover",
                 "--allow-unvalidated"]) == 0

    # The arm goes from level to straight up while the character walks 1 m, five times.
    run(blender, CLIP_TOOL, "make", str(assets / "humanoid_t.fbx"), str(tmp_path / "raise.fbx"),
        "Bone07")
    motion = tmp_path / "motion.json"
    motion.write_text(json.dumps({
        "directory": ".", "rest": str(assets / "humanoid_t.fbx"),
        "clips": [{"file": "raise.fbx", "name": "first", "repeat": 5}]}), encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    places = "--export", str(plan.parent / "export"), "--work", str(work)
    run(blender, SCRIPTS / "blender_unreal_check.py", "measure", *places)
    run(blender, SCRIPTS / "blender_motion_check.py", "prepare", *places)
    job = json.loads((work / "job.json").read_text(encoding="utf-8"))
    assert job["roles"] == {"left_thigh": ["Bone10"], "left_calf": ["Bone11"],
                            "right_thigh": ["Bone17"], "right_calf": ["Bone18"]}
    run(blender, SCRIPTS / "blender_clip_motion.py", "--work", str(work), "--motion", str(motion))
    run(blender, SCRIPTS / "blender_motion_check.py", "expect", *places)

    expected = json.loads((work / "expected.json").read_text(encoding="utf-8"))
    # 51 frames, at 35% and 70%: in the second round, and in the fourth, half way through.
    assert [moment["frame"] for moment in expected["motion"]] == [18, 35]
    assert expected["motion"][0]["index"] == len(expected["poses"])
    script = tmp_path / "read.py"
    script.write_text(READ, encoding="utf-8")
    run(blender, script, str(work), str(tmp_path / "bounds.json"))
    bounds = json.loads((tmp_path / "bounds.json").read_text(encoding="utf-8"))
    rest, _, later = bounds["rest"], *(bounds[moment["name"]] for moment in expected["motion"])
    assert later[0][1] - rest[0][1] == pytest.approx(-3.5, abs=0.1)  # 3.5 rounds of 1 m
    assert later[1][0] < rest[1][0] + 0.2  # the arm is half way up, not stretched out


def test_hips_below_another_bone_are_moved_and_what_is_above_them_stays(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    run(blender, CLIP_TOOL, "make", str(assets / "humanoid_t.fbx"), str(tmp_path / "raise.fbx"),
        "Bone07")
    (tmp_path / "job.json").write_text(json.dumps({
        "fbx": str(assets / "humanoid_a.fbx"), "arms": ["Bone07", "Bone14"],
        "roles": {"left_thigh": ["Bone10"], "left_calf": ["Bone11"],
                  "right_thigh": ["Bone17"], "right_calf": ["Bone18"]}}), encoding="utf-8")
    (tmp_path / "motion.json").write_text(json.dumps({
        "directory": ".", "rest": str(assets / "humanoid_t.fbx"), "bones": {"Bone01": "Bone02"},
        "clips": [{"file": "raise.fbx", "name": "first", "repeat": 4}]}), encoding="utf-8")
    run(blender, SCRIPTS / "blender_clip_motion.py", "--work", str(tmp_path),
        "--motion", str(tmp_path / "motion.json"))
    assert json.loads((tmp_path / "job.json").read_text(encoding="utf-8"))["hips"] == "Bone02"
    run(blender, CLIP_TOOL, "read", str(tmp_path / "motion.fbx"), str(tmp_path / "read.json"),
        "0", "40")
    read = json.loads((tmp_path / "read.json").read_text(encoding="utf-8"))
    assert read["40"]["Bone01"] == pytest.approx(read["0"]["Bone01"], abs=1e-4)
    assert read["40"]["Bone02"][1] - read["0"]["Bone02"][1] == pytest.approx(-4.0, abs=0.1)
