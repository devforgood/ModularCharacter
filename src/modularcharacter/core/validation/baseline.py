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



# How a crossing in an assembly stands to the baseline of the asset its parts are from.
ORIGINS = (
    "source_asset",   # as in the asset as it was given: nothing for a person to look at
    "derived_copy",   # as when extracted, but from a copy the pipeline changed first
    "increased",      # more than the baseline says
    "no_baseline",    # parts of different assets, or no baseline of these part files
)
# The figures a growth is judged by, per part. The number of face pairs is recorded
# and not judged: it changes by one or two when a file format writes the same mesh.
JUDGED = ("area", "max_distance")


def _sides(pair: Mapping[str, Any], first: str) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    """The two sides of a pair with `first`'s side first, whatever order it was measured in."""
    a, b = pair.get("in_a") or {}, pair.get("in_b") or {}
    return (a, b) if pair.get("a") == first else (b, a)


def compare_crossing(pair: Mapping[str, Any], base: Mapping[str, Any] | None,
                     measured_on: str | None, tolerance: float) -> dict[str, Any]:
    """Where a measured crossing of two parts comes from.

    `base` is what `baseline_pair` returned for the two parts, `measured_on` what
    their baseline was measured on. A crossing counts as grown when, on either
    part, the crossing area or its reach exceeds the baseline's by more than
    `tolerance` (a share: 0.01 is one percent), or when the baseline has no
    crossing at all.
    """
    first, second = sorted((pair["a"], pair["b"]))
    found: dict[str, Any] = {"a": first, "b": second, "face_pairs": pair["face_pairs"],
                             "baseline_face_pairs": None, "measured_on": None,
                             "growth": []}
    if base is None:
        return {**found, "origin": "no_baseline"}
    found.update(baseline_face_pairs=base["face_pairs"], measured_on=measured_on)
    now, before = _sides(pair, first), _sides(base, first)
    for part, side, was in zip((first, second), now, before, strict=True):
        for figure in JUDGED:
            value, old = side.get(figure), was.get(figure)
            if value is None:
                continue
            if old is None or value > old * (1.0 + tolerance):
                found["growth"].append({"part": part, "figure": figure,
                                        "baseline": old, "measured": value})
    if not base["face_pairs"] and pair["face_pairs"] and not found["growth"]:
        # Nothing to compare the sides with: a crossing where there was none.
        found["growth"].append({"part": None, "figure": "face_pairs", "baseline": 0,
                                "measured": pair["face_pairs"]})
    if found["growth"]:
        return {**found, "origin": "increased"}
    return {**found, "origin": "source_asset" if measured_on == "source" else "derived_copy"}


def describe_origin(found: Mapping[str, Any]) -> str:
    """One sentence on where a crossing comes from, to follow its description."""
    if found["origin"] == "no_baseline":
        return ("There is no baseline for these two parts: they are of different assets, "
                "or their files are not the ones a baseline was measured on.")
    if found["origin"] == "increased":
        grown = "; ".join(
            f"{entry['figure']} of {entry['part']} {entry['baseline']:.4g} -> "
            f"{entry['measured']:.4g}" if entry["part"] and entry["baseline"] is not None
            else f"{entry['figure']} {entry['baseline'] or 0} -> {entry['measured']}"
            for entry in found["growth"])
        return (f"More than when the parts were extracted "
                f"({found['baseline_face_pairs']} face pairs then): {grown}.")
    if found["origin"] == "derived_copy":
        return (f"As when the parts were extracted ({found['baseline_face_pairs']} face pairs), "
                "but they were cut from a copy the pipeline had changed first (a converted "
                "pose, cloth given bones, a cut boundary): what that change added is not known.")
    return (f"As in the asset as it was given ({found['baseline_face_pairs']} face pairs "
            "when its parts were extracted).")
