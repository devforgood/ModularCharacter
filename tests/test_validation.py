"""Verdicts on measurements of an assembled character."""
from __future__ import annotations

import copy

from modularcharacter.core.validation.assembly import CHECKS, evaluate_assembly

PRINTS = ("sha256:" + "a" * 64, "sha256:" + "b" * 64)


def mesh(name: str, **overrides) -> dict:
    return {"name": name, "vertex_count": 8, "polygon_count": 6, "bound_to_skeleton": True,
            "unweighted_vertex_count": 0, "max_weight_sum_error": 0.0, "boundary_edge_count": 0,
            "non_manifold_edge_count": 0, "materials": ["Skin"], **overrides}


def measured(**overrides) -> dict:
    base = {
        "armature_count": 1, "other_objects": [],
        "meshes": [mesh("part-a"), mesh("part-b")],
        "missing_images": [],
        "skeleton_fingerprint": PRINTS[0], "bind_pose_fingerprint": PRINTS[1],
        "pose": {"finite": True, "follow_error": {"part-a": 0.0, "part-b": 0.0},
                 "bones_tested": 3, "max_edge_stretch": 1.2, "worst_bone": "b1",
                 "worst_mesh": "part-a"},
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
    torn = judge(measured(pose={**pose, "max_edge_stretch": 9.0}))
    assert torn["results"]["pose_deformation"] == "needs_review"
    assert "Turning b1 by 30 degrees" in torn["findings"]["pose_deformation"][0]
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
