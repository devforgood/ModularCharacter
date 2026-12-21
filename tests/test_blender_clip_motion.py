"""Animation clips put on a character that rests in another pose than they were made for."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import REPO_ROOT, run_blender

pytestmark = pytest.mark.blender

TOOL = REPO_ROOT / "tests" / "blender" / "measure_clip.py"
# Bones of the generated humanoid, see make_fixture.py: arm and leg on the left, then the right.
LEFT_ARM, LEFT_ELBOW = "Bone07", "Bone08"
JOB = {"arms": ["Bone07", "Bone14"], "roles": {
    "left_thigh": ["Bone10"], "left_calf": ["Bone11"],
    "right_thigh": ["Bone17"], "right_calf": ["Bone18"]}}


def run(blender: str, script: Path, *arguments: str) -> None:
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script), "--", *arguments)
    assert done.returncode == 0, done.stdout + done.stderr


def test_a_clip_for_a_t_pose_rig_plays_on_a_character_in_a_pose(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    run(blender, TOOL, "make", str(assets / "humanoid_t.fbx"), str(tmp_path / "raise.fbx"),
        LEFT_ARM)
    (tmp_path / "job.json").write_text(json.dumps(
        {**JOB, "fbx": str(assets / "humanoid_a.fbx")}), encoding="utf-8")
    (tmp_path / "motion.json").write_text(json.dumps({
        "directory": ".", "rest": str(assets / "humanoid_t.fbx"),
        "clips": [{"file": "raise.fbx", "name": "first", "repeat": 4, "turn": 90},
                  {"file": "raise.fbx", "name": "second"}]}), encoding="utf-8")
    run(blender, REPO_ROOT / "scripts" / "blender_clip_motion.py", "--work", str(tmp_path),
        "--motion", str(tmp_path / "motion.json"))
    job = json.loads((tmp_path / "job.json").read_text(encoding="utf-8"))
    assert [phase["name"] for phase in job["phases"]] == ["first", "second"]
    # Four times 11 frames, the first of each repeat being the last one's; then 11 more.
    assert job["phases"][1]["end"] == pytest.approx(52 / 30)

    run(blender, TOOL, "read", str(tmp_path / "motion.fbx"), str(tmp_path / "read.json"),
        "0", "31", "40", "51")
    read = json.loads((tmp_path / "read.json").read_text(encoding="utf-8"))
    assert read["length"] == 51

    def arm(frame: str) -> list[float]:
        shoulder, elbow = read[frame][LEFT_ARM], read[frame][LEFT_ELBOW]
        return [(b - a) / 0.28 for a, b in zip(shoulder, elbow, strict=True)]

    # It starts from the character's own rest pose, the arm 45 degrees down.
    assert arm("0") == pytest.approx([0.707, 0.0, -0.707], abs=0.01)
    # In the clip the arm is level at the start of a round and straight up at its end.
    assert arm("40") == pytest.approx([0.0, 0.0, 1.0], abs=0.01)
    # Four rounds went 4 m forward; after the turn to the left the last goes 1 m that way.
    hips = {frame: read[frame][job["hips"]] for frame in ("0", "40", "51")}
    assert hips["40"][1] - hips["0"][1] == pytest.approx(-4.0, abs=0.01)
    assert hips["51"][0] - hips["40"][0] == pytest.approx(1.0, abs=0.01)
    assert hips["51"][1] == pytest.approx(hips["40"][1], abs=0.01)


def test_bones_the_rigs_name_differently_are_matched_by_the_motion_file(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """The left arm's clip put on the right arm: only the names decide."""
    run(blender, TOOL, "make", str(assets / "humanoid_t.fbx"), str(tmp_path / "raise.fbx"),
        LEFT_ARM)
    (tmp_path / "job.json").write_text(json.dumps(
        {**JOB, "fbx": str(assets / "humanoid_t.fbx")}), encoding="utf-8")
    (tmp_path / "motion.json").write_text(json.dumps({
        "directory": ".", "rest": str(assets / "humanoid_t.fbx"),
        "bones": {LEFT_ARM: "Bone14", "Bone14": LEFT_ARM, "Bone11": "not there"},
        "clips": [{"file": "raise.fbx", "name": "first", "repeat": 4}]}), encoding="utf-8")
    run(blender, REPO_ROOT / "scripts" / "blender_clip_motion.py", "--work", str(tmp_path),
        "--motion", str(tmp_path / "motion.json"))
    run(blender, TOOL, "read", str(tmp_path / "motion.fbx"), str(tmp_path / "read.json"), "40")
    frame = json.loads((tmp_path / "read.json").read_text(encoding="utf-8"))["40"]
    left, right = (frame[elbow][2] - frame[arm][2] for arm, elbow in (
        (LEFT_ARM, LEFT_ELBOW), ("Bone14", "Bone15")))
    assert abs(left) < 0.02 and abs(right) > 0.25
