"""Limb weights on parts of a mesh that are nowhere near the limb."""
from __future__ import annotations

import pytest

from modularcharacter.core.rigging.stray import (
    find_stray_patches,
    limb_bones,
    limb_segments,
    limbs_of,
    notable,
    without_limbs,
)

PARENTS = {"chest": None, "upper": "chest", "fore": "upper", "hand": "fore"}
HEADS = {"chest": (0, 0, 1.4), "upper": (0.2, 0, 1.4), "fore": (0.5, 0, 1.4), "hand": (0.8, 0, 1.4)}
ARM = limb_bones("upper", PARENTS)
SEGMENTS = limb_segments(ARM, PARENTS, HEADS)


def strip(*vertices: tuple[float, dict]) -> tuple[list, list, list]:
    """Vertices hanging down in a row under the forearm, each joined to the next."""
    count = len(vertices)
    return ([(0.6, 0.0, 1.4 - drop) for drop, _ in vertices],
            [{other for other in (index - 1, index + 1) if 0 <= other < count}
             for index in range(count)],
            [weights for _, weights in vertices])


def test_a_limb_is_its_bones_and_the_lines_between_them() -> None:
    assert ARM == {"upper", "fore", "hand"}
    assert SEGMENTS == [(HEADS["upper"], HEADS["fore"]), (HEADS["fore"], HEADS["hand"])]


def test_weight_far_from_the_arm_is_stray_and_a_long_sleeve_is_not() -> None:
    cloth, mixed = {"chest": 1.0}, {"chest": 0.5, "fore": 0.5}
    cape = strip((0.0, {"fore": 1.0}), (0.2, cloth), (0.6, mixed), (0.8, mixed), (1.0, cloth))
    patch, = find_stray_patches(*cape, ARM, SEGMENTS, 0.4)
    assert patch["vertices"] == [2, 3]
    assert patch["distance"] == pytest.approx(0.6) and patch["max_share"] == pytest.approx(0.5)
    # The same vertices joined to the arm by weighted ones: a sleeve.
    sleeve = strip((0.0, {"fore": 1.0}), (0.2, mixed), (0.6, mixed), (0.8, mixed), (1.0, cloth))
    assert find_stray_patches(*sleeve, ARM, SEGMENTS, 0.4) == []


def test_what_follows_the_limb_alone_is_an_object_on_it() -> None:
    orb = strip((0.6, {"hand": 1.0}), (0.7, {"hand": 1.0}))
    assert find_stray_patches(*orb, ARM, SEGMENTS, 0.4) == []


def test_traces_count_only_beside_more_than_traces() -> None:
    trace = find_stray_patches(
        *strip((0.6, {"chest": 0.95, "fore": 0.05}), (0.8, {"chest": 1.0})), ARM, SEGMENTS, 0.4)
    real = find_stray_patches(
        *strip((0.6, {"chest": 0.5, "fore": 0.5}), (0.8, {"chest": 1.0})), ARM, SEGMENTS, 0.4)
    assert len(trace) == len(real) == 1
    assert not notable([]) and not notable(trace)
    assert notable([*trace, *real])


def test_other_weights_are_scaled_up_to_the_old_total() -> None:
    _, neighbours, weights = strip(
        (0.6, {"chest": 0.3, "spine": 0.1, "fore": 0.4}), (0.8, {"chest": 1.0}))
    changed = without_limbs({0: ARM}, neighbours, weights)
    assert changed == {0: pytest.approx({"chest": 0.6, "spine": 0.2})}


def test_a_vertex_with_nothing_else_takes_the_weights_around_it() -> None:
    _, neighbours, weights = strip(
        (0.5, {"chest": 1.0}), (0.6, {"fore": 1.0}), (0.7, {"fore": 0.98, "chest": 0.02}),
        (0.8, {"fore": 0.5, "spine": 0.5}))
    changed = without_limbs(dict.fromkeys((1, 2, 3), ARM), neighbours, weights)
    assert changed[1] == pytest.approx({"chest": 1.0})
    assert changed[2] == pytest.approx({"spine": 1.0})
    assert changed[3] == pytest.approx({"spine": 1.0})
    # A trace of another bone is not made the only weight there is.
    _, neighbours, weights = strip(
        (0.5, {"chest": 1.0}), (0.6, {"fore": 0.92, "head": 0.08}))
    assert without_limbs({1: ARM}, neighbours, weights)[1] == pytest.approx({"chest": 1.0})
    # Alone in the mesh there is nothing to take.
    assert without_limbs({0: ARM}, [set()], [{"fore": 1.0}]) == {}


def test_limbs_come_from_the_pose_profile() -> None:
    landmarks = [{"name": "left_shoulder", "position": [0.2, 0, 1.4]},
                 {"name": "left_elbow", "position": [0.6, 0, 1.4]}]
    limbs = limbs_of({"arm_bones": {"left": "upper", "right": "r"}, "leg_bones": None}, landmarks)
    assert limbs == [{"limb": "left_arm", "bone": "upper", "reach": pytest.approx(0.5)}]
