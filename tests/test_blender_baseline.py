"""The baseline `extract` records: where an asset's own parts cut into each other."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                     / "intersection-baseline.schema.json").read_text(encoding="utf-8"))
NAME = "intersection-baseline.json"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def extract(blender: str, source: Path, root: Path) -> Path:
    assert main(["extract", str(source), "--output-root", str(root), "--blender", blender]) == 0
    return max((path for path in root.iterdir() if (path / NAME).is_file()),
               key=lambda path: (path / NAME).stat().st_mtime)


def checked(workspace: Path) -> dict:
    record = read(workspace / NAME)
    assert [error.message for error in Draft202012Validator(SCHEMA).iter_errors(record)] == []
    manifest = read(workspace / "manifest.json")
    assert NAME in manifest["files"] and NAME in manifest["stages"]["extraction"]["files"]
    parts = [read(workspace / entry["record"])
             for entry in read(workspace / "character.json")["parts"]]
    assert record["parts"] == {part["part_id"]: part["file"]["sha256"] for part in parts}
    assert record["asset_id"] == manifest["asset_id"]
    return record


def test_parts_of_one_asset_that_cross_are_recorded_when_extracted(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # A band across the shoulder that cuts into the body, as the asset was made.
    workspace = extract(blender, assets / "humanoid_a_band.fbx", tmp_path)
    record = checked(workspace)
    assert record["measured_on"] == "source" and record["pair_count"] == 1
    [pair] = record["pairs"]
    assert [pair["a"], pair["b"]] == sorted(record["parts"]) and pair["face_pairs"] > 0
    assert pair["in_a"]["faces"] > 0 and pair["in_b"]["faces"] > 0
    # Extracting again measures again, and gives the same figures.
    measured_at = record["measured_at"]
    again = checked(extract(blender, assets / "humanoid_a_band.fbx", tmp_path))
    assert again["measured_at"] != measured_at and again["pairs"] == record["pairs"]


def test_parts_that_do_not_cross_have_a_baseline_without_pairs(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    record = checked(extract(blender, assets / "fixture.fbx", tmp_path))
    assert len(record["parts"]) == 3 and record["pair_count"] == 3 and record["pairs"] == []


def test_a_baseline_of_a_converted_copy_says_what_it_was_measured_on(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # The T-pose asset is converted first; its parts are cut from the copy.
    record = checked(extract(blender, assets / "humanoid_t_sleeve.fbx", tmp_path))
    assert record["measured_on"] == "derived_copy"
    # It was also measured as the asset was before the conversion.
    source = read(tmp_path / record["before_conversion"]["asset_id"] / "manifest.json")
    assert record["before_conversion"] == {
        "asset_id": source["asset_id"], "sha256": source["source"]["sha256"],
        "status": "measured", "reason": None}


RULES = ("extraction:\n  category_rules:\n"
         "    - {match: '*', category: body, applies_to: object}\n")
PLAN_SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                          / "assembly-plan.schema.json").read_text(encoding="utf-8"))


def validated(blender: str, root: Path, *sources: Path, spoil: bool = False) -> dict:
    """Extract, plan, assemble and validate; returns the plan."""
    config = root / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    common = ["--output-root", str(root), "--blender", blender, "--config", str(config)]
    workspaces = []
    for source in sources:
        assert main(["extract", str(source), *common]) == 0
        workspaces.append(max((path for path in root.iterdir() if (path / NAME).is_file()),
                              key=lambda path: (path / NAME).stat().st_mtime))
    if spoil:  # the baseline in the workspace describes other files than the parts there
        record = read(workspaces[0] / NAME)
        record["parts"] = {part: "0" * 64 for part in record["parts"]}
        (workspaces[0] / NAME).write_text(json.dumps(record), encoding="utf-8")
    main(["plan", *map(str, workspaces), "--target", str(workspaces[0]), "--output-root",
          str(root), "--config", str(config), "--allow-unknown-pose"])
    [plan] = (root / "assemblies").glob("*/assembly-plan.json")
    assert main(["assemble", str(plan), *common]) == 0
    main(["validate", str(plan), *common])
    found = read(plan)
    assert [error.message for error in Draft202012Validator(PLAN_SCHEMA).iter_errors(found)] == []
    return found


def test_a_crossing_the_asset_was_made_with_is_not_sent_to_review(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    plan = validated(blender, tmp_path, assets / "humanoid_a_band.fbx")
    [known] = plan["assembly"]["intersection_baselines"]
    assert known["measured_on"] == "source" and known["pair"]["face_pairs"] > 0
    [measured] = plan["validation"]["measurements"]["intersections"]
    assert measured["face_pairs"] > 0                  # it is measured as before
    [origin] = plan["validation"]["intersection_origins"]
    assert origin["origin"] == "source_asset" and origin["growth"] == []
    assert origin["baseline_face_pairs"] == known["pair"]["face_pairs"]
    assert plan["validation"]["intersections"] == "passed"
    assert "intersections" not in plan["validation"]["findings"]
    assert plan["validation"]["limits"]["intersection_growth_tolerance"] == 0.01


def test_parts_of_different_assets_that_cross_are_reviewed_as_before(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    plan = validated(blender, tmp_path, assets / "humanoid_a.fbx",
                     assets / "humanoid_a_shifted.fbx")
    assert plan["assembly"]["intersection_baselines"] == []
    assert plan["validation"]["intersections"] == "needs_review"
    [origin] = plan["validation"]["intersection_origins"]
    assert origin["origin"] == "no_baseline"
    assert "no baseline" in plan["validation"]["findings"]["intersections"][0]
    # The same box a little to the side is another surface.
    assert "same_surface" not in plan["validation"]["measurements"]["intersections"][0]


def test_the_same_mesh_from_two_files_is_named_as_such(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """The FBX and the GLB of one asset: other vertices and triangles, one surface."""
    plan = validated(blender, tmp_path, assets / "humanoid_a_band.fbx",
                     assets / "humanoid_a.glb")
    checks = plan["validation"]
    pairs = {(pair["a"], pair["b"]): pair for pair in checks["measurements"]["intersections"]}
    same = [pair for pair in pairs.values() if "same_surface" in pair]
    assert len(pairs) == 3 and len(same) == 1         # the two boxes, and not the band
    assert all(same[0]["same_surface"][side]["area_share"] == 1.0 for side in ("in_a", "in_b"))
    assert checks["intersections"] == "needs_review"
    said = [text for text in checks["findings"]["intersections"] if "same surface twice" in text]
    assert len(said) == 1 and same[0]["a"] in said[0] and same[0]["b"] in said[0]


def test_a_baseline_of_other_part_files_is_not_used(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    plan = validated(blender, tmp_path, assets / "humanoid_a_band.fbx", spoil=True)
    assert plan["assembly"]["intersection_baselines"] == []
    assert plan["validation"]["intersections"] == "needs_review"
    assert plan["validation"]["intersection_origins"][0]["origin"] == "no_baseline"


def test_a_crossing_a_pose_conversion_added_to_is_still_reviewed(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # The band asset in T-pose: its parts are cut from the A-pose copy, and half of
    # the band came down with the arm, into a face of the body it did not cross.
    plan = validated(blender, tmp_path, assets / "humanoid_t_band.fbx")
    [known] = plan["assembly"]["intersection_baselines"]
    assert known["measured_on"] == "derived_copy"
    added = known["pair"]["added_by_conversion"]
    assert added["in_a"]["faces"] + added["in_b"]["faces"] > 0
    [origin] = plan["validation"]["intersection_origins"]
    assert origin["origin"] == "derived_copy" and origin["growth"] == []
    assert [entry["figure"] for entry in origin["added_by_conversion"]] == ["area", "max_distance"]
    assert plan["validation"]["intersections"] == "needs_review"
    assert "the pose conversion before that added to it" in (
        plan["validation"]["findings"]["intersections"][0])


def test_a_crossing_the_asset_had_before_its_pose_was_converted_passes(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # A band at the hip, where lowering the arms changes neither it nor the body.
    plan = validated(blender, tmp_path, assets / "humanoid_t_hip_band.fbx")
    [known] = plan["assembly"]["intersection_baselines"]
    assert known["measured_on"] == "derived_copy" and known["pair"]["face_pairs"] > 0
    assert known["pair"]["before_conversion"]["face_pairs"] > 0
    assert known["pair"]["added_by_conversion"] == {
        "in_a": {"faces": 0, "area": 0.0}, "in_b": {"faces": 0, "area": 0.0}}
    [origin] = plan["validation"]["intersection_origins"]
    assert origin["origin"] == "before_conversion"
    assert origin["growth"] == [] and origin["added_by_conversion"] == []
    assert plan["validation"]["intersections"] == "passed"
    assert "intersections" not in plan["validation"]["findings"]


def seams_of(plan: dict) -> dict:
    return {entry["mesh"]: entry for entry in plan["validation"]["seam_origins"]}


def test_edges_the_asset_was_given_with_open_are_not_sent_to_review(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # A coat that is open in front and below, as its author made it.
    plan = validated(blender, tmp_path, assets / "humanoid_a_coat.fbx")
    record = read(tmp_path / plan["parts"][0]["source_asset_id"] / NAME)
    assert record["open_edges"]["compared_with"] == "source"
    opened = [entry for entry in seams_of(plan).values() if entry["boundary_edge_count"]]
    assert opened and plan["assembly"]["seam_baseline"]["parts"] == sorted(seams_of(plan))
    for entry in opened:
        count = entry["boundary_edge_count"]
        assert entry["origin"] == "asset_as_given"
        placed = entry["open_edges"]
        assert placed["max_offset"] <= placed.pop("tolerance") / 10 and placed.pop(
            "max_offset") >= 0          # the file formats move an edge by far less
        assert placed == {
            "compared_with": "source", "count": count, "as_given": count,
            "opened_by_cut": 0, "not_in_part": 0, "missing": 0, "at_folds": 0}
        assert record["open_edges"]["parts"][entry["mesh"]]["as_given"] == count
    assert plan["validation"]["seams"] == "passed"
    assert "seams" not in plan["validation"]["findings"]


def test_open_edges_are_reviewed_when_their_places_are_not_known(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # The baseline describes other files: the count still says "as when extracted".
    plan = validated(blender, tmp_path, assets / "humanoid_a_coat.fbx", spoil=True)
    assert plan["assembly"]["seam_baseline"] is None
    opened = [entry for entry in seams_of(plan).values() if entry["boundary_edge_count"]]
    assert opened and all(entry["origin"] == "source_mesh" and entry["open_edges"] is None
                          for entry in opened)
    assert plan["validation"]["seams"] == "needs_review"


def test_edges_open_before_a_pose_conversion_are_followed_back_to_the_asset(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    plan = validated(blender, tmp_path, assets / "humanoid_t_skirt.fbx")
    opened = [entry for entry in seams_of(plan).values() if entry["boundary_edge_count"]]
    assert opened
    for entry in opened:
        assert entry["open_edges"]["compared_with"] == "before_conversion"
        assert entry["origin"] == "asset_as_given"
    assert plan["validation"]["seams"] == "passed"
