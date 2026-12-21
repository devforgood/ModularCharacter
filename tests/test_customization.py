"""The parameter catalog and the mapping of shape keys to it."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.core.customization.catalog import (
    DEFAULT_CATALOG,
    catalog_fingerprint,
    check_catalog,
    load_catalog,
)
from modularcharacter.core.customization.profile import build_deformation_profile

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
ASSET = "asset-" + "a" * 16
BODY, FACE = f"part-{'a' * 16}-00000001", f"part-{'a' * 16}-00000002"


def errors(schema_name: str, document: dict) -> list[str]:
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


def part(part_id: str, *keys: tuple, details: bool = True) -> dict:
    """A part record with shape keys given as (name, moved vertices[, value])."""
    attributes = {"shape_keys": ["Basis", *(key[0] for key in keys)] if keys else []}
    if details:
        attributes["shape_key_details"] = [
            {"name": key[0], "moved_vertices": key[1], "max_offset": 0.01 * key[1],
             "value": key[2] if len(key) > 2 else 0.0} for key in keys]
    return {"part_id": part_id, "file": {"sha256": "1" * 64}, "attributes": attributes}


def build(parts: list[dict], rules: list[dict]) -> dict:
    profile = build_deformation_profile(parts, load_catalog(), rules, asset_id=ASSET)
    stamped = {**profile, "created_at": "2026-01-01T00:00:00+00:00",
               "tool": {"name": "modularcharacter", "version": "0"}}
    assert errors("deformation-profile.schema.json", stamped) == []
    return profile


def parameter(profile: dict, name: str) -> dict:
    return next(entry for entry in profile["parameters"] if entry["parameter_id"] == name)


def test_built_in_catalog_is_valid_and_means_what_the_design_decided() -> None:
    catalog = load_catalog()
    assert errors("parameter-catalog.schema.json", catalog) == []
    assert check_catalog(catalog) == []
    assert catalog["body_structure"] == "humanoid"
    ids = [entry["id"] for entry in catalog["parameters"]]
    assert len(ids) == len(set(ids))
    assert {"face_width", "jaw_length", "nose_height", "eye_spacing", "height",
            "shoulder_width"} <= set(ids)
    assert all(entry["range"] == [-1.0, 1.0] and entry["default"] == 0.0
               for entry in catalog["parameters"])


def test_catalog_fingerprint_follows_meaning_not_wording() -> None:
    catalog = load_catalog()
    reworded = copy.deepcopy(catalog)
    reworded["parameters"][0]["label"] = "Something else"
    reworded["parameters"].reverse()
    assert catalog_fingerprint(reworded) == catalog_fingerprint(catalog)
    changed = copy.deepcopy(catalog)
    changed["parameters"][0]["range"] = [0.0, 1.0]
    assert catalog_fingerprint(changed) != catalog_fingerprint(catalog)
    assert catalog_fingerprint(catalog).startswith("sha256:")


@pytest.mark.parametrize("damage, problem", [
    (lambda c: c["parameters"].append(dict(c["parameters"][0])), "listed twice"),
    (lambda c: c["parameters"][0].update(id="Face Width"), "snake_case"),
    (lambda c: c["parameters"][0].update(group="tail"), "group must be"),
    (lambda c: c["parameters"][0].update(default=2.0), "default inside"),
    (lambda c: c.update(parameters=[]), "missing or empty"),
    (lambda c: c.update(schema_version="9.0"), "schema_version"),
])
def test_unusable_catalogs_are_refused(tmp_path: Path, damage, problem: str) -> None:
    catalog = json.loads(DEFAULT_CATALOG.read_text(encoding="utf-8"))
    damage(catalog)
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(ValueError, match=problem):
        load_catalog(path)
    with pytest.raises(ValueError, match="Cannot read"):
        load_catalog(tmp_path / "absent.json")


def test_rules_map_shape_keys_and_everything_else_is_unsupported() -> None:
    profile = build(
        [part(BODY, ("Shoulders_Wide", 40), ("shoulders_narrow", 38), ("Blink", 12))],
        [{"match": "shoulders_wide*", "parameter": "shoulder_width"},
         {"match": "SHOULDERS_NARROW", "parameter": "shoulder_width", "direction": "negative"}],
    )
    assert profile["status"] == "passed" and profile["warnings"] == []
    shoulders = parameter(profile, "shoulder_width")
    assert shoulders["status"] == "supported" and shoulders["range"] == [-1.0, 1.0]
    assert [(b["shape_key"], b["direction"], b["rule"]) for b in shoulders["bindings"]] == [
        ("Shoulders_Wide", "positive", "shoulders_wide*"),
        ("shoulders_narrow", "negative", "SHOULDERS_NARROW")]
    assert shoulders["bindings"][0]["moved_vertices"] == 40
    assert all(b["kind"] == "morph_target" and b["source"] == "source_shape_key"
               for b in shoulders["bindings"])
    others = [p for p in profile["parameters"] if p["parameter_id"] != "shoulder_width"]
    assert others and all(p["status"] == "unsupported" and p["bindings"] == []
                          and p["range"] == [0.0, 0.0] for p in others)
    # A key no rule matched is not forced into the catalog; it keeps its own name.
    assert [(p["name"], p["range"]) for p in profile["asset_parameters"]] == [
        ("Blink", [0.0, 1.0])]
    assert profile["summary"] == {"catalog_parameters": len(profile["parameters"]),
                                  "supported": 1, "unsupported": len(others),
                                  "asset_parameters": 1, "bindings": 3, "ignored": 0}


def test_one_direction_only_limits_the_range() -> None:
    profile = build([part(BODY, ("Tall", 8))], [{"match": "tall", "parameter": "height"}])
    assert parameter(profile, "height")["range"] == [0.0, 1.0]
    profile = build([part(BODY, ("Short", 8))],
                    [{"match": "short", "parameter": "height", "direction": "negative"}])
    assert parameter(profile, "height")["range"] == [-1.0, 0.0]


def test_a_parameter_may_span_parts_but_not_two_keys_on_one_part() -> None:
    rules = [{"match": "wide*", "parameter": "face_width"}]
    spanning = build([part(BODY, ("Wide", 4)), part(FACE, ("Wide", 9))], rules)
    assert spanning["status"] == "passed"
    assert [b["part_id"] for b in parameter(spanning, "face_width")["bindings"]] == [BODY, FACE]

    doubled = build([part(BODY, ("Wide", 4), ("Wider", 4))], rules)
    assert doubled["status"] == "needs_review"
    assert "has 2 positive shape keys" in doubled["warnings"][0]
    assert "Wide, Wider" in doubled["warnings"][0]
    assert len(parameter(doubled, "face_width")["bindings"]) == 2  # nothing is dropped


def test_keys_that_move_nothing_are_ignored_and_unknown_effect_is_kept() -> None:
    rules = [{"match": "wide", "parameter": "face_width"}]
    profile = build([part(BODY, ("Wide", 0)), part(FACE, ("Wide", 5))], rules)
    assert profile["ignored"] == [{"part_id": BODY, "shape_key": "Wide", "reason": "no_effect"}]
    assert [b["part_id"] for b in parameter(profile, "face_width")["bindings"]] == [FACE]

    old = build([part(BODY, ("Wide", 0), details=False)], rules)  # a 1.0 part record
    binding = parameter(old, "face_width")["bindings"][0]
    assert old["ignored"] == [] and binding["moved_vertices"] is None
    assert binding["authored_value"] is None


def test_warnings_for_unused_rules_and_keys_not_at_rest() -> None:
    profile = build([part(BODY, ("Tall", 8, 0.5))],
                    [{"match": "tall", "parameter": "height"},
                     {"match": "jaw*", "parameter": "jaw_length"}])
    assert profile["status"] == "passed"
    assert any("is at 0.5 in the source" in warning for warning in profile["warnings"])
    assert any("'jaw*' matched no shape key" in warning for warning in profile["warnings"])
    assert parameter(profile, "height")["bindings"][0]["authored_value"] == 0.5


def test_asset_without_shape_keys_is_not_applicable() -> None:
    profile = build([part(BODY), part(FACE)], [])
    assert profile["status"] == "not_applicable"
    assert profile["summary"]["supported"] == 0 and profile["asset_parameters"] == []
    assert [entry["shape_keys"] for entry in profile["parts"]] == [[], []]


def test_rules_naming_unknown_parameters_are_refused() -> None:
    with pytest.raises(ValueError, match="'tail_length', which is not in catalog"):
        build([part(BODY, ("Tall", 8))], [{"match": "tall", "parameter": "tail_length"}])


def test_profile_id_follows_the_inputs() -> None:
    rules = [{"match": "tall", "parameter": "height"}]
    parts = [part(BODY, ("Tall", 8)), part(FACE, ("Blink", 3))]
    first = build(parts, rules)
    assert build(list(reversed(parts)), rules) == first  # part order does not matter
    assert first["deformation_profile_id"].startswith("deform-")
    other_rules = build(parts, [{"match": "tall", "parameter": "height",
                                 "direction": "negative"}])
    other_parts = build([part(BODY, ("Tall", 9)), parts[1]], rules)
    assert len({first["deformation_profile_id"], other_rules["deformation_profile_id"],
                other_parts["deformation_profile_id"]}) == 3


# -- a character's parameters, combined for export -------------------------------

OTHER = "asset-" + "b" * 16
SHIRT = f"part-{'b' * 16}-00000003"


def exported(part_id: str, asset: str, mesh: str, sha: str = "1" * 64) -> dict:
    return {"part_id": part_id, "source_asset_id": asset, "file_sha256": sha,
            "mesh_name": mesh, "file": mesh + ".fbx"}


def profile_of(asset: str, parts: list[dict], rules: list[dict]) -> dict:
    return build_deformation_profile(parts, load_catalog(), rules, asset_id=asset)


def test_profiles_of_several_assets_combine_by_exported_mesh() -> None:
    from modularcharacter.core.customization.character import combine_profiles

    body = profile_of(ASSET, [part(BODY, ("Wide", 4), ("Blink", 2)), part(FACE, ("Wide", 3))],
                      [{"match": "wide", "parameter": "shoulder_width"}])
    shirt = profile_of(OTHER, [part(SHIRT, ("Narrow", 4), ("Blink", 1))],
                       [{"match": "narrow", "parameter": "shoulder_width",
                         "direction": "negative"}])
    parts = [exported(BODY, ASSET, "SK_Hero_Body01"),
             exported(SHIRT, OTHER, "SK_Hero_Clothing01"),
             exported("part-" + "c" * 16 + "-00000004", "asset-" + "c" * 16, "SK_Hero_Hair01")]
    combined = combine_profiles({ASSET: body, OTHER: shirt}, parts)
    assert combined["status"] == "passed"
    assert combined["catalog"] == body["catalog"]
    assert combined["assets_without_profile"] == ["asset-" + "c" * 16]
    assert [p["deformation_profile_id"] for p in combined["source_profiles"]] == [
        body["deformation_profile_id"], shirt["deformation_profile_id"]]
    shoulders = next(p for p in combined["parameters"]
                     if p["parameter_id"] == "shoulder_width")
    assert shoulders["status"] == "supported" and shoulders["range"] == [-1.0, 1.0]
    # The face part is not in this character, so its binding is left out.
    assert [(b["mesh_name"], b["file"], b["morph_target"], b["direction"])
            for b in shoulders["bindings"]] == [
        ("SK_Hero_Body01", "SK_Hero_Body01.fbx", "Wide", "positive"),
        ("SK_Hero_Clothing01", "SK_Hero_Clothing01.fbx", "Narrow", "negative")]
    assert len(combined["parameters"]) == len(body["parameters"])
    assert [(p["name"], [b["mesh_name"] for b in p["bindings"]])
            for p in combined["asset_parameters"]] == [
        ("Blink", ["SK_Hero_Body01", "SK_Hero_Clothing01"])]


def test_combining_refuses_what_it_cannot_describe() -> None:
    from modularcharacter.core.customization.character import combine_profiles

    body = profile_of(ASSET, [part(BODY, ("Wide", 4))], [])
    assert combine_profiles({}, [exported(BODY, ASSET, "SK_A")]) is None
    assert combine_profiles({OTHER: body}, [exported(BODY, ASSET, "SK_A")]) is None
    with pytest.raises(ValueError, match="does not describe part"):
        combine_profiles({ASSET: body}, [exported(BODY, ASSET, "SK_A", sha="2" * 64)])
    with pytest.raises(ValueError, match="does not describe part"):
        combine_profiles({ASSET: body}, [exported(FACE, ASSET, "SK_A")])
    shirt = copy.deepcopy(profile_of(OTHER, [part(SHIRT, ("Wide", 4))], []))
    shirt["catalog"]["fingerprint"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="different parameter catalogs"):
        combine_profiles({ASSET: body, OTHER: shirt},
                         [exported(BODY, ASSET, "SK_A"), exported(SHIRT, OTHER, "SK_B")])

    review = profile_of(ASSET, [part(BODY, ("Wide", 4), ("Wider", 4))],
                        [{"match": "wide*", "parameter": "face_width"}])
    plain = profile_of(OTHER, [part(SHIRT)], [])
    combined = combine_profiles({ASSET: review, OTHER: plain},
                                [exported(BODY, ASSET, "SK_A"), exported(SHIRT, OTHER, "SK_B")])
    assert combined["status"] == "needs_review"
    assert combine_profiles({OTHER: plain}, [exported(SHIRT, OTHER, "SK_B")])["status"] == \
        "not_applicable"


def test_missing_morph_targets_are_found_in_part_and_combined_files() -> None:
    from modularcharacter.core.customization.character import (
        combine_profiles,
        missing_morph_targets,
    )

    body = profile_of(ASSET, [part(BODY, ("Wide", 4), ("Blink", 2))],
                      [{"match": "wide", "parameter": "shoulder_width"}])
    combined = combine_profiles({ASSET: body}, [exported(BODY, ASSET, "SK_A")])
    whole = {"meshes": {"SK_A": {"shape_keys": ["Wide", "Blink"]}}}
    assert missing_morph_targets(combined, {"SK_A.fbx": whole, "SK.fbx": whole}, "SK.fbx") == []
    assert missing_morph_targets(None, {}, "SK.fbx") == []
    partial = {"meshes": {"SK_A": {"shape_keys": ["Blink"]}}}
    assert missing_morph_targets(combined, {"SK_A.fbx": whole, "SK.fbx": partial},
                                 "SK.fbx") == ["SK.fbx: SK_A has no morph target 'Wide'"]
    assert len(missing_morph_targets(combined, {}, "SK.fbx")) == 4


# -- bone-driven parameters ------------------------------------------------------

SKELETON = "skeleton-" + "d" * 16


def rest(x: float, y: float, z: float) -> list[list[float]]:
    return [[1.0, 0.0, 0.0, x], [0.0, 1.0, 0.0, y], [0.0, 0.0, 1.0, z], [0.0, 0.0, 0.0, 1.0]]


def skeleton() -> dict:
    heads = {"Root": (0, 0, 1.0), "ArmL": (0.2, 0, 1.4), "ArmR": (-0.2, 0, 1.4),
             "LegL": (0.1, 0, 1.0), "LegR": (-0.1, 0, 1.0), "CtrlL": (0.2, 0, 1.4)}
    return {"skeleton_profile_id": SKELETON, "bones": [
        {"name": name, "parent_name": None, "use_deform": name != "CtrlL",
         "rest_matrix": rest(*head)} for name, head in heads.items()]}


def landmarks(**moved) -> list[dict]:
    places = {"left_shoulder": [0.2, 0.0, 1.4], "right_shoulder": [-0.2, 0.0, 1.4],
              "left_hip": [0.1, 0.0, 1.0], "right_hip": [-0.1, 0.0, 1.0], **moved}
    return [{"name": name, "position": position} for name, position in places.items()]


def test_bone_bindings_move_mirrored_joints_apart() -> None:
    from modularcharacter.core.customization.bones import bone_bindings

    bindings, warnings = bone_bindings(landmarks(), skeleton(),
                                       {"shoulder_width": 0.15, "hip_width": 0.1})
    assert warnings == []
    assert [(b["bone"], b["joint"], b["offset"]) for b in bindings["shoulder_width"]] == [
        ("ArmL", "left_shoulder", [0.03, 0.0, 0.0]),   # the control bone there is not used
        ("ArmR", "right_shoulder", [-0.03, 0.0, 0.0])]
    assert [b["offset"][0] for b in bindings["hip_width"]] == [0.01, -0.01]
    assert all(b["kind"] == "bone_translation" and b["source"] == "generated_from_rig"
               and b["skeleton_profile_id"] == SKELETON and b["direction"] == "both"
               for found in bindings.values() for b in found)

    # An amount of 0 leaves a parameter out; a joint with no bone gives a warning.
    bindings, warnings = bone_bindings(landmarks(left_hip=[0.1, 0.0, 0.5]), skeleton(),
                                       {"shoulder_width": 0.0, "hip_width": 0.1})
    assert bindings == {} and "'hip_width' was not generated" in warnings[0]
    with pytest.raises(ValueError, match="No bone-driven parameter 'height'"):
        bone_bindings(landmarks(), skeleton(), {"height": 0.1})


def measured(**changes) -> dict:
    return {"joint_error": 0.0, "max_edge_stretch": 1.1, "max_displacement": 0.03,
            "finite": True, **changes}


def test_measurements_decide_which_generated_parameters_are_kept() -> None:
    from modularcharacter.core.customization.bones import bone_bindings, judge_measurements

    bindings, _warnings = bone_bindings(landmarks(), skeleton(),
                                        {"shoulder_width": 0.15, "hip_width": 0.1})
    checks, rejected = judge_measurements(bindings, {
        BODY: {"shoulder_width": measured(), "hip_width": measured(max_edge_stretch=2.5)},
        FACE: {"shoulder_width": measured(max_displacement=0.0)},
    }, 2.0)
    assert rejected[0]["parameter_id"] == "hip_width"
    assert "factor of 2.5" in rejected[0]["reason"] and rejected[0]["check"]["result"] == "failed"
    assert checks == {"shoulder_width": {
        "parts_measured": sorted([BODY, FACE]), "affected_parts": [BODY], "joint_error": 0.0,
        "max_edge_stretch": 1.1, "edge_stretch_limit": 2.0, "result": "passed"}}
    for bad, reason in ((measured(joint_error=0.01), "missed its place"),
                        (measured(finite=False), "non-finite")):
        _checks, rejected = judge_measurements(bindings, {BODY: {"shoulder_width": bad}}, 2.0)
        assert reason in next(r["reason"] for r in rejected
                              if r["parameter_id"] == "shoulder_width")
    checks, rejected = judge_measurements(bindings, {}, 2.0)
    assert checks == {} and all("no skinned part" in r["reason"] for r in rejected)


def generated(accepted: bool = False, keep: tuple = ("shoulder_width",)) -> dict:
    from modularcharacter.core.customization.bones import bone_bindings, judge_measurements

    bindings, warnings = bone_bindings(landmarks(), skeleton(),
                                       {"shoulder_width": 0.15, "hip_width": 0.1})
    checks, rejected = judge_measurements(bindings, {BODY: {
        name: measured(max_edge_stretch=1.1 if name in keep else 9.0) for name in bindings}}, 2.0)
    return {"settings": {"shoulder_width": 0.15, "hip_width": 0.1, "max_edge_stretch": 2.0},
            "accepted": accepted, "bindings": bindings, "checks": checks,
            "rejected": rejected, "warnings": warnings}


def build_generated(parts: list[dict], rules: list[dict], made: dict | None) -> dict:
    profile = build_deformation_profile(parts, load_catalog(), rules, asset_id=ASSET,
                                        generated=made)
    stamped = {**profile, "created_at": "2026-01-01T00:00:00+00:00",
               "tool": {"name": "modularcharacter", "version": "0"}}
    assert errors("deformation-profile.schema.json", stamped) == []
    return profile


def test_generated_parameters_need_review_until_accepted() -> None:
    profile = build_generated([part(BODY)], [], generated())
    assert profile["status"] == "needs_review"
    assert "have not been reviewed" in profile["warnings"][-1]
    shoulders = parameter(profile, "shoulder_width")
    assert shoulders["status"] == "supported" and shoulders["range"] == [-1.0, 1.0]
    assert [b["bone"] for b in shoulders["bindings"]] == ["ArmL", "ArmR"]
    assert shoulders["generated_check"]["result"] == "passed"
    # The rejected parameter is not bound, and says why.
    assert parameter(profile, "hip_width")["status"] == "unsupported"
    assert [r["parameter_id"] for r in profile["rejected"]] == ["hip_width"]
    assert profile["generated"] == {"settings": generated()["settings"], "accepted": False,
                                    "parameters": ["shoulder_width"]}

    accepted = build_generated([part(BODY)], [], generated(accepted=True))
    assert accepted["status"] == "passed" and accepted["generated"]["accepted"] is True
    assert accepted["deformation_profile_id"] != profile["deformation_profile_id"]

    # Generation switched off, or nothing kept, leaves the profile as before.
    assert build_generated([part(BODY)], [], None)["generated"] is None
    nothing = build_generated([part(BODY)], [], generated(keep=()))
    assert nothing["status"] == "not_applicable" and len(nothing["rejected"]) == 2


def test_a_parameter_can_have_a_shape_key_and_bones() -> None:
    profile = build_generated(
        [part(BODY, ("Broad", 6))], [{"match": "broad", "parameter": "shoulder_width"}],
        generated(accepted=True))
    kinds = [b["kind"] for b in parameter(profile, "shoulder_width")["bindings"]]
    assert kinds == ["morph_target", "bone_translation", "bone_translation"]
    assert profile["status"] == "passed"


def test_export_keeps_bone_bindings_only_for_the_assembled_skeleton() -> None:
    from modularcharacter.core.customization.character import (
        combine_profiles,
        missing_morph_targets,
    )

    body = build_generated([part(BODY)], [], generated(accepted=True))
    parts = [exported(BODY, ASSET, "SK_A")]
    combined = combine_profiles({ASSET: body}, parts, SKELETON)
    shoulders = next(p for p in combined["parameters"] if p["parameter_id"] == "shoulder_width")
    assert [(b["kind"], b["bone"], b["offset"]) for b in shoulders["bindings"]] == [
        ("bone_translation", "ArmL", [0.03, 0.0, 0.0]),
        ("bone_translation", "ArmR", [-0.03, 0.0, 0.0])]
    assert missing_morph_targets(combined, {}, "SK.fbx") == []  # bones are not morph targets
    other = combine_profiles({ASSET: body}, parts, "skeleton-" + "e" * 16)
    assert all(p["status"] == "unsupported" for p in other["parameters"])

    # Two assets on the same skeleton give the same bones once, unless they disagree.
    twin = copy.deepcopy(build_deformation_profile(
        [part(SHIRT)], load_catalog(), [], asset_id=OTHER, generated=generated(accepted=True)))
    both = [*parts, exported(SHIRT, OTHER, "SK_B")]
    merged = combine_profiles({ASSET: body, OTHER: twin}, both, SKELETON)
    assert len(next(p for p in merged["parameters"]
                    if p["parameter_id"] == "shoulder_width")["bindings"]) == 2
    next(p for p in twin["parameters"]
         if p["parameter_id"] == "shoulder_width")["bindings"][0]["offset"] = [0.5, 0.0, 0.0]
    with pytest.raises(ValueError, match="move bone ArmL differently"):
        combine_profiles({ASSET: body, OTHER: twin}, both, SKELETON)


# -- presets ---------------------------------------------------------------------

def character() -> dict:
    """An exported character: a body with wide/narrow keys and a blink, and bones."""
    from modularcharacter.core.customization.character import combine_profiles

    body = build_generated(
        [part(BODY, ("Broad", 6), ("Slim", 6), ("Tall", 4), ("Blink", 2))],
        [{"match": "broad", "parameter": "shoulder_width"},
         {"match": "slim", "parameter": "shoulder_width", "direction": "negative"},
         {"match": "tall", "parameter": "height"}],
        generated(accepted=True))
    return combine_profiles({ASSET: body}, [exported(BODY, ASSET, "SK_A")], SKELETON)


def test_values_are_resolved_without_forcing_anything() -> None:
    from modularcharacter.core.customization.preset import preset_id, resolve_values

    custom = character()
    resolved = resolve_values(custom, {"shoulder_width": -0.5, "height": -0.4, "Blink": 3,
                                       "jaw_length": 0.2, "tail_length": 1})
    assert resolved["values"] == {"shoulder_width": -0.5, "height": 0.0}
    assert resolved["asset_values"] == {"Blink": 1.0}
    assert resolved["ignored"] == [{"name": "jaw_length", "reason": "unsupported"},
                                   {"name": "tail_length", "reason": "unknown"}]
    assert resolved["clamped"] == [{"name": "Blink", "requested": 3.0, "applied": 1.0},
                                   {"name": "height", "requested": -0.4, "applied": 0.0}]
    with pytest.raises(ValueError, match="'height' is not a number"):
        resolve_values(custom, {"height": "tall"})
    with pytest.raises(ValueError, match="not a number"):
        resolve_values(custom, {"height": True})

    fingerprint = custom["catalog"]["fingerprint"]
    first = preset_id("assembly-1", fingerprint, resolved)
    assert first.startswith("preset-") and len(first) == len("preset-") + 16
    assert preset_id("assembly-1", fingerprint, resolve_values(
        custom, {"Blink": 1, "shoulder_width": -0.5})) == first  # same applied values
    assert preset_id("assembly-2", fingerprint, resolved) != first
    assert preset_id("assembly-1", fingerprint,
                     resolve_values(custom, {"shoulder_width": 0.5})) != first


def test_operations_set_every_driven_morph_target_and_move_bones() -> None:
    from modularcharacter.core.customization.preset import operations, resolve_values

    custom = character()
    wide = operations(custom, resolve_values(custom, {"shoulder_width": 0.5}))
    assert wide["morph_targets"] == [
        {"mesh_name": "SK_A", "morph_target": "Blink", "weight": 0.0},
        {"mesh_name": "SK_A", "morph_target": "Broad", "weight": 0.5},
        {"mesh_name": "SK_A", "morph_target": "Slim", "weight": 0.0},
        {"mesh_name": "SK_A", "morph_target": "Tall", "weight": 0.0}]
    assert wide["bones"] == [{"bone": "ArmL", "offset": [0.015, 0.0, 0.0]},
                             {"bone": "ArmR", "offset": [-0.015, 0.0, 0.0]}]
    narrow = operations(custom, resolve_values(custom, {"shoulder_width": -1, "Blink": 0.25}))
    weights = {m["morph_target"]: m["weight"] for m in narrow["morph_targets"]}
    assert weights == {"Blink": 0.25, "Broad": 0.0, "Slim": 1.0, "Tall": 0.0}
    assert narrow["bones"][0] == {"bone": "ArmL", "offset": [-0.03, 0.0, 0.0]}
    rest = operations(custom, resolve_values(custom, {}))
    assert rest["bones"] == [] and all(m["weight"] == 0.0 for m in rest["morph_targets"])


def test_preview_verdicts() -> None:
    from modularcharacter.core.customization.preset import judge_preview

    def measured(**changes) -> dict:
        return {"finite": True,
                "meshes": [{"name": "SK_A", "max_displacement": 0.1, "max_edge_stretch": 1.2}],
                "intersections": [{"a": "SK_A", "b": "SK_B", "face_pairs": 3,
                                   "baseline_face_pairs": 3}], **changes}

    settled = {"max_edge_stretch": 2.0, "source_status": "passed", "validated": True}
    assert judge_preview(measured(), **settled) == ("passed", {
        "finite": "passed", "edge_stretch": "passed", "intersections": "passed",
        "source": "passed"}, [])
    verdict, checks, findings = judge_preview(measured(), **{**settled, "max_edge_stretch": 1.1})
    assert verdict == "needs_review" and checks["edge_stretch"] == "needs_review"
    assert "factor of 1.2" in findings[0]
    worse = measured(intersections=[{"a": "SK_A", "b": "SK_B", "face_pairs": 9,
                                     "baseline_face_pairs": 3}])
    verdict, checks, findings = judge_preview(worse, **settled)
    assert verdict == "needs_review" and "9 face pairs, 3 before" in findings[0]
    assert judge_preview(measured(), **{**settled, "validated": False})[0] == "needs_review"
    assert judge_preview(measured(), **{**settled, "source_status": "needs_review"})[1][
        "source"] == "needs_review"
    verdict, checks, _findings = judge_preview(measured(finite=False), **settled)
    assert verdict == "failed" and checks["finite"] == "failed"
