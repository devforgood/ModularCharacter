"""Finding a skirt, laying chains into it and cutting it free, without Blender."""
from __future__ import annotations

import math

import pytest

from modularcharacter.core.rigging.cape import chain_row
from modularcharacter.core.rigging.cut import cloth_faces
from modularcharacter.core.rigging.skirt import (
    CHAINS,
    SEGMENTS,
    build_skirt,
    find_opening,
    find_skirt,
    free_legs,
)

SIZE, HIP = 1.6, 1.0


def tube(radius: float, top: float, bottom: float, *, x: float = 0.0, around: int = 48,
         rows: int = 17, steps: int | None = None, start: int = 0) -> tuple[list, list]:
    """A round tube, or with `steps` only that much of one, from `start` to the left."""
    steps = around if steps is None else steps
    positions = [(x + radius * math.sin(2 * math.pi * s / around),
                  -radius * math.cos(2 * math.pi * s / around),
                  top + (bottom - top) * r / (rows - 1))
                 for r in range(rows) for s in range(start, start + steps)]
    neighbours = [set() for _ in positions]
    for r in range(rows):
        for s in range(steps):
            here = r * steps + s
            beside = [here + steps] if r + 1 < rows else []
            if s + 1 < steps or steps == around:
                beside.append(r * steps + (s + 1) % steps)
            for other in beside:
                neighbours[here].add(other)
                neighbours[other].add(here)
    return positions, neighbours


def joined(*parts: tuple[list, list]) -> tuple[list, list]:
    positions, neighbours = [], []
    for points, near in parts:
        start = len(positions)
        positions += points
        neighbours += [{start + other for other in vertex} for vertex in near]
    return positions, neighbours


def find(positions: list, neighbours: list, leg_share: float = 1.0) -> set[int]:
    """The legs are lines at x = 0.1 and -0.1."""
    distances = [min(math.hypot(x - 0.1, y), math.hypot(x + 0.1, y)) for x, y, _ in positions]
    return find_skirt(positions, neighbours, distances, [leg_share] * len(positions),
                      size=SIZE, axis_y=0.0, hip_z=HIP)


def test_a_ring_around_both_legs_is_a_skirt() -> None:
    positions, neighbours = tube(0.3, 1.04, 0.5)
    assert find(positions, neighbours) == set(range(len(positions)))


def test_wide_trousers_are_not() -> None:
    legs = [tube(0.12, 1.04, 0.3, x=side * 0.13) for side in (1, -1)]
    assert find(*joined(*legs)) == set()


def test_an_apron_and_a_skirt_with_bones_of_its_own_are_not() -> None:
    assert find(*tube(0.3, 1.04, 0.5, steps=20)) == set()
    assert find(*tube(0.3, 1.04, 0.5), leg_share=0.1) == set()


def test_boots_under_the_skirt_stay_out() -> None:
    skirt = tube(0.3, 1.04, 0.5)
    whole = joined(skirt, tube(0.07, 0.8, 0.1, x=0.1), tube(0.07, 0.8, 0.1, x=-0.1))
    assert find(*whole) == set(range(len(skirt[0])))


def test_cloth_between_the_legs_goes_with_the_legs() -> None:
    skirt = tube(0.3, 1.04, 0.5)
    whole = joined(skirt, tube(0.02, 0.9, 0.5))  # as far from the legs as a lining
    middle = len(skirt[0])
    whole[1][middle].add(0)  # and one piece with the skirt
    whole[1][0].add(middle)
    positions = [(x, y, z) for x, y, z in whole[0]]
    distances = [0.2 if index >= middle else 0.25 for index in range(len(positions))]
    assert find_skirt(positions, whole[1], distances, [1.0] * len(positions), size=SIZE,
                      axis_y=0.0, hip_z=HIP) == set(range(middle))


def test_chains_go_around_from_the_front_to_the_left() -> None:
    positions, _ = tube(0.3, 1.04, 0.5)
    weights = [{"hips": 0.4, "thigh": 0.6}] * len(positions)
    built = build_skirt(range(len(positions)), positions, weights, size=SIZE, axis_y=0.0,
                        hip_z=HIP, parent="hips", limb_bones={"thigh"}, taken={"hips", "thigh"})
    assert len(built["bones"]) == CHAINS * SEGMENTS
    heads = {bone["name"]: bone["head"] for bone in built["bones"]}
    assert heads["skirt_01_01"][:2] == pytest.approx([0.0, -0.3], abs=0.01)
    assert heads["skirt_03_01"][:2] == pytest.approx([0.3, 0.0], abs=0.01)
    assert chain_row("skirt_03_02") == "skirt_*_02"
    for index, new in built["weights"].items():
        assert sum(new.values()) == pytest.approx(1.0) and "thigh" not in new
        if positions[index][2] < 0.8:
            assert all(name.startswith("skirt_") for name in new)


def coat(**options) -> tuple[list, list]:
    """The skirts of a coat, open for 60 degrees to either side of the front."""
    return tube(0.3, 1.04, 0.5, steps=33, start=8, **options)


def test_the_skirts_of_an_open_coat_are_a_skirt_without_what_is_in_the_opening() -> None:
    skirts = coat()
    belt = tube(0.2, 0.95, 0.8, steps=9, start=44, rows=5)  # in front, as far out as cloth
    trousers = [tube(0.09, 1.04, 0.1, x=side * 0.1) for side in (1, -1)]
    found = find(*joined(skirts, belt, *trousers))
    assert found == set(range(len(skirts[0])))
    # A front edge that folds in is still cloth; a pouch that touches the lining is not.
    fold = tube(0.23, 0.8, 0.5, steps=2, start=8, rows=9)
    pouch = tube(0.225, 0.9, 0.86, steps=2, start=10, rows=3)
    positions, neighbours = joined(skirts, fold, pouch)
    first, last = len(skirts[0]), len(skirts[0]) + len(fold[0])
    for row in range(9):
        neighbours[first + 2 * row].add((row + 7) * 33)
        neighbours[(row + 7) * 33].add(first + 2 * row)
    neighbours[last].add(4 * 33 + 3)
    neighbours[4 * 33 + 3].add(last)
    assert find(positions, neighbours) == set(range(last))
    opening = find_opening(found, skirts[0], size=SIZE, axis_y=0.0, hip_z=HIP)
    assert [math.degrees(angle) for angle in opening] == pytest.approx([-60.0, 60.0])


def test_an_opening_is_where_its_edges_are_where_there_is_cloth() -> None:
    """The right side reaches lower than the left: the hem's heights without a left
    side do not pull the left edge round to the back."""
    right = tube(0.3, 1.04, 0.5, steps=17, start=24)          # 180 to 300 degrees
    longer = tube(0.3, 0.5, 0.3, steps=9, start=32, rows=5)    # 240 to 300, further down
    left = tube(0.3, 1.04, 0.5, steps=16, start=8)             # 60 to 172.5 degrees
    positions = right[0] + longer[0] + left[0]
    opening = find_opening(range(len(positions)), positions, size=SIZE, axis_y=0.0,
                           hip_z=HIP)
    assert [math.degrees(angle) for angle in opening] == pytest.approx([-60.0, 60.0])


def test_a_train_that_does_not_reach_the_front_is_not() -> None:
    assert find(*tube(0.3, 1.04, 0.5, steps=21, start=14)) == set()


def test_chains_of_an_open_coat_go_from_edge_to_edge() -> None:
    positions, _ = coat()
    built = build_skirt(range(len(positions)), positions, [{"thigh": 1.0}] * len(positions),
                        size=SIZE, axis_y=0.0, hip_z=HIP, parent="hips", limb_bones={"thigh"},
                        taken={"hips", "thigh"})
    assert not built["closed"]
    heads = {bone["name"]: bone["head"] for bone in built["bones"]}
    side, front = 0.3 * math.sin(math.radians(60.0)), -0.15
    assert heads["skirt_01_01"][:2] == pytest.approx([side, front], abs=0.01)
    assert heads["skirt_08_01"][:2] == pytest.approx([-side, front], abs=0.01)
    for index, new in built["weights"].items():  # neither edge follows the other
        x, _, z = positions[index]
        assert sum(new.values()) == pytest.approx(1.0)
        if abs(x) > 0.1 and z < 0.8:
            assert all((int(name.split("_")[1]) <= 4) == (x > 0) for name in new)


def test_a_boot_that_followed_the_skirt_a_little_follows_its_leg() -> None:
    boot, near = tube(0.1, 0.6, 0.1, x=0.1)
    weights = [{"calf": 0.7, "hips": 0.2, "thigh": 0.1} if x > 0.15 else {"calf": 1.0}
               for x, _, _ in boot]
    freed = free_legs([], boot, near, [0.1] * len(boot), weights, size=SIZE, hip_z=HIP,
                      legs={"thigh", "calf"})
    assert set(freed) == {index for index, point in enumerate(boot) if point[0] > 0.15}
    assert all(new["calf"] == pytest.approx(1.0) for index, new in freed.items()
               if boot[index][2] < 0.6)
    clean = [{"calf": 1.0}] * len(boot)
    assert free_legs([], boot, near, [0.1] * len(boot), clean, size=SIZE, hip_z=HIP,
                     legs={"thigh", "calf"}) == {}


def test_a_cut_gives_each_face_to_one_side() -> None:
    faces = [(0, 1, 2), (1, 2, 3), (2, 3, 4), (3, 4, 5)]
    cloth = {0, 1, 2}
    ours, contested = cloth_faces(faces, cloth, dict.fromkeys(cloth, 1.0))
    assert ours == {0, 1} and contested == {1, 2}
    # Where the cloth is fastened it has little weight of its own and stays attached.
    assert cloth_faces(faces, cloth, dict.fromkeys(cloth, 0.1)) == ({0}, set())
