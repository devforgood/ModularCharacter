"""Crossings of parts of different assets that a person approved, kept for later.

Parts of two assets have no asset that says how they crossed before assembly, so every
assembly that has both would ask about the same crossing again. When a person approves
the check `intersections` and asks for it, each such crossing is kept: the two files, the
skeleton they were bound to, the figures that were measured, and whose approval it was.
Another assembly of the same two files on the same skeleton is then compared with that,
as parts of one asset are compared with their baseline.

Nothing is kept unless a person approved it, a larger crossing is asked about again, and
withdrawing the approval ends the record. No limit follows from these figures.
Standard library only.
"""
from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from modularcharacter.core.validation.baseline import (
    APPROVED_IN_ASSEMBLY, APPROVED_PAIR, AS_GIVEN, MEASURED_BY_APPROVAL,
)
from modularcharacter.core.validation.intersections import describe_copy

PAIRS_DIR = "pair-baselines"        # in the output root
PAIR_SCHEMA_VERSION = "1.0"
CHECK = "intersections"
# What a record says of the approval it rests on.
_APPROVAL = ("approval_id", "reviewer", "approved_at", "kind", "note")


def pair_id(files: Iterable[str], target_skeleton_profile_id: str) -> str:
    """The ID of two part files (their SHA-256, in any order) on one skeleton."""
    key = "|".join(["pair-v1", *sorted(files), target_skeleton_profile_id])
    return "pair-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _parts(plan: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["part_id"]: entry for entry in plan.get("parts") or []}


def _placed_otherwise(plan: Mapping[str, Any]) -> dict[str, str]:
    """The parts of a plan that are not in the assembly as their files have them, and
    why: a crossing of theirs is not one of two files."""
    found = {entry["part_id"]: "an anchor placed it" for entry in plan.get("parts") or []
             if entry.get("attachment_anchor") == "bone"}
    found.update({part["part_id"]: "its vertices were moved to a body candidate"
                  for part in (plan.get("assembly") or {}).get("parts") or []
                  if part.get("body_candidate")})
    return found


def _why_not(plan: Mapping[str, Any], pair: Mapping[str, Any],
             origin: Mapping[str, Any]) -> str | None:
    """Why the crossing of a pair cannot be kept, None when it can."""
    parts, moved = _parts(plan), _placed_otherwise(plan)
    first, second = parts.get(pair["a"]), parts.get(pair["b"])
    if first is None or second is None or not all(
            (part.get("file") or {}).get("sha256") for part in (first, second)):
        return "the plan does not say which files they are"
    if first.get("source_asset_id") == second.get("source_asset_id"):
        return "they are of one asset, whose own baseline says how they crossed"
    if origin["origin"] != "no_baseline" and origin["measured_on"] not in MEASURED_BY_APPROVAL:
        return "their baseline is not a person's approval"
    for part in (first, second):
        if why := moved.get(part["part_id"]):
            return f"{part['part_id']} is not where its file has it: {why}"
    if describe_copy(pair):
        return "they are the same surface twice, not two parts that cross"
    if not plan.get("target_skeleton_profile_id"):
        return "the plan does not name its skeleton"
    return None


def pairs_to_keep(plan: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """The crossings a validation sent to review that can be kept when a person approves
    them, as they were measured, and a sentence for each that cannot."""
    validation = plan.get("validation") or {}
    origins = {(entry["a"], entry["b"]): entry
               for entry in validation.get("intersection_origins") or []}
    kept, left = [], []
    for pair in (validation.get("measurements") or {}).get("intersections") or []:
        origin = origins.get(tuple(sorted((pair["a"], pair["b"]))))
        if not pair.get("face_pairs") or origin is None or origin["origin"] in AS_GIVEN:
            continue
        if why := _why_not(plan, pair, origin):
            left.append(f"{pair['a']} and {pair['b']}: {why}.")
        else:
            kept.append(dict(pair))
    return kept, left


def with_pair(document: Mapping[str, Any] | None, plan: Mapping[str, Any],
              pair: Mapping[str, Any], approval: Mapping[str, Any],
              tool_version: str) -> dict[str, Any]:
    """The record of a pair with the crossing of `plan` that `approval` accepted. What the
    record said before is kept in `superseded`."""
    parts = _parts(plan)
    files = [{"part_id": part, "source_asset_id": parts[part].get("source_asset_id"),
              "sha256": parts[part]["file"]["sha256"]} for part in sorted((pair["a"], pair["b"]))]
    skeleton = plan["target_skeleton_profile_id"]
    document = document or {}
    earlier = document.get("standing")
    return {
        "schema_version": PAIR_SCHEMA_VERSION,
        "pair_id": pair_id((part["sha256"] for part in files), skeleton),
        "target_skeleton_profile_id": skeleton,
        "parts": files,
        "standing": {
            "assembly_id": plan["assembly_id"],
            "validated_at": plan["validation"].get("validated_at"),
            "tool": {"name": "modularcharacter", "version": tool_version},
            "pair": dict(pair),
            "approval": {key: approval.get(key) for key in _APPROVAL},
        },
        "superseded": [*document.get("superseded", []), *([earlier] if earlier else [])],
    }


def without_approval_of(document: Mapping[str, Any], approvals: Collection[str],
                        withdrawn_at: str) -> dict[str, Any] | None:
    """The record of a pair after these approvals (IDs) were taken back: nothing stands in
    it then. None when it rests on none of them."""
    standing = document.get("standing")
    if not standing or standing["approval"]["approval_id"] not in approvals:
        return None
    return {**document, "standing": None,
            "superseded": [*document.get("superseded", []),
                           {**standing, "withdrawn_at": withdrawn_at}]}


def standing_pair(document: Mapping[str, Any] | None, files: Mapping[str, str],
                  target_skeleton_profile_id: str | None) -> dict[str, Any] | None:
    """What the record says of two parts (`files`: part ID to SHA-256) on a skeleton, as
    a baseline of theirs. None when nothing stands in it, or when it is of other files,
    other parts or another skeleton."""
    standing = (document or {}).get("standing")
    if (not standing or not target_skeleton_profile_id or len(files) != 2
            or document["target_skeleton_profile_id"] != target_skeleton_profile_id
            or {part["part_id"]: part["sha256"] for part in document["parts"]} != dict(files)
            or {standing["pair"]["a"], standing["pair"]["b"]} != set(files)
            or not standing["approval"]["approval_id"]):
        return None
    a, b = sorted(files)
    return {"a": a, "b": b, "measured_on": APPROVED_IN_ASSEMBLY, "pair": dict(standing["pair"]),
            "pair_id": document["pair_id"], "assembly_id": standing["assembly_id"],
            "approval": dict(standing["approval"])}


def candidates(plan: Mapping[str, Any],
               baselines: Mapping[tuple[str, str], Mapping[str, Any]]
               ) -> list[tuple[str, dict[str, str]]]:
    """The pairs of a plan that a record may speak for, as pair ID and files: of different
    assets, where their files have them, and without a baseline other than an approval."""
    skeleton, moved = plan.get("target_skeleton_profile_id"), _placed_otherwise(plan)
    if not skeleton:
        return []
    parts = sorted((entry for entry in plan.get("parts") or []
                    if entry["part_id"] not in moved and (entry.get("file") or {}).get("sha256")),
                   key=lambda entry: entry["part_id"])
    found = []
    for index, first in enumerate(parts):
        for second in parts[index + 1:]:
            known = baselines.get((first["part_id"], second["part_id"]))
            if (first.get("source_asset_id") == second.get("source_asset_id")
                    or known and known["measured_on"] != APPROVED_PAIR):
                continue
            files = {part["part_id"]: part["file"]["sha256"] for part in (first, second)}
            found.append((pair_id(files.values(), skeleton), files))
    return found


def rested_on(origins: Sequence[Mapping[str, Any]],
              kept: Mapping[tuple[str, str], Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The kept pairs without which a crossing of an assembly would need review."""
    return [{key: kept[entry["a"], entry["b"]][key]
             for key in ("a", "b", "pair_id", "assembly_id", "approval")}
            for entry in origins if entry["origin"] == APPROVED_PAIR
            and entry["measured_on"] == APPROVED_IN_ASSEMBLY]
