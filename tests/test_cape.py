"""Finding a cape and laying chains of bones into it, without Blender."""
from __future__ import annotations

import math

import pytest

from modularcharacter.core.rigging.cape import (
    CHAINS,
    SEGMENTS,
    build_cape,
    chain_row,
    find_cape,
)

SIZE = 1.6


def sheet(width: float = 0.8, top: float = 1.4, bottom: float = 0.4, y: float = 0.3,
          columns: int = 17, rows: int = 21) -> tuple[list, list]:
    """A flat sheet of vertices facing the character's back."""
    positions = [(width * (c / (columns - 1) - 0.5), y, top + (bottom - top) * r / (rows - 1))
                 for r in range(rows) for c in range(columns)]
    neighbours = [set() for _ in positions]
    for r in range(rows):
        for c in range(columns):
            for other_r, other_c in ((r + 1, c), (r, c + 1)):
                if other_r < rows and other_c < columns:
                    a, b = r * columns + c, other_r * columns + other_c
                    neighbours[a].add(b)
                    neighbours[b].add(a)
    return positions, neighbours


def find(positions: list, neighbours: list) -> set[int]:
    """The body is a line at x = y = 0."""
    return find_cape(positions, neighbours, [math.hypot(p[0], p[1]) for p in positions],
                     size=SIZE, axis_y=0.0)


def test_a_sheet_behind_the_body_is_a_cape() -> None:
    positions, neighbours = sheet()
    assert find(positions, neighbours) == set(range(len(positions)))


@pytest.mark.parametrize("options", [
    {"width": 0.3},                 # hair
    {"top": 0.7, "bottom": 0.4},    # too short
    {"y": -0.3},                    # an apron
    {"y": 0.05, "width": 0.25},     # close to the body
])
def test_other_things_are_not(options: dict) -> None:
    assert find(*sheet(**options)) == set()


def test_loose_pieces_on_the_cape_belong_to_it_and_others_do_not() -> None:
    positions, neighbours = sheet()
    count = len(positions)
    positions += [(0.0, 0.31, 0.9), (0.01, 0.31, 0.9), (0.0, 0.1, 0.9), (0.01, 0.1, 0.9)]
    neighbours += [{count + 1}, {count}, {count + 3}, {count + 2}]
    assert find(positions, neighbours) == set(range(count + 2))


def test_the_sides_beside_the_arms_belong_to_the_cape() -> None:
    positions, neighbours = sheet()
    beside = [math.hypot(p[0], p[1]) for p in positions]
    # An arm hangs along the left edge and hides it from the first measure.
    distances = [min(d, abs(p[0] - 0.4)) for d, p in zip(beside, positions, strict=True)]
    short = find_cape(positions, neighbours, distances, size=SIZE, axis_y=0.0)
    assert max(positions[index][0] for index in short) < 0.3
    whole = find_cape(positions, neighbours, distances, size=SIZE, axis_y=0.0,
                      beside_arms=beside)
    assert whole == set(range(len(positions)))


def chains() -> tuple[dict, list, list]:
    positions, neighbours = sheet()
    weights = [{"chest": 0.9, "arm": 0.1} if p[2] > 1.0 else {"hips": 1.0} for p in positions]
    cape = build_cape(range(len(positions)), positions, neighbours, weights, size=SIZE,
                      axis_y=0.0, limb_bones={"arm"}, taken={"chest", "hips", "arm"})
    return cape, positions, weights


def test_chains_hang_on_the_bone_the_upper_edge_follows() -> None:
    cape, _, _ = chains()
    assert cape["parent"] == "chest" and len(cape["bones"]) == CHAINS * SEGMENTS
    parents = {bone["name"]: bone["parent"] for bone in cape["bones"]}
    assert parents["cape_01_01"] == "chest" and parents["cape_01_02"] == "cape_01_01"
    first = {bone["name"]: bone["head"] for bone in cape["bones"]}
    assert first["cape_01_01"][0] < first["cape_03_01"][0] < first["cape_05_01"][0]
    assert first["cape_03_01"][2] == pytest.approx(1.4)
    assert first["cape_03_03"][2] == pytest.approx(0.9)


def test_the_upper_edge_keeps_its_weights_and_the_rest_follows_the_chains() -> None:
    cape, positions, weights = chains()
    for index, new in cape["weights"].items():
        assert sum(new.values()) == pytest.approx(1.0) and len(new) <= 8
        own = sum(value for name, value in new.items() if name.startswith("cape_"))
        if positions[index][2] == pytest.approx(1.4):
            assert new == pytest.approx(weights[index])
        elif positions[index][2] < 1.4 - 0.08 * SIZE:
            assert own == pytest.approx(1.0)  # nothing is left on the hips


def test_names_do_not_collide_and_rows_are_known() -> None:
    positions, neighbours = sheet()
    cape = build_cape(range(len(positions)), positions, neighbours,
                      [{"chest": 1.0}] * len(positions), size=SIZE, axis_y=0.0,
                      limb_bones=(), taken={"chest", "cape_01_01"})
    assert cape["bones"][0]["name"] == "cape2_01_01"
    assert chain_row("cape_03_02") == "cape_*_02" and chain_row("cape2_03_02") == "cape2_*_02"
    assert chain_row("Cape_Bone") is None


def test_a_cape_held_by_nothing_is_refused() -> None:
    positions, neighbours = sheet()
    with pytest.raises(ValueError, match="no bone of the trunk"):
        build_cape(range(len(positions)), positions, neighbours,
                   [{"arm": 1.0}] * len(positions), size=SIZE, axis_y=0.0,
                   limb_bones={"arm"}, taken=())
