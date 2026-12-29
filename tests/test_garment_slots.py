"""Two garments for one place on the body, found by their subcategory."""
import pytest

from modularcharacter.config import ConfigError, parse_config
from modularcharacter.core.assembly.slots import DEFAULT_SLOTS, judge_slots


def garment(part_id: str, subcategory: str | None, asset: str | None = "asset-1",
            category: str = "clothing", converted_from: str | None = None) -> dict:
    return {"part_id": part_id, "category": category, "subcategory": subcategory,
            "source_asset_id": asset,
            "conversion": {"source": {"asset_id": converted_from}} if converted_from else None}


def judge(*entries: dict, slots: dict | None = None) -> dict:
    return judge_slots(entries, DEFAULT_SLOTS if slots is None else slots)


def test_garments_of_two_assets_in_one_slot_need_review() -> None:
    found = judge(garment("part-b", "Shirt", "asset-2"), garment("part-a", "jacket"),
                  garment("part-c", "boots", "asset-2"))
    assert found["result"] == "needs_review"
    assert found["findings"] == [
        "2 garments, not all of one asset, are in the slot top: part-a (jacket), "
        "part-b (Shirt). Worn over each other they may be right; two for one place are not."]
    assert found["parts"] == {"slots": {"footwear": ["part-c"], "top": ["part-a", "part-b"]},
                              "unplaced": [], "note": None}
    assert judge(garment("part-a", "jacket"), garment("part-b", "trousers", "asset-2"))[
        "result"] == "passed"


def test_what_one_asset_has_in_a_slot_is_as_it_was_given() -> None:
    boots = garment("part-a", "boot"), garment("part-b", "boot")
    assert judge(*boots)["result"] == "passed"
    assert judge(*boots, garment("part-c", "sandals", "asset-2"))["result"] == "needs_review"


def test_a_converted_garment_belongs_to_the_asset_it_was_converted_from() -> None:
    left = garment("part-a", "boot", "asset-10", converted_from="asset-1")
    right = garment("part-b", "boot", "asset-11", converted_from="asset-1")
    assert judge(left, right)["result"] == "passed"
    assert judge(left, garment("part-c", "boot", "asset-2"))["result"] == "needs_review"


def test_parts_that_name_no_asset_are_not_taken_for_one() -> None:
    assert judge(garment("part-a", "hat", None), garment("part-b", "hat", None))[
        "result"] == "needs_review"


def test_a_dress_takes_two_places_and_is_named_once_for_both() -> None:
    [said] = judge(garment("part-a", "dress"), garment("part-b", "robe", "asset-2"))["findings"]
    assert "in the slot bottom and top:" in said
    [said] = judge(garment("part-a", "dress"), garment("part-b", "skirt", "asset-2"))["findings"]
    assert "in the slot bottom:" in said


def test_an_accessory_counts_and_other_categories_do_not() -> None:
    hat = garment("part-a", "hat")
    helmet = garment("part-b", "helmet", "asset-2", category="accessory")
    assert judge(hat, helmet)["result"] == "needs_review"
    assert judge(hat, {**helmet, "category": "hair"})["result"] == "passed"


def test_clothing_in_no_slot_is_said_not_to_be_judged() -> None:
    entries = (garment("part-a", None), garment("part-b", "armor", "asset-2"),
               garment("part-c", "sword", "asset-2", category="accessory"))
    found = judge(*entries)
    assert found["result"] == "passed" and found["parts"]["unplaced"] == ["part-a", "part-b"]
    assert found["parts"]["note"].endswith("no slot of the configuration: part-a, part-b.")
    # There is nothing of another asset it could have been compared with.
    alone = judge(entries[0], {**entries[0], "part_id": "part-d"})
    assert alone["parts"]["unplaced"] == ["part-a", "part-d"] and alone["parts"]["note"] is None


def test_the_slots_are_configured_and_replace_the_built_in_ones() -> None:
    assert parse_config(None).assembly.garment_slots == DEFAULT_SLOTS
    slots = parse_config({"assembly": {"garment_slots": {"outer": ["jacket"], "inner": []}}}
                         ).assembly.garment_slots
    assert slots == {"outer": ["jacket"], "inner": []}
    entries = garment("part-a", "jacket"), garment("part-b", "inner", "asset-2")
    assert judge(*entries, slots=slots)["result"] == "passed"
    assert judge(garment("part-a", "outer"), garment("part-b", "Jacket", "asset-2"),
                 slots=slots)["result"] == "needs_review"
    for wrong in ({"": ["x"]}, {"top": [" "]}, {"top": "shirt"}):
        with pytest.raises(ConfigError, match="garment_slots"):
            parse_config({"assembly": {"garment_slots": wrong}})
