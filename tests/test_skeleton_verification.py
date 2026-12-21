"""Re-verifying a skeleton read back from a file: exact structure, bind pose within tolerance."""

from __future__ import annotations

import copy

from modularcharacter.core.rigging.fingerprint import (
    VERIFY_AXIS_TOLERANCE,
    VERIFY_POSITION_TOLERANCE,
    bind_pose_difference,
    skeleton_problems,
)

STRUCTURE = "sha256:" + "a" * 64
BIND_POSE = "sha256:" + "b" * 64
OTHER = "sha256:" + "c" * 64


def rest(scale: float = 1.0) -> dict[str, list]:
    return {
        "root": [[scale, 0.0, 0.0, 0.0], [0.0, scale, 0.0, 0.0], [0.0, 0.0, scale, 1.0]],
        "arm": [[0.0, -scale, 0.0, 0.2], [scale, 0.0, 0.0, 0.0], [0.0, 0.0, scale, 1.4]],
    }


def problems(found_rest, *, structure=STRUCTURE, bind_pose=OTHER, target_rest=None):
    found = {"skeleton_fingerprint": structure, "bind_pose_fingerprint": bind_pose,
             "rest_matrices": found_rest}
    return skeleton_problems(found, target_structural=STRUCTURE, target_bind_pose=BIND_POSE,
                             target_rest_matrices=rest() if target_rest is None else target_rest)


def test_equal_fingerprints_need_no_rest_transforms() -> None:
    assert problems(None, bind_pose=BIND_POSE, target_rest={}) == []


def test_file_round_trip_noise_is_the_same_skeleton() -> None:
    moved = rest()
    moved["arm"][0][3] += VERIFY_POSITION_TOLERANCE / 5
    moved["arm"][1][0] += VERIFY_AXIS_TOLERANCE / 5
    assert problems(moved) == []


def test_a_moved_bone_is_reported_by_name() -> None:
    moved = rest()
    moved["arm"][2][3] += VERIFY_POSITION_TOLERANCE * 3
    [problem] = problems(moved)
    assert "arm" in problem and "away" in problem


def test_a_turned_bone_is_reported() -> None:
    turned = rest()
    turned["arm"][0][0] += VERIFY_AXIS_TOLERANCE * 3
    [problem] = problems(turned)
    assert "axes" in problem


def test_axis_tolerance_follows_the_scale_the_rig_is_stored_at() -> None:
    target = rest(0.01)
    noisy = copy.deepcopy(target)
    noisy["arm"][0][0] += 0.01 * VERIFY_AXIS_TOLERANCE / 5
    assert problems(noisy, target_rest=target) == []
    turned = copy.deepcopy(target)
    turned["arm"][0][0] += 0.01 * VERIFY_AXIS_TOLERANCE * 3
    assert problems(turned, target_rest=target) != []


def test_structure_is_never_compared_by_tolerance() -> None:
    [problem] = problems(rest(), structure=OTHER, bind_pose=BIND_POSE)
    assert "hierarchy" in problem


def test_without_rest_transforms_the_fingerprint_decides() -> None:
    for found_rest, target_rest in ((None, rest()), (rest(), {})):
        [problem] = problems(found_rest, target_rest=target_rest)
        assert "fingerprint" in problem


def test_different_bone_sets_are_not_compared() -> None:
    fewer = rest()
    del fewer["arm"]
    assert bind_pose_difference(fewer, rest()) is None
    [problem] = problems(fewer)
    assert "deform bones" in problem
