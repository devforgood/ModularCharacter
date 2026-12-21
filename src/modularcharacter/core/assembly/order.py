"""Order and category checks for an assembly plan (docs/ASSEMBLY.md)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

# Base first: the body is what the other parts are fitted to.
CATEGORY_ORDER = ("body", "head", "hair", "clothing", "accessory", "unknown")
SINGLE_CATEGORIES = ("body", "head", "hair")


def assembly_order(entries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Plan entries in the order they are assembled: by category, then by part ID."""
    def key(entry: Mapping[str, Any]) -> tuple[int, str]:
        category = entry.get("category")
        rank = CATEGORY_ORDER.index(category) if category in CATEGORY_ORDER else len(CATEGORY_ORDER)
        return rank, entry["part_id"]
    return sorted(entries, key=key)


def category_findings(entries: Sequence[Mapping[str, Any]]) -> list[str]:
    """Describe category combinations a reviewer should look at.

    These do not stop the assembly: a character without hair, or with two
    layered bodies, can be intended. They do mark it for review.
    """
    counts = Counter(entry.get("category") for entry in entries)
    findings = []
    if counts["body"] == 0:
        findings.append("No body part.")
    for category in SINGLE_CATEGORIES:
        if counts[category] > 1:
            findings.append(f"{counts[category]} parts have the category {category}.")
    return findings
