"""Verdicts on measurements of an assembled character."""
from __future__ import annotations

import copy

from modularcharacter.core.validation.assembly import (
    CHECKS,
    engine_notes,
    evaluate_assembly,
    evaluate_engine_import,
)

PRINTS = ("sha256:" + "a" * 64, "sha256:" + "b" * 64)


SOUND = {"torn": False, "largest_change": 0.01, "long_changes": 0, "far_changes": 0,
         "far_edges": 0, "far_fraction": 0.0}
TORN = {**SOUND, "torn": True, "largest_change": 0.14, "long_changes": 3}


def mesh(name: str, **overrides) -> dict:
    return {"name": name, "vertex_count": 8, "polygon_count": 6, "bound_to_skeleton": True,
            "unweighted_vertex_count": 0, "max_weight_sum_error": 0.0, "boundary_edge_count": 0,
            "non_manifold_edge_count": 0, "materials": ["Skin"], **overrides}


ONE_ROOT = {"bones": ["Hip", "Spine"], "root_bones": ["Hip"], "deform_root_bones": ["Hip"],
            "scale": [1, 1, 1], "scale_findings": []}


def measured(**overrides) -> dict:
    base = {
        "armature_count": 1, "other_objects": [],
        "meshes": [mesh("part-a"), mesh("part-b")],
        "missing_images": [], "skeleton": ONE_ROOT,
        "skeleton_fingerprint": PRINTS[0], "bind_pose_fingerprint": PRINTS[1],
        "pose": {"finite": True, "follow_error": {"part-a": 0.0, "part-b": 0.0},
                 "bones_tested": 3, "max_edge_stretch": 1.2, "worst_bone": "b1",
                 "worst_mesh": "part-a", "tears": SOUND, "torn_poses": []},
        "intersections": [{"a": "part-a", "b": "part-b", "face_pairs": 0}],
    }
    base.update(copy.deepcopy(overrides))
    return base


def judge(data: dict, **options) -> dict:
    return evaluate_assembly(data, expected_parts=["part-a", "part-b"],
                             target_fingerprints=PRINTS, **options)


def test_sound_assembly_passes_every_check() -> None:
    verdict = judge(measured())
    assert verdict["results"] == dict.fromkeys(CHECKS, "passed")
    assert verdict["findings"] == {} and verdict["overall"] == "passed"


def test_structure_failures() -> None:
    for data, text in [
        (measured(armature_count=2), "2 armatures"),
        (measured(meshes=[mesh("part-a")]), "missing ['part-b']"),
        (measured(meshes=[mesh("part-a"), mesh("part-b"), mesh("stray")]), "unexpected ['stray']"),
        (measured(other_objects=["Camera"]), "Unexpected objects: Camera."),
        (measured(bind_pose_fingerprint="sha256:" + "c" * 64), "bind pose fingerprint"),
        (measured(meshes=[mesh("part-a", bound_to_skeleton=False), mesh("part-b")]),
         "not deformed by the skeleton"),
        (measured(meshes=[mesh("part-a", polygon_count=0), mesh("part-b")]), "no polygons"),
    ]:
        verdict = judge(data)
        assert verdict["results"]["structure"] == "failed" and verdict["overall"] == "failed"
        assert text in " ".join(verdict["findings"]["structure"])
        assert verdict["results"]["pose_deformation"] == "not_run"


def test_weights() -> None:
    loose = judge(measured(meshes=[mesh("part-a", unweighted_vertex_count=3), mesh("part-b")]))
    assert loose["results"]["weight_integrity"] == "failed"
    off = judge(measured(meshes=[mesh("part-a", max_weight_sum_error=0.2), mesh("part-b")]))
    assert off["results"]["weight_integrity"] == "needs_review"
    assert off["overall"] == "needs_review"
    lenient = judge(measured(meshes=[mesh("part-a", max_weight_sum_error=0.2), mesh("part-b")]),
                    limits={"weight_sum_tolerance": 0.5})
    assert lenient["results"]["weight_integrity"] == "passed"


def on_each_other(a: float, b: float, face_pairs: int = 0) -> dict:
    return {"a": "part-a", "b": "part-b", "face_pairs": face_pairs, "same_surface": {
        "in_a": {"faces": 4, "area": 1.0, "area_share": a},
        "in_b": {"faces": 4, "area": 1.0, "area_share": b}, "tolerance": 0.0002}}


def test_the_same_surface_twice_is_named_and_needs_review() -> None:
    twice = judge(measured(intersections=[on_each_other(1.0, 0.99)]), intersection_baselines={})
    assert twice["results"]["intersections"] == "needs_review"      # though nothing crosses
    [said] = twice["findings"]["intersections"]
    assert "same surface twice: 100.0% and 99.0%" in said
    inside = judge(measured(intersections=[on_each_other(0.2, 0.97, face_pairs=9)]),
                   intersection_baselines={})
    crossing, said = inside["findings"]["intersections"]
    assert "9 face pairs" in crossing
    assert said.startswith("part-b is in part-a already: 97.0%")
    # Parts that touch in a few faces are no copy: recorded, and nothing said.
    touching = judge(measured(intersections=[on_each_other(0.1, 0.49)]),
                     intersection_baselines={})
    assert touching["results"]["intersections"] == "passed"


def test_an_asset_that_has_a_surface_twice_itself_is_as_it_was_given() -> None:
    base = {("part-a", "part-b"): {"pair": {"a": "part-a", "b": "part-b", "face_pairs": 0},
                                   "measured_on": "source"}}
    verdict = judge(measured(intersections=[on_each_other(1.0, 1.0)]),
                    intersection_baselines=base)
    assert verdict["results"]["intersections"] == "passed"


def test_engine_notes_on_roots_scale_and_names_that_become_one() -> None:
    skeleton = {"bones": ["rig:Hip", "Hip", "Spine", "spine", "Hand L", "Hand-L"],
                "root_bones": ["Hip", "Prop"], "deform_root_bones": ["Hip"],
                "scale": [1, 1, -1], "scale_findings": ["mirrored"]}
    body = mesh("part-a", materials=["Skin.001", "Skin_001", "Cloth"],
                morph_targets=["Wide", "wide"], scale_findings=["non_uniform"])
    notes = engine_notes([body, mesh("part-b")], skeleton)
    assert notes == [
        "The skeleton has 2 root bones (Hip, Prop), 1 of them with deform bones (Hip). "
        "Unreal Engine keeps only the first of those that are exported.",
        "The armature is mirrored (an odd number of its scale's axes is negative).",
        *(f"The bones {pair} would be one name in Unreal Engine, which drops what stands "
          "before a colon, replaces characters a name cannot hold and does not tell upper "
          "from lower case." for pair in ("Hand L and Hand-L", "Hip and rig:Hip",
                                         "Spine and spine")),
        "part-a has a different scale on each axis.",
        "part-a: the materials Skin.001 and Skin_001 would be one name in Unreal Engine, which "
        "drops what stands before a colon, replaces characters a name cannot hold and does "
        "not tell upper from lower case.",
        "part-a: the morph targets Wide and wide would be one name in Unreal Engine, which "
        "drops what stands before a colon, replaces characters a name cannot hold and does "
        "not tell upper from lower case.",
    ]
    sound = {"bones": ["Hip", "Spine"], "root_bones": ["Hip"], "deform_root_bones": ["Hip"],
             "scale": [0.01] * 3, "scale_findings": []}
    assert engine_notes([mesh("part-a"), mesh("part-b")], sound) == []


def test_an_export_with_several_roots_fails_whatever_hangs_on_them() -> None:
    two = {**ONE_ROOT, "root_bones": ["Hip", "Prop"], "deform_root_bones": ["Hip", "Prop"]}
    verdict = judge(measured(skeleton=two))
    assert verdict["results"]["engine_import"] == verdict["overall"] == "failed"
    [said] = verdict["findings"]["engine_import"]
    assert "2 root bones (Hip, Prop)" in said and "keeps the first one" in said
    # A root without deform bones is written only when the export writes every bone.
    helper = measured(skeleton={**two, "deform_root_bones": ["Hip"]})
    assert judge(helper)["results"]["engine_import"] == "passed"
    assert judge(helper, deform_bones_only=False)["results"]["engine_import"] == "failed"


def test_a_mesh_mirrored_in_the_scene_needs_review_and_its_own_scale_decides_nothing() -> None:
    def result(**mesh_values):
        return judge(measured(meshes=[mesh("part-a", **mesh_values), mesh("part-b")]))

    turned = result(mirrored_in_scene=True, scale_findings=[])   # by the armature above it
    assert turned["results"]["engine_import"] == turned["overall"] == "needs_review"
    assert turned["findings"]["engine_import"] == [
        "part-a is mirrored in the scene: Unreal Engine imports it with its faces inside out."]
    assert result(mirrored_in_scene=False,   # mirrored twice is a rotation
                  scale_findings=["mirrored"])["overall"] == "passed"
    assert result(mirrored_in_scene=False, scale_findings=["non_uniform"])["overall"] == "passed"
    # Measured before the place in the scene was: its scale is all there is.
    assert result(scale_findings=["mirrored"])["overall"] == "needs_review"


def test_a_skeleton_that_was_not_measured_has_not_passed() -> None:
    assert evaluate_engine_import([], None)[0] == "not_run"
    assert judge(measured(skeleton=None))["overall"] == "needs_review"


def test_engine_notes_say_what_an_engine_will_change_and_decide_nothing() -> None:
    """More bones for a vertex than Unreal keeps, and weights below one 8-bit step."""
    many = mesh("part-a", max_bone_influences=19, small_weight_count=0,
                bone_influence_counts={"2": 3, "8": 1, "9": 2, "19": 2})
    tiny = mesh("part-b", max_bone_influences=4, small_weight_count=7,
                bone_influence_counts={"4": 8})
    clean = mesh("part-c", max_bone_influences=8, small_weight_count=0,
                 bone_influence_counts={"8": 8})
    notes = engine_notes([many, tiny, clean])
    assert len(notes) == 2
    assert notes[0].startswith("part-a: 4 of 8 vertices are weighted to more than 8 bones "
                               "(up to 19).")
    assert notes[1].startswith("part-b: 7 weights are smaller than 1/255")
    assert engine_notes([mesh("measured-before")]) == []  # a record without the numbers
    verdict = judge(measured(meshes=[{**many, "name": "part-a"}, mesh("part-b")]))
    assert verdict["results"]["bone_influences"] == "needs_review"
    assert verdict["results"]["weight_integrity"] == "passed"
    assert verdict["overall"] == "needs_review"
    assert "4 of 8 vertices use more than 8 bone influences" in verdict["findings"]["bone_influences"][0]


def test_more_than_eight_influences_needs_review() -> None:
    many = mesh("part-a", max_bone_influences=9, bone_influence_counts={"8": 7, "9": 1})
    verdict = judge(measured(meshes=[many, mesh("part-b")]))
    assert verdict["results"]["bone_influences"] == "needs_review"
    assert verdict["results"]["weight_integrity"] == "passed"
    assert verdict["overall"] == "needs_review"
    assert many["bone_influence_counts"] == {"8": 7, "9": 1}


def test_small_weights_remain_notes_without_import_precision_profile() -> None:
    tiny = mesh("part-a", max_bone_influences=4, small_weight_count=7,
                bone_influence_counts={"4": 8})
    verdict = judge(measured(meshes=[tiny, mesh("part-b")]))
    assert verdict["results"]["weight_integrity"] == "passed"
    assert verdict["overall"] == "passed"
    assert any("smaller than 1/255" in note for note in engine_notes([tiny]))
    assert engine_notes([tiny], storage_measured=True) == []  # what they do was measured


def test_materials() -> None:
    bare = judge(measured(meshes=[mesh("part-a", materials=[None]), mesh("part-b")]))
    assert bare["results"]["materials"] == "needs_review"
    lost = judge(measured(missing_images=["skin.png"]))
    assert lost["results"]["materials"] == "failed"
    assert "skin.png" in lost["findings"]["materials"][0]


def test_pose_deformation() -> None:
    pose = measured()["pose"]
    lagging = judge(measured(pose={**pose, "follow_error": {"part-a": 0.3, "part-b": 0.0}}))
    assert lagging["results"]["pose_deformation"] == "failed"
    assert "part-a lags the skeleton" in lagging["findings"]["pose_deformation"][0]
    folded = judge(measured(pose={**pose, "max_edge_stretch": 900.0}))  # a very short edge
    assert folded["results"]["pose_deformation"] == "passed"
    torn = judge(measured(pose={**pose, "tears": TORN, "torn_poses": [
        {"bone": "b1", "mesh": "part-a", **TORN}, {"bone": "b2", "mesh": "part-a", **TORN}]}))
    assert torn["results"]["pose_deformation"] == "needs_review"
    assert "Turning b1 by 30 degrees" in torn["findings"]["pose_deformation"][0]
    assert "So do 1 other bones." in torn["findings"]["pose_deformation"][0]
    broken = judge(measured(pose={**pose, "finite": False}))
    assert broken["results"]["pose_deformation"] == "failed"
    skipped = judge(measured(pose=None))
    assert skipped["results"]["pose_deformation"] == "not_run"
    assert skipped["overall"] == "needs_review"  # a check that did not run is not a pass


def test_intersections_and_seams_ask_for_review() -> None:
    crossing = judge(measured(intersections=[{"a": "part-a", "b": "part-b", "face_pairs": 14}]))
    assert crossing["results"]["intersections"] == "needs_review"
    assert "14 face pairs" in crossing["findings"]["intersections"][0]
    open_edges = judge(measured(meshes=[mesh("part-a", boundary_edge_count=4), mesh("part-b")]))
    assert open_edges["results"]["seams"] == "needs_review"
    assert open_edges["overall"] == "needs_review"


def seams(count: int, known: dict | None) -> tuple[dict, str]:
    verdict = judge(measured(meshes=[mesh("part-a", boundary_edge_count=count), mesh("part-b")]),
                    part_geometry={"part-a": known} if known else None)
    return verdict["seam_origins"][0], " ".join(verdict["findings"].get("seams", []))


def test_open_edges_say_where_they_come_from() -> None:
    origin, text = seams(6, {"boundary_edge_count": 6, "cut_boundary_edge_count": 0})
    assert origin["origin"] == "source_mesh" and "6 already open in the source mesh" in text
    origin, text = seams(6, {"boundary_edge_count": 6, "cut_boundary_edge_count": 6})
    assert origin["origin"] == "material_split" and "6 opened by splitting" in text
    origin, text = seams(6, {"boundary_edge_count": 6, "cut_boundary_edge_count": 4})
    assert origin["origin"] == "source_mesh_and_material_split"
    assert "4 opened by splitting" in text and "2 already open" in text
    origin, text = seams(6, None)
    assert origin["origin"] == "unknown" and text == "part-a has 6 open boundary edges."


def test_edges_opened_after_extraction_are_called_out() -> None:
    origin, text = seams(8, {"boundary_edge_count": 6, "cut_boundary_edge_count": 0})
    assert origin["origin"] == "changed_after_extraction" and "its part had 6" in text
    # Closing up is a change too, even though no open edge is left to report.
    verdict = judge(measured(), part_geometry={
        "part-a": {"boundary_edge_count": 3, "cut_boundary_edge_count": 0}})
    assert verdict["results"]["seams"] == "needs_review"
    assert verdict["seam_origins"][0]["origin"] == "changed_after_extraction"


def test_open_edges_known_by_count_only_need_review_whatever_their_origin() -> None:
    for known in (None, {"boundary_edge_count": 6, "cut_boundary_edge_count": 0}):
        verdict = judge(measured(meshes=[mesh("part-a", boundary_edge_count=6), mesh("part-b")]),
                        part_geometry={"part-a": known} if known else None)
        assert verdict["results"]["seams"] == "needs_review"


def placed(count: int = 6, **figures) -> dict:
    return {"compared_with": "source", "count": count, "as_given": count,
            "opened_by_cut": 0, "not_in_part": 0, "missing": 0, **figures}


def by_place(found: dict, known: dict, count: int = 6) -> dict:
    return judge(measured(meshes=[mesh("part-a", boundary_edge_count=count, open_edges=found),
                                  mesh("part-b")]), part_geometry={"part-a": known})


def test_open_edges_where_the_asset_has_them_need_no_review() -> None:
    verdict = by_place(placed(), {"boundary_edge_count": 6, "cut_boundary_edge_count": 0})
    assert verdict["results"]["seams"] == "passed" and "seams" not in verdict["findings"]
    assert verdict["seam_origins"][0]["origin"] == "asset_as_given"
    assert verdict["seam_origins"][0]["open_edges"] == placed()


def test_open_edges_elsewhere_than_the_asset_has_them_are_reviewed() -> None:
    known = {"boundary_edge_count": 6, "cut_boundary_edge_count": 0}
    for found, said in (
        (placed(as_given=4, opened_by_cut=2), "2 where cutting the part opened one"),
        (placed(as_given=5, not_in_part=1, missing=1), "1 where the part had none"),
        (placed(missing=1), "1 of the part's are not in the assembly"),
    ):
        verdict = by_place(found, known)
        assert verdict["results"]["seams"] == "needs_review"
        assert verdict["seam_origins"][0]["origin"] == "source_mesh"
        assert said in verdict["findings"]["seams"][0]
    # The asset's own, but the free side of a face folded onto others.
    folded = by_place(placed(at_folds=1), known)
    assert folded["results"]["seams"] == "needs_review"
    assert "1 end where more than two faces meet" in folded["findings"]["seams"][0]
    # As many edges as the asset has, in the right places, but not as many as the part had.
    changed = by_place(placed(), {"boundary_edge_count": 8, "cut_boundary_edge_count": 0})
    assert changed["seam_origins"][0]["origin"] == "changed_after_extraction"
    assert changed["results"]["seams"] == "needs_review"


def test_a_torn_edge_needs_review_however_few_edges_it_is() -> None:
    pose = measured()["pose"]
    pose.update(max_edge_stretch=17.9, tears=TORN,
                torn_poses=[{"bone": "b1", "mesh": "part-a", **TORN}], edge_changes={
        "edge_count": 22604, "limit": 4.0, "max": 17.9, "over_limit_count": 3,
        "over_limit_fraction": 0.000133,
        "percentiles": {"p50": 1.0, "p90": 1.01, "p99": 1.2, "p999": 1.9},
        "over_limit_by_label": [{"label": "Shoulder", "count": 3}]})
    verdict = judge(measured(pose=pose))
    assert verdict["results"]["pose_deformation"] == "needs_review"
    [finding] = verdict["findings"]["pose_deformation"]
    assert "up to 14.0% of the skeleton's height" in finding and "3 of 22604 edges (0.01%)" in finding
    assert "Shoulder (3)" in finding


def test_a_crossing_is_described_by_where_it_is_and_how_far_it_reaches() -> None:
    from modularcharacter.core.validation.intersections import (
        describe_crossing,
        summarize_crossing,
    )
    found = summarize_crossing(
        [(0, 2), (0, 3), (1, 3), (4, 3)],
        areas=([1.0, 1.0, 2.0, 2.0, 2.0], [1.0, 1.0, 0.5, 0.5]),
        bones=(["Hips", "Hips", "Spine", None, "LeftUpLeg"], ["Hips", "Hips", "Skirt", "Skirt"]),
        distances=({0: 0.02, 1: 0.01, 4: 0.05}, {2: 0.03, 3: 0.04}),
        extent=2.0)
    assert found["face_pairs"] == 4 and found["extent"] == 2.0
    assert found["in_a"] == {
        "faces": 3, "area": 4.0, "area_share": 0.5, "max_distance": 0.05,
        "median_distance": 0.02, "max_distance_ratio": 0.025,
        "bones": [{"bone": "Hips", "faces": 2}, {"bone": "LeftUpLeg", "faces": 1}]}
    assert found["in_b"]["faces"] == 2 and found["in_b"]["area_share"] == 0.333333
    assert found["in_b"]["bones"] == [{"bone": "Skirt", "faces": 2}]
    text = describe_crossing({"a": "part-a", "b": "part-b", **found})
    assert text.startswith("part-a and part-b intersect in 4 face pairs: 3 faces of part-a, "
                           "50.0% of its area, most at Hips (2), LeftUpLeg (1), reaching at "
                           "most 0.05 from the other part (2.50% of their height); 2 faces")
    # Nothing crossing, and a count without the figures, read as before.
    assert summarize_crossing([], areas=([], []), bones=([], []), distances=({}, {}),
                              extent=None) == {"face_pairs": 0}
    assert describe_crossing({"a": "x", "b": "y", "face_pairs": 3}) == (
        "x and y intersect in 3 face pairs.")


def test_figures_on_a_crossing_do_not_change_the_verdict() -> None:
    small = {"a": "part-a", "b": "part-b", "face_pairs": 1,
             "in_a": {"faces": 1, "area": 1e-9, "area_share": 1e-9, "max_distance": 1e-9,
                      "median_distance": 1e-9, "max_distance_ratio": 1e-9, "bones": []},
             "in_b": {"faces": 1, "area": 1e-9, "area_share": 1e-9, "max_distance": 1e-9,
                      "median_distance": 1e-9, "max_distance_ratio": 1e-9, "bones": []}}
    assert judge(measured(intersections=[small]))["results"]["intersections"] == "needs_review"


def test_a_crossing_the_asset_had_before_assembly_needs_no_review() -> None:
    side = {"faces": 7, "area": 0.14, "max_distance": 0.2}
    crossing = {"a": "part-b", "b": "part-a", "face_pairs": 10, "in_a": side, "in_b": side}
    base = {"a": "part-a", "b": "part-b", "face_pairs": 11, "in_a": side, "in_b": side}

    def known(measured_on: str, pair: dict = base) -> dict:
        return {("part-a", "part-b"): {"a": "part-a", "b": "part-b",
                                       "measured_on": measured_on, "pair": pair}}

    same = judge(measured(intersections=[crossing]), intersection_baselines=known("source"))
    assert same["results"]["intersections"] == "passed" and "intersections" not in same["findings"]
    assert same["intersection_origins"] == [{
        "a": "part-a", "b": "part-b", "face_pairs": 10, "baseline_face_pairs": 11,
        "measured_on": "source", "growth": [], "added_by_conversion": None,
        "origin": "source_asset"}]
    assert same["limits"]["intersection_growth_tolerance"] == 0.01

    # The same figures from a copy the pipeline changed first: a person still looks.
    copy_ = judge(measured(intersections=[crossing]), intersection_baselines=known("derived_copy"))
    assert copy_["results"]["intersections"] == "needs_review"
    assert "not known" in copy_["findings"]["intersections"][0]
    # Measured before the conversion too, which added nothing: as the asset was given.
    before = {**base, "before_conversion": {"face_pairs": 14, "in_a": side, "in_b": side},
              "added_by_conversion": {"in_a": {"faces": 0, "area": 0.0},
                                      "in_b": {"faces": 0, "area": 0.0}}}
    kept = judge(measured(intersections=[crossing]),
                 intersection_baselines=known("derived_copy", before))
    assert kept["results"]["intersections"] == "passed" and "intersections" not in kept["findings"]
    assert kept["intersection_origins"][0]["origin"] == "before_conversion"
    # More than before, parts without a baseline, and a plan nobody looked for one in.
    deeper = {**crossing, "in_a": {**side, "max_distance": 0.5}}
    grown = judge(measured(intersections=[deeper]), intersection_baselines=known("source"))
    assert grown["results"]["intersections"] == "needs_review"
    assert grown["intersection_origins"][0]["origin"] == "increased"
    assert "max_distance of part-b 0.2 -> 0.5" in grown["findings"]["intersections"][0]
    apart = judge(measured(intersections=[crossing]), intersection_baselines={})
    assert apart["results"]["intersections"] == "needs_review"
    assert "no baseline" in apart["findings"]["intersections"][0]
    before = judge(measured(intersections=[crossing]))
    assert before["results"]["intersections"] == "needs_review"
    assert "10 face pairs" in before["findings"]["intersections"][0]
    assert "baseline" not in before["findings"]["intersections"][0]
    # A looser limit is a setting, and is recorded.
    loose = judge(measured(intersections=[deeper]), intersection_baselines=known("source"),
                  limits={"intersection_growth_tolerance": 2.0})
    assert loose["results"]["intersections"] == "passed"
    assert loose["limits"]["intersection_growth_tolerance"] == 2.0
