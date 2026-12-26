"""Compare animation bone tracks with the bones in an Unreal skeleton."""

from __future__ import annotations

from collections.abc import Sequence

from modularcharacter.core.export.naming import unreal_name


def animation_track_coverage(
    track_names: Sequence[str], skeleton_bone_names: Sequence[str]
) -> dict[str, object]:
    """Report which target-skeleton bones have a named animation track.

    Names are normalized with the same FBX/Unreal naming rule used by export
    verification, then compared case-insensitively as Unreal FNames are.
    This measures track presence, not meaningful motion or runtime retargeting.
    """
    tracks = {
        unreal_name(str(name), bone=True).casefold(): unreal_name(str(name), bone=True)
        for name in track_names
    }
    bones = {
        unreal_name(str(name), bone=True).casefold(): unreal_name(str(name), bone=True)
        for name in skeleton_bone_names
    }
    matched_keys = sorted(tracks.keys() & bones.keys())
    missing_keys = sorted(bones.keys() - tracks.keys())
    unmatched_keys = sorted(tracks.keys() - bones.keys())

    def values(keys: list[str], source: dict[str, str]) -> list[str]:
        return sorted((source[key] for key in keys), key=str.casefold)

    matched = values(matched_keys, bones)
    missing = values(missing_keys, bones)
    unmatched = values(unmatched_keys, tracks)
    total = len(bones)
    return {
        "skeleton_bone_count": total,
        "animation_track_count": len(tracks),
        "matched_bone_count": len(matched),
        "missing_bone_count": len(missing),
        "unmatched_track_count": len(unmatched),
        "coverage_ratio": len(matched) / total if total else None,
        "matched_bones": matched,
        "missing_bones": missing,
        "unmatched_tracks": unmatched,
    }
