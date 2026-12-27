"""Edge-change distributions recorded beside the worst edge."""

from __future__ import annotations

import pytest

from modularcharacter.core.validation.deformation import (
    COLLAPSED,
    area_and_volume,
    describe_summary,
    describe_tears,
    measured_bones,
    find_tears,
    percentile,
    ratio,
    skeleton_size,
    summarize_edge_changes,
)


def test_one_bad_edge_is_put_in_proportion() -> None:
    before = [1.0] * 1000
    after = [1.0] * 990 + [1.2] * 9 + [0.2]
    midpoints = [(index / 1000, 0.0, 1.0) for index in range(1000)]
    labels = ["Spine"] * 999 + ["UpperArm"]
    summary = summarize_edge_changes(before, after, limit=1.5, midpoints=midpoints,
                                     labels=labels)
    assert summary["max"] == pytest.approx(5.0)
    assert summary["over_limit_count"] == 1 and summary["over_limit_fraction"] == 0.001
    assert summary["shortened_over_limit"] == 1 and summary["lengthened_over_limit"] == 0
    assert summary["percentiles"] == {"p50": 1.0, "p90": 1.0, "p99": 1.0, "p999": 1.2}
    assert summary["over_limit_region"] == {"min": [0.999, 0.0, 1.0], "max": [0.999, 0.0, 1.0]}
    assert summary["over_limit_by_label"] == [{"label": "UpperArm", "count": 1}]
    sentence = describe_summary(summary)
    assert "1 of 1000 edges (0.10%)" in sentence and "UpperArm (1)" in sentence


def test_a_coarse_mesh_is_named_because_its_folds_look_like_damage() -> None:
    def said(length: float) -> str:
        return describe_summary(summarize_edge_changes(
            [length] * 10, [length] * 9 + [length * 4], limit=1.5, reference_size=1.0))
    assert "median edge 2.5% of the height" in said(0.025)
    assert "coarse" not in said(0.0128)      # the longest among the dense real characters


def test_bones_far_from_the_body_do_not_count_toward_its_size() -> None:
    """As on two real game rigs: a point for gunfire hangs 22 metres under the floor, and
    against that height no change of length was large."""
    parents = {"root": None, "gunfire": "root", "hips": "root", "spine": "hips",
               "head": "spine", "thigh": "hips", "calf": "thigh", "foot": "calf"}
    height = {"root": 0.0, "gunfire": -22.0, "hips": 1.0, "spine": 1.2, "head": 1.6,
              "thigh": 0.95, "calf": 0.5, "foot": 0.1}
    heads = {name: (0.0, 0.0, z) for name, z in height.items()}
    body = set(parents) - {"gunfire"}
    assert measured_bones(parents, {"spine", "head", "foot"}, heads) == body
    # A shirt stands on the whole body it belongs to, legs it has no weight on included.
    assert measured_bones(parents, {"spine"}, heads) == body
    assert measured_bones(parents, set(), heads) == body
    # What moves the mesh is part of the character however far away it is.
    assert measured_bones(parents, {"gunfire"}, heads) == set(parents)
    assert measured_bones({}, set(), {}) == set()


def test_nothing_over_the_limit() -> None:
    summary = summarize_edge_changes([1.0, 2.0], [1.1, 2.0], limit=1.5, midpoints=[(0, 0, 0)] * 2)
    assert summary["over_limit_count"] == 0 and summary["over_limit_region"] is None
    assert summary["max"] == pytest.approx(1.1)


def test_a_collapsed_edge_counts_and_an_edge_without_length_does_not() -> None:
    summary = summarize_edge_changes([1.0, 0.0, 1.0], [0.0, 0.0, 1.0], limit=4.0)
    assert summary["collapsed_count"] == 1 and summary["over_limit_count"] == 1
    assert summary["max"] == COLLAPSED


def test_shapes_must_have_the_same_edges() -> None:
    with pytest.raises(ValueError):
        summarize_edge_changes([1.0], [1.0, 1.0], limit=1.5)


def test_percentile_is_nearest_rank() -> None:
    assert percentile([], 0.5) == 1.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.99) == 4.0


def test_area_and_volume_of_a_unit_cube() -> None:
    corners = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    triangles = [tri for a, b, c, d in quads for tri in ((a, b, c), (a, c, d))]
    area, volume = area_and_volume(corners, triangles)
    assert area == pytest.approx(6.0) and volume == pytest.approx(1.0)
    stretched = [(x, y, 2 * z) for x, y, z in corners]
    new_area, new_volume = area_and_volume(stretched, triangles)
    assert ratio(new_volume, volume) == pytest.approx(2.0)
    assert ratio(new_area, area) == pytest.approx(10 / 6)
    assert ratio(1.0, 0.0) is None


def tears(*edges: tuple[float, float, float], edge_count: int = 100000) -> dict:
    """Edges as (length before, length after, distance from the joint) in a 2 m character."""
    before, after, distances = zip(*edges, strict=True)
    return find_tears(before, after, distances, size=2.0, edge_count=edge_count,
                      stretch_limit=1.5)


def test_a_fold_at_the_joint_is_not_a_tear_however_large_the_factor() -> None:
    found = tears((0.02, 0.0004, 0.1), (0.00001, 0.01, 0.2), (0.03, 0.07, 0.3))
    assert not found["torn"] and found["largest_change"] == pytest.approx(0.02)
    assert describe_tears(found) == "No tears."


def test_what_counts_as_a_tear() -> None:
    long = tears((0.05, 0.15, 0.1))  # 5% of the height, at the joint
    assert long["torn"] and long["long_changes"] == 1 and long["far_edges"] == 0
    assert "1 edges change length by too much, up to 5.0%" in describe_tears(long)
    far = tears((0.01, 0.04, 0.8))  # little, but nowhere near the joint
    assert far["torn"] and (far["long_changes"], far["far_changes"]) == (0, 1)
    assert "far from the joints" in describe_tears(far)


def test_faint_stretch_far_away_counts_by_its_share_of_the_mesh() -> None:
    edges = [(0.002, 0.004, 0.8)] * 60  # a dense mesh spreads a tear over many edges
    assert tears(*edges, edge_count=10000)["torn"]
    assert not tears(*edges, edge_count=20000)["torn"]


def test_edges_within_the_factor_do_not_count() -> None:
    assert not tears((0.5, 0.7, 0.9))["torn"]  # 1.4 times, although 10% of the height


def test_skeleton_size_is_its_height() -> None:
    assert skeleton_size([(0, 0, 0.1), (3, 0, 1.7)]) == pytest.approx(1.6)
    assert skeleton_size([(0, 0, 1), (3, 0, 1)]) == 3
    assert skeleton_size([]) == 0.0
