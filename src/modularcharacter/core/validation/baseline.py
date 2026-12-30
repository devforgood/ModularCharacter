"""The baseline of an asset: where its own parts cut into each other before assembly.

Sound characters cross themselves: tight clothes, belts, hair on a collar. What the
parts of one asset do to each other when they are extracted or separated is recorded
here, so that validation can tell a crossing the asset always had from one that
assembly, or a change after extraction, added. Nothing here judges a crossing.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

BASELINE_NAME = "intersection-baseline.json"
BASELINE_SCHEMA_VERSION = "1.3"   # 1.3: `carried_over`, for a converted garment
# What the parts were cut from: the asset as it was given, or a copy of it that the
# pipeline changed first (a converted pose, cloth cut free and given bones).
MEASURED_ON = ("source", "derived_copy")
# What a plan says a pair was measured on when no asset had it: a converted garment on its
# reference body, as in the conversion record that a person approved.
APPROVED_PAIR = "approved_pair"
# The same for any two parts of different assets whose crossing a person approved in an
# assembly and asked to keep (pairs.py). Its crossings have the origin `approved_pair` too.
APPROVED_IN_ASSEMBLY = "approved_in_assembly"
MEASURED_BY_APPROVAL = (APPROVED_PAIR, APPROVED_IN_ASSEMBLY)


def make_baseline(*, asset_id: str, measured_on: str, part_files: Mapping[str, str],
                  measured: Mapping[str, Any], measured_at: str,
                  tool_version: str,
                  converted_from: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The record of one measurement. `part_files` maps part IDs to the SHA-256 of the
    files that were measured; the baseline describes these files and no others.

    `converted_from` (`asset_id`, `sha256`) names the asset as it was given when the
    parts were cut from a copy in a converted pose and the measurement was asked to
    compare with it; whether it could is in `measured["before_conversion"]`."""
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
        **({"before_conversion": {
            "asset_id": converted_from["asset_id"], "sha256": converted_from["sha256"],
            **measured["before_conversion"]}}
           if converted_from and measured.get("before_conversion") else {}),
        "parts": dict(sorted(part_files.items())),
        "pair_count": expected,
        "pairs": pairs,
        **({"open_edges": measured["open_edges"]} if measured.get("open_edges") else {}),
    }


def seam_baseline(baseline: Mapping[str, Any] | None, part_id: str,
                  sha256: str) -> dict[str, Any] | None:
    """What `baseline` says of the open edges of a part, for validation to compare an
    assembly with: where they are, and which of them the asset as it was given does
    not have. None when the baseline does not describe the part file as it is now,
    or its edges were not compared with the asset as it was given."""
    if not baseline or baseline.get("parts", {}).get(part_id) != sha256:
        return None
    recorded = baseline.get("open_edges") or {}
    part = (recorded.get("parts") or {}).get(part_id)
    if part is None or recorded.get("compared_with") is None or part.get("as_given") is None:
        return None
    return {"compared_with": recorded["compared_with"], "tolerance": recorded["tolerance"],
            "edges": part["edges"], "not_as_given": part["not_as_given"]}


def carried_over(baseline: Mapping[str, Any] | None, source: Mapping[str, Any], *,
                 asset_id: str, part_id: str, sha256: str, scale: float,
                 offset: Sequence[float], conversion_id: str, tool_version: str,
                 fitted: Sequence[Sequence[float]] | None = None) -> dict[str, Any] | None:
    """The baseline of a converted garment, from that of the part it was made of: its open
    edges where the scale and the offset put them, and which of them the asset the garment
    is from does not have. Nothing is measured again. `fitted` are the same edges where the
    conversion put them, when it did more than scale and move the garment. None when `baseline` cannot speak for
    the part (`source`: `asset_id`, `part_id`, `file_sha256`)."""
    seams = seam_baseline(baseline, source["part_id"], source["file_sha256"])
    if seams is None:
        return None
    edges = [[round(scale * value + offset[at % 3], 6) for at, value in enumerate(edge)]
             for edge in seams["edges"]] if fitted is None else [list(edge) for edge in fitted]
    return {
        "schema_version": BASELINE_SCHEMA_VERSION,
        "asset_id": asset_id,
        "measured_at": baseline["measured_at"],
        "tool": {"name": "modularcharacter", "version": tool_version},
        "blender_version": baseline["blender_version"],
        "measured_on": "derived_copy",
        "carried_over": {"conversion_id": conversion_id,
                         **{key: source[key] for key in ("asset_id", "part_id", "file_sha256")}},
        "parts": {part_id: sha256},
        "pair_count": 0,
        "pairs": [],
        "open_edges": {
            "compared_with": seams["compared_with"], "tolerance": scale * seams["tolerance"],
            "weld_tolerance": baseline["open_edges"]["weld_tolerance"],
            "parts": {part_id: {"count": len(edges),
                                "as_given": len(edges) - len(seams["not_as_given"]),
                                "not_as_given": seams["not_as_given"], "edges": edges}}},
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
    "approved_pair",  # of two assets, and as a person approved it for these two files
    "derived_copy",   # as when extracted, but from a copy the pipeline changed first
    "before_conversion",  # from a copy in a converted pose, and as before the conversion
    "increased",      # more than the baseline says
    "no_baseline",    # parts of different assets, or no baseline of these part files
)
# The figures a growth is judged by, per part. The number of face pairs is recorded
# and not judged: it changes by one or two when a file format writes the same mesh.
JUDGED = ("area", "max_distance")
# Origins that leave nothing for a person to look at.
AS_GIVEN = ("source_asset", "before_conversion", APPROVED_PAIR)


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
                             "growth": [], "added_by_conversion": None}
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
    if measured_on == "source":
        return {**found, "origin": "source_asset"}
    if measured_on in MEASURED_BY_APPROVAL:
        return {**found, "origin": APPROVED_PAIR}
    found["added_by_conversion"] = added_by_conversion(base, first, tolerance)
    return {**found, "origin": "derived_copy" if found["added_by_conversion"] != []
            else "before_conversion"}


def added_by_conversion(base: Mapping[str, Any], first: str,
                        tolerance: float) -> list[dict[str, Any]] | None:
    """What a pose conversion added to a baseline crossing, or None when the baseline
    was not also measured as the parts were before the conversion.

    On either part, the conversion added to the crossing when the area of the
    triangles that cross now and did not before exceeds `tolerance` as a share of
    the crossing area, or when the crossing reaches farther than before by more
    than `tolerance`. An empty list: the asset as it was given crossed like this.
    """
    earlier, added = base.get("before_conversion"), base.get("added_by_conversion")
    if not isinstance(earlier, Mapping) or not isinstance(added, Mapping):
        return None
    second = base["b"] if base["a"] == first else base["a"]
    found = []
    for part, now, was, new in zip(
            (first, second), _sides(base, first), _sides({**earlier, "a": base["a"]}, first),
            _sides({**added, "a": base["a"]}, first), strict=True):
        area, reach = now.get("area"), now.get("max_distance")
        if new.get("area") is None or area is None or new["area"] > area * tolerance:
            found.append({"part": part, "figure": "area", "before": 0.0,
                          "added": new.get("area")})
        old = was.get("max_distance")
        if reach is not None and (old is None or reach > old * (1.0 + tolerance)):
            found.append({"part": part, "figure": "max_distance", "before": old,
                          "added": reach})
    return found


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
        when = {APPROVED_PAIR: "in the conversion a person approved",
                APPROVED_IN_ASSEMBLY: "in the assembly in which a person approved it"}.get(
                    found["measured_on"], "when the parts were extracted")
        return (f"More than {when} "
                f"({found['baseline_face_pairs']} face pairs then): {grown}.")
    if found["origin"] == "derived_copy" and found.get("added_by_conversion"):
        added = "; ".join(
            f"{entry['figure']} of {entry['part']} "
            + (f"{entry['added']:.4g} on faces that did not cross"
               if entry["figure"] == "area" and entry["added"] is not None
               else f"{entry['before']:.4g} -> {entry['added']:.4g}"
               if entry["before"] is not None and entry["added"] is not None
               else "not measured before")
            for entry in found["added_by_conversion"])
        return (f"As when the parts were extracted ({found['baseline_face_pairs']} face pairs), "
                f"but the pose conversion before that added to it: {added}.")
    if found["origin"] == "derived_copy":
        return (f"As when the parts were extracted ({found['baseline_face_pairs']} face pairs), "
                "but they were cut from a copy the pipeline had changed first (a converted "
                "pose, cloth given bones, a cut boundary): what that change added is not known.")
    if found["origin"] == "before_conversion":
        return (f"As when the parts were extracted ({found['baseline_face_pairs']} face pairs) "
                "from a copy in a converted pose, and the conversion added nothing to it: "
                "the asset as it was given crossed there already.")
    if found["origin"] == APPROVED_PAIR and found["measured_on"] == APPROVED_IN_ASSEMBLY:
        return (f"As a person approved it for these two files "
                f"({found['baseline_face_pairs']} face pairs).")
    if found["origin"] == APPROVED_PAIR:
        return (f"As in the conversion of these two files that a person approved "
                f"({found['baseline_face_pairs']} face pairs).")
    return (f"As in the asset as it was given ({found['baseline_face_pairs']} face pairs "
            "when its parts were extracted).")
