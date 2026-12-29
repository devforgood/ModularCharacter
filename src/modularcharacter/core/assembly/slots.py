"""Garments that take the same place on the body (docs/ASSEMBLY.md#garment-slots).

A garment's slot comes from its `subcategory`, which a category rule or a person gave;
no shape is looked at. The configuration lists the slots and the names that count as each.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

GARMENT_SLOTS = "garment_slots"      # the name of the check
GARMENT_CATEGORIES = ("clothing", "accessory")
# A name in two lists takes both places. A slot's own name always counts as one of its names.
DEFAULT_SLOTS: dict[str, list[str]] = {
    "top": ["shirt", "blouse", "sweater", "hoodie", "vest", "jacket", "coat", "dress", "robe"],
    "bottom": ["trousers", "pants", "jeans", "shorts", "skirt", "dress", "robe"],
    "footwear": ["shoe", "shoes", "boot", "boots", "sandals"],
    "gloves": ["glove", "gauntlet", "gauntlets"],
    "headwear": ["hat", "cap", "hood", "helmet"],
}


def _plain(name: str) -> str:
    return name.strip().casefold()


def _origin(entry: Mapping[str, Any]) -> tuple[str, str]:
    """The asset a garment was made in: for a converted one that of the garment it was
    converted from. A part that names no asset stands for itself."""
    asset = ((entry.get("conversion") or {}).get("source") or {}).get("asset_id")
    asset = asset or entry.get("source_asset_id")
    return ("asset", asset) if asset else ("part", entry["part_id"])


def judge_slots(entries: Sequence[Mapping[str, Any]],
                slots: Mapping[str, Sequence[str]]) -> dict[str, Any]:
    """`result`, `findings` and what they rest on, for the entries of a plan.

    Garments of different assets in one slot need review: a jacket over a shirt is
    right, two shirts are not, and names do not tell which it is. What one asset has in
    a slot is as the asset was given, such as a left and a right boot, and is not asked
    about. Clothing whose subcategory is in no slot is listed as `unplaced`: it was not
    judged. An accessory in no slot is nothing unusual and is not listed.
    """
    names = {slot: {_plain(slot), *map(_plain, known)} for slot, known in slots.items()}
    placed: dict[str, list[Mapping[str, Any]]] = {}
    unplaced = []
    garments = sorted((entry for entry in entries
                       if entry.get("category") in GARMENT_CATEGORIES),
                      key=lambda entry: entry["part_id"])
    for entry in garments:
        name = _plain(entry.get("subcategory") or "")
        found = [slot for slot in sorted(names) if name in names[slot]]
        for slot in found:
            placed.setdefault(slot, []).append(entry)
        if not found and entry["category"] == "clothing":
            unplaced.append(entry["part_id"])

    shared: dict[tuple[str, ...], list[str]] = {}    # the same garments, in these slots
    for slot, worn in sorted(placed.items()):
        if len({_origin(entry) for entry in worn}) > 1:
            shared.setdefault(tuple(entry["part_id"] for entry in worn), []).append(slot)
    subcategories = {entry["part_id"]: entry.get("subcategory") for entry in garments}
    findings = [
        f"{len(parts)} garments, not all of one asset, are in the slot {' and '.join(where)}: "
        + ", ".join(f"{part} ({subcategories[part]})" for part in parts)
        + ". Worn over each other they may be right; two for one place are not."
        for parts, where in shared.items()]
    # Alone, or all of one asset, a garment without a slot has nothing to be compared with.
    note = None
    if unplaced and len({_origin(entry) for entry in garments}) > 1:
        note = ("Not compared with the other garments, because their subcategory is in no "
                f"slot of the configuration: {', '.join(unplaced)}.")
    return {"result": "needs_review" if findings else "passed", "findings": findings,
            "parts": {"slots": {slot: [entry["part_id"] for entry in worn]
                                for slot, worn in sorted(placed.items())},
                      "unplaced": unplaced, "note": note}}
