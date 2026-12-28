"""The record of where an asset's own parts cut into each other."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.validation.baseline import (
    baseline_pair, carried_over, compare_crossing, describe_origin, make_baseline,
    seam_baseline,
)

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


def side(faces: int, area: float, reach: float) -> dict:
    return {"faces": faces, "area": area, "max_distance": reach}


BASE = {"a": "part-a", "b": "part-b", "face_pairs": 11,
        "in_a": side(7, 0.14, 0.2385), "in_b": side(3, 0.135, 0.3041)}


def test_a_crossing_the_asset_always_had_is_told_from_one_that_grew() -> None:
    same = compare_crossing(BASE, BASE, "source", 0.01)
    assert same["origin"] == "source_asset" and same["growth"] == []
    assert "As in the asset as it was given (11 face pairs" in describe_origin(same)
    # Measured the other way round, and one face pair fewer after a file round trip.
    swapped = {"a": "part-b", "b": "part-a", "face_pairs": 10,
               "in_a": BASE["in_b"], "in_b": BASE["in_a"]}
    found = compare_crossing(swapped, BASE, "source", 0.01)
    assert found["origin"] == "source_asset" and (found["a"], found["b"]) == ("part-a", "part-b")
    assert found["face_pairs"] == 10 and found["baseline_face_pairs"] == 11
    # Within the tolerance is not growth; beyond it is, and says where.
    near = {**BASE, "in_a": side(7, 0.1413, 0.2385)}
    assert compare_crossing(near, BASE, "source", 0.01)["origin"] == "source_asset"
    more = {**BASE, "in_b": side(5, 0.2, 0.3041)}
    grown = compare_crossing(more, BASE, "source", 0.01)
    assert grown["origin"] == "increased"
    assert grown["growth"] == [{"part": "part-b", "figure": "area", "baseline": 0.135,
                                "measured": 0.2}]
    assert "area of part-b 0.135 -> 0.2" in describe_origin(grown)
    deeper = {**BASE, "in_a": side(7, 0.14, 0.4)}
    assert compare_crossing(deeper, BASE, "source", 0.01)["growth"][0]["figure"] == "max_distance"
    # Less than before is not a reason for a review.
    less = {**BASE, "face_pairs": 4, "in_a": side(2, 0.04, 0.1), "in_b": side(1, 0.05, 0.1)}
    assert compare_crossing(less, BASE, "source", 0.01)["origin"] == "source_asset"


def test_a_crossing_a_person_approved_with_a_conversion_is_told_from_one_that_grew() -> None:
    same = compare_crossing(BASE, BASE, "approved_pair", 0.01)
    assert same["origin"] == "approved_pair" and same["added_by_conversion"] is None
    assert "that a person approved (11 face pairs)" in describe_origin(same)
    more = compare_crossing({**BASE, "in_b": side(5, 0.2, 0.3041)}, BASE, "approved_pair", 0.01)
    assert more["origin"] == "increased"
    assert "More than in the conversion a person approved" in describe_origin(more)
    # They did not cross when it was approved.
    none = compare_crossing(BASE, {"a": "part-a", "b": "part-b", "face_pairs": 0},
                            "approved_pair", 0.01)
    assert none["origin"] == "increased"


def test_a_crossing_without_a_usable_baseline_stays_a_matter_of_review() -> None:
    none = compare_crossing(BASE, None, None, 0.01)
    assert none["origin"] == "no_baseline" and none["baseline_face_pairs"] is None
    assert "no baseline" in describe_origin(none)
    # The parts did not cross when they were extracted.
    new = compare_crossing(BASE, {"a": "part-a", "b": "part-b", "face_pairs": 0}, "source", 0.01)
    assert new["origin"] == "increased" and new["baseline_face_pairs"] == 0
    assert "0 face pairs then" in describe_origin(new)
    bare = compare_crossing({"a": "part-a", "b": "part-b", "face_pairs": 3},
                            {"a": "part-a", "b": "part-b", "face_pairs": 0}, "source", 0.01)
    assert bare["origin"] == "increased" and bare["growth"][0]["figure"] == "face_pairs"
    # Unchanged, but the baseline is of a copy the pipeline changed first.
    copy = compare_crossing(BASE, BASE, "derived_copy", 0.01)
    assert copy["origin"] == "derived_copy" and "not known" in describe_origin(copy)


def converted(added_a: float = 0.0, added_b: float = 0.0, **before) -> dict:
    """BASE as measured on a converted copy, with what the conversion did to it."""
    earlier = {"face_pairs": 14, "in_a": side(9, 0.18, 0.2385), "in_b": side(4, 0.16, 0.3041),
               **before}
    return {**BASE, "before_conversion": earlier, "added_by_conversion": {
        "in_a": {"faces": 1 if added_a else 0, "area": added_a},
        "in_b": {"faces": 1 if added_b else 0, "area": added_b}}}


def test_a_crossing_a_pose_conversion_did_not_add_to_is_as_the_asset_was_given() -> None:
    kept = compare_crossing(BASE, converted(), "derived_copy", 0.01)
    assert kept["origin"] == "before_conversion" and kept["added_by_conversion"] == []
    assert "the conversion added nothing" in describe_origin(kept)
    # Read the same whichever way round the assembly measured the pair.
    swapped = {"a": "part-b", "b": "part-a", "face_pairs": 10,
               "in_a": BASE["in_b"], "in_b": BASE["in_a"]}
    assert compare_crossing(swapped, converted(), "derived_copy", 0.01)["origin"] == (
        "before_conversion")
    # Within the tolerance, as a share of the crossing area, is nothing added.
    assert compare_crossing(BASE, converted(added_b=0.001), "derived_copy", 0.01)["origin"] == (
        "before_conversion")
    # A baseline of the asset as given is not looked at for a conversion.
    assert compare_crossing(BASE, converted(added_b=0.05), "source", 0.01)["origin"] == (
        "source_asset")


def test_a_crossing_a_pose_conversion_added_to_stays_a_matter_of_review() -> None:
    wider = compare_crossing(BASE, converted(added_b=0.04), "derived_copy", 0.01)
    assert wider["origin"] == "derived_copy"
    assert wider["added_by_conversion"] == [
        {"part": "part-b", "figure": "area", "before": 0.0, "added": 0.04}]
    assert "area of part-b 0.04 on faces that did not cross" in describe_origin(wider)
    # The same faces, but the conversion pushed them deeper.
    deeper = compare_crossing(
        BASE, converted(in_a=side(9, 0.18, 0.1)), "derived_copy", 0.01)
    assert deeper["origin"] == "derived_copy"
    assert deeper["added_by_conversion"] == [
        {"part": "part-a", "figure": "max_distance", "before": 0.1, "added": 0.2385}]
    assert "max_distance of part-a 0.1 -> 0.2385" in describe_origin(deeper)
    # The parts did not cross before the conversion at all.
    new = compare_crossing(BASE, {**converted(0.14, 0.135),
                                  "before_conversion": {"face_pairs": 0}}, "derived_copy", 0.01)
    assert new["origin"] == "derived_copy" and len(new["added_by_conversion"]) == 4
    # Growth since the extraction comes first, whatever the conversion did.
    more = {**BASE, "in_b": side(5, 0.2, 0.3041)}
    assert compare_crossing(more, converted(), "derived_copy", 0.01)["origin"] == "increased"


def test_a_baseline_records_whether_it_was_measured_before_the_conversion() -> None:
    source = {"asset_id": "asset-" + "c" * 16, "sha256": "c" * 64, "pose_profile_id": "pose-1"}
    pair = {**converted(), "a": "part-a", "b": "part-b"}
    made = baseline(measured_on="derived_copy", converted_from=source, measured={
        **measured(pair), "before_conversion": {"status": "measured", "reason": None}})
    assert made["schema_version"] == "1.3" and made["before_conversion"] == {
        "asset_id": source["asset_id"], "sha256": source["sha256"],
        "status": "measured", "reason": None}
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(made)] == []
    failed = baseline(measured_on="derived_copy", converted_from=source, measured={
        **measured(), "before_conversion": {"status": "not_measured", "reason": "why"}})
    assert failed["before_conversion"]["status"] == "not_measured"
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(failed)] == []
    # Nobody asked: the record is as it was.
    assert "before_conversion" not in baseline()


def edges(compared_with: str | None = "source") -> dict:
    known = compared_with is not None
    return {"compared_with": compared_with, "tolerance": 0.0002, "weld_tolerance": 1e-5,
            "parts": {"part-a": {"count": 2, "as_given": 1 if known else None,
                                 "not_as_given": [1] if known else None,
                                 "edges": [[0, 0, 0, 1, 0, 0], [1, 0, 0, 1, 1, 0]]},
                      "part-b": {"count": 0, "as_given": 0 if known else None,
                                 "not_as_given": [] if known else None, "edges": []},
                      "part-c": {"count": 0, "as_given": 0 if known else None,
                                 "not_as_given": [] if known else None, "edges": []}}}


def test_a_baseline_keeps_the_open_edges_of_its_parts_as_places() -> None:
    made = make_baseline(asset_id="asset-" + "1" * 16, measured_on="source", part_files=FILES,
                         measured={**measured(), "open_edges": edges()},
                         measured_at="2026-12-24T00:00:00Z", tool_version="0")
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(made)] == []
    assert seam_baseline(made, "part-a", "a" * 64) == {
        "compared_with": "source", "tolerance": 0.0002,
        "edges": [[0, 0, 0, 1, 0, 0], [1, 0, 0, 1, 1, 0]], "not_as_given": [1]}
    # Not of this file, not in the baseline, or a baseline written before edges were kept.
    assert seam_baseline(made, "part-a", "0" * 64) is None
    assert seam_baseline(made, "part-z", "a" * 64) is None
    assert seam_baseline({**made, "open_edges": None}, "part-a", "a" * 64) is None
    assert seam_baseline(None, "part-a", "a" * 64) is None


def test_the_open_edges_of_a_garment_go_with_it_to_another_skeleton() -> None:
    made = make_baseline(asset_id="asset-" + "1" * 16, measured_on="source", part_files=FILES,
                         measured={**measured(), "open_edges": edges()},
                         measured_at="2026-12-24T00:00:00Z", tool_version="0")
    source = {"asset_id": "asset-" + "1" * 16, "part_id": "part-a", "file_sha256": "a" * 64}
    to = {"asset_id": "asset-" + "2" * 16, "part_id": "part-n", "sha256": "e" * 64,
          "scale": 2.0, "offset": [10.0, 20.0, 30.0], "tool_version": "0",
          "conversion_id": "conversion-" + "2" * 16}
    moved = carried_over(made, source, **to)
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(moved)] == []
    assert seam_baseline(moved, "part-n", "e" * 64) == {
        "compared_with": "source", "tolerance": 0.0004, "not_as_given": [1],
        "edges": [[10, 20, 30, 12, 20, 30], [12, 20, 30, 12, 22, 30]]}
    # Not of this file, or a baseline that does not know what the asset was given with.
    assert carried_over(made, {**source, "file_sha256": "0" * 64}, **to) is None
    assert carried_over(None, source, **to) is None
    unknown = {**made, "open_edges": edges(None)}
    assert carried_over(unknown, source, **to) is None


def test_edges_that_were_not_compared_with_the_asset_give_validation_nothing() -> None:
    made = make_baseline(asset_id="asset-" + "1" * 16, measured_on="derived_copy",
                         part_files=FILES, measured={**measured(), "open_edges": edges(None)},
                         measured_at="2026-12-24T00:00:00Z", tool_version="0")
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(made)] == []
    assert seam_baseline(made, "part-a", "a" * 64) is None
