"""Animation track coverage against a target skeleton."""

from modularcharacter.core.validation.animation import animation_track_coverage


def test_all_skeleton_bones_have_tracks() -> None:
    result = animation_track_coverage(["root", "spine", "arm"], ["root", "spine", "arm"])
    assert result["matched_bone_count"] == 3
    assert result["missing_bones"] == []
    assert result["unmatched_tracks"] == []
    assert result["coverage_ratio"] == 1.0


def test_missing_and_unmatched_tracks_are_reported_separately() -> None:
    result = animation_track_coverage(
        ["root", "spine", "weapon_socket"], ["root", "spine", "arm", "hand"]
    )
    assert result["matched_bones"] == ["root", "spine"]
    assert result["missing_bones"] == ["arm", "hand"]
    assert result["unmatched_tracks"] == ["weapon_socket"]
    assert result["coverage_ratio"] == 0.5


def test_names_use_unreal_namespace_and_bone_rules() -> None:
    result = animation_track_coverage(
        ["Rig:Left Arm", "Rig:root"], ["Left Arm", "root", "Right Arm"]
    )
    assert result["matched_bones"] == ["Left-Arm", "root"]
    assert result["missing_bones"] == ["Right-Arm"]


def test_unreal_names_compare_case_insensitively() -> None:
    result = animation_track_coverage(["ROOT", "Spine"], ["root", "spine"])
    assert result["matched_bone_count"] == 2
    assert result["coverage_ratio"] == 1.0


def test_empty_skeleton_has_no_division_or_false_coverage() -> None:
    result = animation_track_coverage(["root"], [])
    assert result["coverage_ratio"] is None
    assert result["missing_bones"] == []
    assert result["unmatched_tracks"] == ["root"]
