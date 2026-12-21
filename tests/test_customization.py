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
