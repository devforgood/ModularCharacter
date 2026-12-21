"""Edge-change distributions recorded beside the worst edge."""

from __future__ import annotations

import pytest

from modularcharacter.core.validation.deformation import (
    COLLAPSED,
    area_and_volume,
    describe_summary,
    percentile,
    ratio,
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
