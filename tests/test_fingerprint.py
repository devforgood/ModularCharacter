from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.rigging import fingerprint
from modularcharacter.core.rigging.fingerprint import (
    bind_pose_fingerprint,
    build_skeleton_profile,
    deform_parents,
    deform_rest_matrices,
    parents_first,
    profiles_from_report,
    same_bind_pose,
    structural_fingerprint,
)
from modularcharacter.core.rigging.status import asset_rig_class, part_rig_class

SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "skeleton-profile.schema.json"
IDENTITY = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]


def at(x: float, y: float, z: float) -> list[list[float]]:
    return [[1.0, 0, 0, x], [0, 1.0, 0, y], [0, 0, 1.0, z], [0, 0, 0, 1.0]]


def bone(name: str, parent: str | None, z: float, *, deform: bool = True, x: float = 0.0) -> dict:
    return {"name": name, "parent": parent, "use_deform": deform, "matrix_local": at(x, 0.0, z)}


def rig() -> list[dict]:
    return [
        bone("Hips", None, 1.0),
        bone("Spine", "Hips", 1.2),
        bone("Head", "Spine", 1.6),
        bone("Arm_L", "Spine", 1.4, x=0.2),
        bone("Arm_R", "Spine", 1.4, x=-0.2),
    ]


def both(bones: list[dict], world=IDENTITY) -> tuple[str, str]:
    return structural_fingerprint(bones), bind_pose_fingerprint(bones, world)


def test_fingerprints_have_the_contract_format() -> None:
    for value in both(rig()):
        assert value.startswith("sha256:") and len(value) == 7 + 64
        assert value[7:] == value[7:].lower()
    assert structural_fingerprint(rig()) != bind_pose_fingerprint(rig(), IDENTITY)


def test_same_rig_gives_the_same_fingerprints() -> None:
    assert both(rig()) == both(rig())


def test_bone_order_does_not_matter() -> None:
    assert both(list(reversed(rig()))) == both(rig())


def test_renamed_bone_changes_both_fingerprints() -> None:
    renamed = rig()
    renamed[2] = bone("Skull", "Spine", 1.6)
    structural, bind = both(renamed)
    assert structural != structural_fingerprint(rig())
    assert bind != bind_pose_fingerprint(rig(), IDENTITY)


def test_changed_bind_pose_changes_only_the_bind_fingerprint() -> None:
    moved = rig()
    moved[3] = bone("Arm_L", "Spine", 1.4, x=0.25)
    assert structural_fingerprint(moved) == structural_fingerprint(rig())
    assert bind_pose_fingerprint(moved, IDENTITY) != bind_pose_fingerprint(rig(), IDENTITY)


def test_missing_bone_changes_the_structure() -> None:
    assert structural_fingerprint(rig()[:-1]) != structural_fingerprint(rig())


def test_reparented_bone_changes_the_structure_but_not_the_bind_pose() -> None:
    reparented = rig()
    reparented[2] = bone("Head", "Hips", 1.6)
    assert structural_fingerprint(reparented) != structural_fingerprint(rig())
    assert bind_pose_fingerprint(reparented, IDENTITY) == bind_pose_fingerprint(rig(), IDENTITY)


def test_non_deform_bones_are_ignored() -> None:
    with_controls = [
        *rig(),
        bone("IK_Hand_L", None, 1.4, deform=False, x=0.6),
        bone("Root_Control", None, 0.0, deform=False),
    ]
    assert both(with_controls) == both(rig())


def test_deform_parent_skips_helper_bones() -> None:
    bones = [
        bone("Hips", None, 1.0),
        bone("Spine_Helper", "Hips", 1.1, deform=False),
        bone("Spine", "Spine_Helper", 1.2),
        bone("Control", None, 0.0, deform=False),
        bone("Prop", "Control", 0.5),
    ]
    assert deform_parents(bones) == {"Hips": None, "Spine": "Hips", "Prop": None}
    direct = [bone("Hips", None, 1.0), bone("Spine", "Hips", 1.2), bone("Prop", None, 0.5)]
    assert both(bones) == both(direct)


def test_noise_below_the_quantum_is_absorbed_and_real_change_is_not() -> None:
    noisy = rig()
    noisy[1] = bone("Spine", "Hips", 1.2 + 2e-6)
    assert bind_pose_fingerprint(noisy, IDENTITY) == bind_pose_fingerprint(rig(), IDENTITY)
    shifted = rig()
    shifted[1] = bone("Spine", "Hips", 1.2 + 1e-3)
    assert bind_pose_fingerprint(shifted, IDENTITY) != bind_pose_fingerprint(rig(), IDENTITY)


def test_negative_zero_does_not_change_the_fingerprint() -> None:
    signed = rig()
    signed[0] = {**signed[0], "matrix_local": [[1.0, -0.0, 0, -0.0], [-0.0, 1.0, 0, 0],
                                                [0, 0, 1.0, 1.0], [0, 0, 0, 1.0]]}
    assert bind_pose_fingerprint(signed, IDENTITY) == bind_pose_fingerprint(rig(), IDENTITY)


def test_bind_pose_is_measured_in_world_space() -> None:
    """An armature object scaled by 0.01 over bones 100 times larger is the same skeleton."""
    scaled_world = [[0.01, 0, 0, 0], [0, 0.01, 0, 0], [0, 0, 0.01, 0], [0, 0, 0, 1.0]]
    big = [
        {**b, "matrix_local": [[v * 100 if column == 3 else v for column, v in enumerate(row)]
                               if index < 3 else row
                               for index, row in enumerate(b["matrix_local"])]}
        for b in rig()
    ]
    world_rest = fingerprint.world_rest_matrices(big, scaled_world)
    assert world_rest["Head"][2][3] == pytest.approx(1.6)
    moved_world = at(0.5, 0.0, 0.0)
    assert bind_pose_fingerprint(rig(), moved_world) != bind_pose_fingerprint(rig(), IDENTITY)
    assert structural_fingerprint(rig()) == structural_fingerprint(big)


def test_algorithm_version_is_part_of_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    before = both(rig())
    monkeypatch.setattr(fingerprint, "FINGERPRINT_VERSION", "v-next")
    after = both(rig())
    assert after[0] != before[0] and after[1] != before[1]


def turned(bones: list[dict], name: str, angle: float) -> list[dict]:
    """The bone turned about Y by `angle` radians, everything else as it was."""
    import math
    out = [dict(b) for b in bones]
    for b in out:
        if b["name"] == name:
            c, s = math.cos(angle), math.sin(angle)
            x, y, z = (b["matrix_local"][row][3] for row in range(3))
            b["matrix_local"] = [[c, 0, s, x], [0, 1.0, 0, y], [-s, 0, c, z], [0, 0, 0, 1.0]]
    return out


def test_bone_direction_counts_as_much_at_any_armature_scale() -> None:
    """At 0.01 the axes of v1's matrices were a hundredth long and a turn of 0.003
    radians fell inside one grid step; v2 makes them unit length first."""
    small = [[0.01, 0, 0, 0], [0, 0.01, 0, 0], [0, 0, 0.01, 0], [0, 0, 0, 1.0]]
    big = [{**b, "matrix_local": [[v * 100 if column == 3 else v for column, v in enumerate(row)]
                                  for row in b["matrix_local"]]} for b in rig()]
    assert bind_pose_fingerprint(big, small) == bind_pose_fingerprint(rig(), IDENTITY)
    assert bind_pose_fingerprint(turned(big, "Spine", 0.003), small) != \
        bind_pose_fingerprint(big, small)


def test_a_bind_pose_is_the_same_within_tolerance_and_not_beyond() -> None:
    target = deform_rest_matrices(rig(), IDENTITY)
    # Moved by less than a file round trip moves a rig, across a grid line.
    noisy = rig()
    noisy[1] = bone("Spine", "Hips", 1.20005 + 7e-6)
    plain = rig()
    plain[1] = bone("Spine", "Hips", 1.20005 - 1e-6)
    assert bind_pose_fingerprint(noisy, IDENTITY) != bind_pose_fingerprint(plain, IDENTITY)
    same, difference = same_bind_pose(deform_rest_matrices(noisy, IDENTITY),
                                      deform_rest_matrices(plain, IDENTITY))
    assert same and difference["position_error"] == pytest.approx(8e-6)
    # Another character on the same bone names, a bone rolled, a bone missing.
    other = rig()
    other[2] = bone("Head", "Spine", 1.65)
    assert same_bind_pose(deform_rest_matrices(other, IDENTITY), target)[0] is False
    assert same_bind_pose(deform_rest_matrices(turned(rig(), "Head", 0.01), IDENTITY),
                          target)[0] is False
    assert same_bind_pose(deform_rest_matrices(rig()[:4], IDENTITY), target) == (False, None)
    # The same rig with its armature's scale applied: axes a hundred times longer.
    small = [[0.01, 0, 0, 0], [0, 0.01, 0, 0], [0, 0, 0.01, 0], [0, 0, 0, 1.0]]
    big = [{**b, "matrix_local": [[v * 100 if column == 3 else v for column, v in enumerate(row)]
                                  for row in b["matrix_local"]]} for b in rig()]
    assert same_bind_pose(deform_rest_matrices(big, small), target)[0] is True


def test_parents_first_ordering() -> None:
    shuffled = [rig()[i] for i in (4, 2, 0, 3, 1)]
    assert [b["name"] for b in parents_first(shuffled)] == [
        "Hips", "Spine", "Arm_L", "Arm_R", "Head",
    ]


def test_profile_is_valid_and_complete() -> None:
    profile = build_skeleton_profile(
        "Armature", [*rig(), bone("IK", None, 0.0, deform=False)], IDENTITY,
        asset_id="asset-0123456789abcdef", unit_scale=1.0, source_file_sha256="0" * 64,
    )
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert [e.message for e in Draft202012Validator(schema).iter_errors(profile)] == []
    assert profile["profile_kind"] == "source"
    assert profile["fingerprint_version"] == fingerprint.FINGERPRINT_VERSION
    assert profile["coordinate_system"] == "blender_z_up_neg_y_forward"
    assert profile["pose_label"] is None
    assert [b["name"] for b in profile["bones"]][0] in ("Hips", "IK")
    assert len(profile["bones"]) == 6
    assert profile["provenance"]["deform_bone_count"] == 5
    assert profile["warnings"] == []


def test_profile_id_is_shared_by_identical_skeletons_only() -> None:
    def make(bones, asset):
        return build_skeleton_profile("Rig", bones, IDENTITY, asset_id=asset, unit_scale=1.0)

    first = make(rig(), "asset-aaaaaaaaaaaaaaaa")
    second = make(list(reversed(rig())), "asset-bbbbbbbbbbbbbbbb")
    assert first["skeleton_profile_id"] == second["skeleton_profile_id"]
    assert first["skeleton_profile_id"].startswith("skeleton-")
    moved = rig()
    moved[2] = bone("Head", "Spine", 1.7)
    assert make(moved, "asset-aaaaaaaaaaaaaaaa")["skeleton_profile_id"] != (
        first["skeleton_profile_id"]
    )


def test_armature_without_deform_bones_is_flagged() -> None:
    profile = build_skeleton_profile(
        "Rig", [bone("Control", None, 0.0, deform=False)], IDENTITY,
        asset_id=None, unit_scale=1.0,
    )
    assert profile["warnings"] == [
        "Armature has no deform bones; its fingerprints carry no information."
    ]


def report_with(bones: list[dict]) -> dict:
    return {
        "source": {"sha256": "0" * 64},
        "scene": {"scale_length": 1.0},
        "objects": [
            {"name": "Mesh", "type": "MESH", "matrix_world": IDENTITY},
            {"name": "Rig", "type": "ARMATURE", "matrix_world": IDENTITY,
             "armature": {"bone_count": len(bones), "bones": bones}},
        ],
    }


def test_profiles_are_built_from_an_inspection_report() -> None:
    profiles = profiles_from_report(report_with(rig()), "asset-0123456789abcdef")
    assert list(profiles) == ["Rig"]
    assert profiles["Rig"]["source_armature_name"] == "Rig"
    assert profiles["Rig"]["skeleton_fingerprint"] == structural_fingerprint(rig())


def test_old_reports_without_rest_matrices_are_refused() -> None:
    old = [{key: value for key, value in b.items() if key != "matrix_local"} for b in rig()]
    with pytest.raises(ValueError, match="inspect the asset again"):
        profiles_from_report(report_with(old), "asset-0123456789abcdef")


@pytest.mark.parametrize(
    ("status", "weights", "expected"),
    [
        ("skinned", "valid", "rigged"),
        ("skinned", "partial", "partial"),
        ("rigid_attached", "missing", "rigged"),
        ("unrigged", "missing", "unrigged"),
        ("invalid", "missing", "invalid"),
        ("unknown", None, "unknown"),
    ],
)
def test_part_rig_class(status: str, weights: str | None, expected: str) -> None:
    assert part_rig_class(status, weights) == expected


@pytest.mark.parametrize(
    ("classes", "expected"),
    [
        (["rigged", "rigged"], "rigged"),
        (["unrigged"], "unrigged"),
        (["rigged", "unrigged"], "partial"),
        (["rigged", "partial"], "partial"),
        (["rigged", "unrigged", "invalid"], "invalid"),
        (["rigged", "unknown"], "unknown"),
        (["invalid", "unknown"], "invalid"),
        ([], "unknown"),
    ],
)
def test_asset_rig_class(classes: list[str], expected: str) -> None:
    assert asset_rig_class(classes) == expected
