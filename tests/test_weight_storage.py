"""Unreal's 8-bit bone weights: how they are stored, and when 16 bits are asked for."""
from __future__ import annotations

import sys

import pytest

from conftest import REPO_ROOT
from modularcharacter.core.validation.weight_storage import (
    STORAGE_LIMIT_CM,
    judge_storage,
    storage_note,
    stored_weights,
)

sys.path.insert(0, str(REPO_ROOT / "tools"))
from verify_unreal import eight_bit_prediction, high_precision  # noqa: E402


def bytes_of(weights: list[float]) -> dict[int, int]:
    return {index: round(short * 255) for index, _, short in stored_weights(weights)}


def test_what_8_bits_cut_off_goes_to_the_strongest_bone() -> None:
    # 0.2 is 51.2 of 256 steps and is cut to 51, 0.3 is 76.8 and is cut to 76.
    assert bytes_of([0.2, 0.5, 0.3]) == {1: 128, 2: 76, 0: 51}
    assert bytes_of([1.0]) == {0: 255}
    assert bytes_of([0.999, 0.001]) == {0: 255, 1: 0}  # under one step: the bone is lost
    assert bytes_of([]) == {} and bytes_of([0.0]) == {}


def test_weights_add_up_to_one_in_both_and_weights_that_do_not_are_scaled() -> None:
    for weights in ([0.1, 0.2, 0.3], [0.7, 0.7], [1 / 3] * 3, [0.05] * 12):
        kept = stored_weights(weights)
        assert len(kept) == min(len(weights), 8)  # the engine's limit
        assert sum(wanted for _, wanted, _ in kept) == pytest.approx(1, abs=1e-9)
        assert sum(short for _, _, short in kept) == pytest.approx(1, abs=1e-9)
        assert [wanted for _, wanted, _ in kept] == sorted(
            (wanted for _, wanted, _ in kept), reverse=True)


def measured(bend: float, crouch: float) -> tuple[dict, dict]:
    return ({"stored_weights": {"name": "bend Hip", "largest_distance_cm": {
                "part-a": bend, "part-b": 0.0}}},
            {"poses": [{"name": "crouch", "stored_weights_cm": {
                "part-a": 0.0, "part-b": crouch}}]})


def test_16_bits_are_asked_for_above_the_limit_and_the_note_says_why() -> None:
    fine = judge_storage(*measured(0.02, STORAGE_LIMIT_CM))
    assert fine["high_precision_skin_weights"] is False and storage_note(fine) == []
    assert (fine["part_id"], fine["pose"]) == ("part-b", "crouch")
    [note] = storage_note(judge_storage(*measured(0.25, 0.12)))
    assert "part-a" in note and "0.25 cm" in note and "bend Hip" in note
    assert "Use High Precision Skin Weights" in note


def test_what_was_not_measured_is_not_answered() -> None:
    for pose, compound in ((None, None), ({}, {"status": "not_measured", "poses": []}),
                           ({"stored_weights": None}, {"poses": [{"name": "crouch"}]})):
        judged = judge_storage(pose, compound)
        assert judged["high_precision_skin_weights"] is None
        assert judged["largest_distance_cm"] is None and storage_note(judged) == []


def test_the_check_imports_as_the_export_says_unless_told_otherwise() -> None:
    asks = {"unreal_import": {"high_precision_skin_weights": True}}
    unknown = {"unreal_import": {"high_precision_skin_weights": None}}
    assert high_precision(asks, None) and not high_precision(asks, False)
    assert not high_precision(unknown, None) and not high_precision({}, None)
    assert high_precision({}, True)


def test_the_calculation_is_held_against_what_unreal_did() -> None:
    expected = {"poses": [{"name": "rest"}, {"name": "turn", "eight_bit_distance_cm": {
        "Body": 0.05, "Left out": 9.0}}],
        "motion": [{"name": "walk", "eight_bit_distance_cm": {"Body": 0.12}}]}
    compared = {"Body": {"rest": {"largest_distance_cm": 0.0},
                         "turn": {"largest_distance_cm": 0.0504},
                         "walk": {"largest_distance_cm": 0.119}}}
    assert eight_bit_prediction(expected, compared) == {
        "calculated_cm": 0.12, "largest_difference_cm": 0.001}
    assert eight_bit_prediction({"poses": [{"name": "rest"}]}, compared) is None
