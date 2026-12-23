"""The baseline of an asset: where its own parts cut into each other before assembly.

Sound characters cross themselves: tight clothes, belts, hair on a collar. What the
parts of one asset do to each other when they are extracted or separated is recorded
here, so that validation can tell a crossing the asset always had from one that
assembly, or a change after extraction, added. Nothing here judges a crossing.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

BASELINE_NAME = "intersection-baseline.json"
BASELINE_SCHEMA_VERSION = "1.0"
# What the parts were cut from: the asset as it was given, or a copy of it that the
# pipeline changed first (a converted pose, cloth cut free and given bones).
MEASURED_ON = ("source", "derived_copy")


def make_baseline(*, asset_id: str, measured_on: str, part_files: Mapping[str, str],
                  measured: Mapping[str, Any], measured_at: str,
                  tool_version: str) -> dict[str, Any]:
    """The record of one measurement. `part_files` maps part IDs to the SHA-256 of the
    files that were measured; the baseline describes these files and no others."""
    if measured_on not in MEASURED_ON:
        raise ValueError(f"measured_on must be one of {MEASURED_ON}, not {measured_on!r}")
    known = set(part_files)
    pairs = sorted(measured["pairs"], key=lambda pair: (pair["a"], pair["b"]))
    for pair in pairs:
        if not {pair["a"], pair["b"]} <= known:
            raise ValueError(f"A measured pair names a part that was not given: "
                             f"{pair['a']}, {pair['b']}")
    expected = len(known) * (len(known) - 1) // 2
    if measured["pair_count"] != expected:
        raise ValueError(f"{measured['pair_count']} pairs were measured, "
                         f"{expected} were expected of {len(known)} parts.")
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "asset_id": asset_id,
        "measured_at": measured_at,
        "tool": {"name": "modularcharacter", "version": tool_version},
        "blender_version": measured["blender"]["version"],
        "measured_on": measured_on,
        "parts": dict(sorted(part_files.items())),
        "pair_count": expected,
        "pairs": pairs,
    }


def baseline_pair(baseline: Mapping[str, Any] | None, first: str, second: str,
                  part_files: Mapping[str, str]) -> dict[str, Any] | None:
    """What `baseline` says about the crossing of two parts, or None when it does not
    describe both of them as they are now (`part_files`: part ID to SHA-256).

    A pair that was measured and did not cross is `{"face_pairs": 0}`.
    """
    if not baseline:
        return None
    recorded = baseline.get("parts", {})
    for part in (first, second):
        if part not in recorded or recorded[part] != part_files.get(part):
            return None
    for pair in baseline.get("pairs", []):
        if {pair["a"], pair["b"]} == {first, second}:
            return dict(pair)
    return {"a": first, "b": second, "face_pairs": 0}

