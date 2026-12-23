"""The record of where an asset's own parts cut into each other."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.validation.baseline import baseline_pair, make_baseline

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                     / "intersection-baseline.schema.json").read_text(encoding="utf-8"))
FILES = {"part-a": "a" * 64, "part-b": "b" * 64, "part-c": "c" * 64}
CROSSING = {"a": "part-b", "b": "part-a", "face_pairs": 11, "extent": 0.5,
            "in_a": {"faces": 3}, "in_b": {"faces": 7}}


def measured(*pairs: dict, count: int = 3) -> dict:
    return {"blender": {"version": "4.5.18 LTS"}, "pair_count": count, "pairs": list(pairs)}


def baseline(**changes) -> dict:
    return make_baseline(**{
        "asset_id": "asset-0123456789abcdef", "measured_on": "source", "part_files": FILES,
        "measured": measured(CROSSING), "measured_at": "2026-12-23T00:00:00+00:00",
        "tool_version": "0.1.0", **changes})


def test_a_baseline_records_the_files_it_measured_and_the_pairs_that_cross() -> None:
    record = baseline()
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(record)] == []
    assert record["parts"] == FILES and record["pair_count"] == 3
    assert record["pairs"] == [CROSSING] and record["measured_on"] == "source"
    one = baseline(part_files={"part-a": "a" * 64}, measured=measured(count=0))
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(one)] == []
    assert one["pairs"] == [] and one["pair_count"] == 0


def test_a_measurement_that_is_not_of_these_parts_is_refused() -> None:
    with pytest.raises(ValueError, match="pairs were measured"):
        baseline(measured=measured(CROSSING, count=1))
    with pytest.raises(ValueError, match="was not given"):
        baseline(measured=measured({**CROSSING, "a": "part-x"}))
    with pytest.raises(ValueError, match="measured_on"):
        baseline(measured_on="somewhere")


def test_a_pair_is_read_from_the_baseline_in_either_order() -> None:
    record = baseline()
    assert baseline_pair(record, "part-a", "part-b", FILES)["face_pairs"] == 11
    assert baseline_pair(record, "part-b", "part-a", FILES)["face_pairs"] == 11
    # Measured, and it did not cross.
    assert baseline_pair(record, "part-a", "part-c", FILES) == {
        "a": "part-a", "b": "part-c", "face_pairs": 0}


def test_a_baseline_says_nothing_about_files_it_did_not_measure() -> None:
    record = baseline()
    assert baseline_pair(None, "part-a", "part-b", FILES) is None
    assert baseline_pair(record, "part-a", "part-x", {**FILES, "part-x": "d" * 64}) is None
    changed = {**FILES, "part-b": "e" * 64}        # the part file is another one now
    assert baseline_pair(record, "part-a", "part-b", changed) is None
    assert baseline_pair(record, "part-a", "part-c", changed)["face_pairs"] == 0
    assert baseline_pair(record, "part-a", "part-b", {"part-a": "a" * 64}) is None
