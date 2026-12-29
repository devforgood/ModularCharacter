"""Tests for region displacements worked out from registered landmarks."""
from __future__ import annotations

import copy
import math

import pytest

from modularcharacter.core.body_region_solve import solve_region_displacements

HASHES = {"expected_asset_sha256": "a" * 64, "expected_topology_sha256": "b" * 64}
COLUMNS = 24
ROWS = 3
SHIFT = (0.0, 0.02, 0.06)
# A strip: the torso at its low end, the arm at its high end.
LANDMARKS = {
    "torso": [(0, 0), (0, 2), (2, 1), (4, 0), (4, 2), (6, 1), (8, 0), (8, 2)],
    "arm": [(20, 0), (20, 2), (23, 1)],
}


def _index(column, row):
    return column * ROWS + row


def _template():
    return [(column * 0.1, row * 0.1, 0.05 * math.sin(column)) for column in range(COLUMNS)
            for row in range(ROWS)]


def _turned(point, angle=0.7, offset=(3.0, -2.0, 1.0)):
    x, y, z = point
    y, z = y * math.cos(angle) - z * math.sin(angle), y * math.sin(angle) + z * math.cos(angle)
    x, y = x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle)
    return tuple(value + move for value, move in zip((x, y, z), offset, strict=True))


def _solve(move=lambda point: point, noise=0.0, **overrides):
    """Fit a source whose arm sits off the template by SHIFT, the whole placed by move."""
    template = _template()
    marked = [(x, y, z + (noise if index % 4 == 2 else 0.0))
              for index, (x, y, z) in enumerate(template)]
    source = [
        move(tuple(p - s for p, s in zip(point, SHIFT, strict=True))
             if index >= _index(14, 0) else point)
        for index, point in enumerate(template)]
    vertex = {f"{region}-{number}": _index(*place)
              for region, places in LANDMARKS.items() for number, place in enumerate(places)}

    def marks(points):
        return [{"landmark_id": name, "position": points[index],
                 "confidence": 1.0}
                for name, index in vertex.items()]

    edges = [(_index(c, r), _index(c + 1, r)) for c in range(COLUMNS - 1) for r in range(ROWS)]
    edges += [(_index(c, r), _index(c, r + 1)) for c in range(COLUMNS) for r in range(ROWS - 1)]
    arguments = {
        "region_statuses": {"torso": "complete", "arm": "partial"},
        "region_adjacency": {"torso": ["arm"], "arm": ["torso"]},
        "region_landmark_ids": {
            region: [f"{region}-{number}" for number in range(len(places))]
            for region, places in LANDMARKS.items()},
        "landmark_vertex_indices": vertex,
        "falloff_radius": 1.0, "max_displacement": 0.1, "max_residual_spread": 0.001,
        "max_rms_error": 0.001,
        **overrides}
    before = copy.deepcopy(source)
    result = solve_region_displacements(
        source, [(a, b, math.dist(source[a], source[b])) for a, b in edges],
        {"asset_sha256": "a" * 64, "topology_sha256": "b" * 64, "vertex_count": len(source)},
        marks(marked), marks(source),
        **HASHES, **arguments)
    assert source == before
    return source, result


def _regions(result):
    return {region["region_id"]: region for region in result["regions"]}


def test_incomplete_region_comes_nearer_and_complete_region_stays():
    source, result = _solve()
    regions = _regions(result)
    assert regions["arm"]["status"] == "fitted"
    # The whole of the offset is seen: the arm has no say in how the two are laid over.
    assert regions["arm"]["landmark_rms_before"] == pytest.approx(math.hypot(*SHIFT))
    assert regions["arm"]["source_space_displacement"] == pytest.approx(SHIFT)
    assert regions["arm"]["landmark_rms_after"] == pytest.approx(0.0, abs=1e-9)
    assert regions["torso"]["held_reasons"] == ["assessment_does_not_ask_for_fitting"]
    for place in LANDMARKS["torso"]:
        assert result["derived_vertices"][_index(*place)] == pytest.approx(source[_index(*place)])
    assert result["status"] == "candidate"


def test_displacement_is_in_the_space_of_the_source():
    """The same character turned and moved elsewhere is fitted the same way."""
    _, straight = _solve()
    _, turned = _solve(move=_turned)
    for first, second in zip(
            straight["derived_vertices"], turned["derived_vertices"], strict=True):
        assert second == pytest.approx(_turned(first), abs=1e-6)


def test_neighbouring_vertices_do_not_move_apart():
    source, result = _solve()
    moved = [math.dist(a, b) for a, b in zip(source, result["derived_vertices"], strict=True)]
    steps = [abs(moved[_index(c + 1, 1)] - moved[_index(c, 1)]) for c in range(COLUMNS - 1)]
    assert max(moved) == pytest.approx(math.hypot(*SHIFT))
    # A smoothstep over ten columns is at most 1.5 tenths steep.
    assert max(steps) < 0.25 * max(moved)


@pytest.mark.parametrize("overrides, reason", [
    ({"max_displacement": 0.01}, "mean_displacement_over_limit"),
    ({"noise": 0.01, "max_rms_error": 1.0}, "residual_spread_over_limit"),
    ({"noise": 0.01}, "registration_needs_review"),
])
def test_a_region_that_cannot_be_trusted_is_held_for_review(overrides, reason):
    source, result = _solve(**overrides)
    arm = _regions(result)["arm"]
    assert arm["status"] == "held" and reason in arm["held_reasons"]
    assert result["status"] == "needs_review"
    assert result["derived_vertices"] == [list(point) for point in source]


@pytest.mark.parametrize("status", [
    "complete", "clothing_occluded", "intentionally_internal", "insufficient_evidence"])
def test_only_incomplete_regions_are_fitted(status):
    source, result = _solve(region_statuses={"torso": "complete", "arm": status})
    assert result["derived_vertices"] == [list(point) for point in source]
    assert result["status"] == "no_change"


def test_protected_vertices_do_not_move():
    source, result = _solve(protected_vertex_indices=[_index(21, 1)])
    assert result["derived_vertices"][_index(21, 1)] == list(source[_index(21, 1)])
    assert result["status"] == "needs_review"


def test_incomplete_or_unknown_input_is_refused():
    with pytest.raises(ValueError, match="same regions"):
        _solve(region_statuses={"arm": "partial"})
    with pytest.raises(ValueError, match="unknown assessment status"):
        _solve(region_statuses={"torso": "complete", "arm": "broken"})
    with pytest.raises(ValueError, match="at least three landmarks"):
        _solve(region_statuses={"torso": "partial", "arm": "partial"})
    with pytest.raises(ValueError, match="no source vertex"):
        _solve(landmark_vertex_indices={})
