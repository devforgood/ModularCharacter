"""Assembly order and category findings."""
from __future__ import annotations

from modularcharacter.core.assembly.order import assembly_order, category_findings


def entries(*pairs: tuple[str, str]) -> list[dict]:
    return [{"part_id": part_id, "category": category} for part_id, category in pairs]


def test_body_first_then_by_category_then_by_id() -> None:
    plan = entries(("part-z", "accessory"), ("part-b", "clothing"), ("part-a", "clothing"),
                   ("part-h", "hair"), ("part-y", "body"), ("part-x", "head"))
    assert [entry["part_id"] for entry in assembly_order(plan)] == [
        "part-y", "part-x", "part-h", "part-a", "part-b", "part-z"]
    assert assembly_order(list(reversed(plan))) == assembly_order(plan)


def test_unrecognized_category_goes_last() -> None:
    plan = entries(("part-a", "wings"), ("part-b", "unknown"), ("part-c", "body"))
    assert [entry["part_id"] for entry in assembly_order(plan)] == ["part-c", "part-b", "part-a"]


def test_category_findings() -> None:
    assert category_findings(entries(("a", "body"), ("b", "head"), ("c", "clothing"),
                                     ("d", "clothing"))) == []
    assert category_findings(entries(("a", "hair"))) == ["No body part."]
    assert category_findings(entries(("a", "body"), ("b", "body"), ("c", "head"),
                                     ("d", "head"))) == [
        "2 parts have the category body.", "2 parts have the category head."]
