"""Turn measurements of an assembled character into check results.

`scripts/blender_validate.py` opens the assembled file and measures; the
functions here decide what the numbers mean (docs/VALIDATION.md). Results use
the shared vocabulary: passed, needs_review, failed, not_run.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.rigging.fingerprint import skeleton_problems

DEFAULT_LIMITS = {
    "weight_sum_tolerance": 1e-3,    # a vertex's weights may miss 1 by this much
    "follow_tolerance": 1e-4,        # scene units a vertex may lag the skeleton by
    "bend_degrees": 30.0,            # how far each bone is turned in the bend test
    "max_pose_edge_stretch": 4.0,    # factor an edge may change length by when bent
}
CHECKS = ("structure", "weight_integrity", "materials", "pose_deformation",
          "intersections", "seams")
_ORDER = {"passed": 0, "not_run": 1, "needs_review": 2, "failed": 3}


def _worst(results: Sequence[str]) -> str:
    return max(results, key=_ORDER.__getitem__, default="passed")


def evaluate_assembly(
    measured: Mapping[str, Any],
    *,
    expected_parts: Sequence[str],
    target_fingerprints: tuple[str | None, str | None],
    target_rest_matrices: Mapping[str, Any] | None = None,
    limits: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Return {check: result}, the findings behind them, and an overall result.

    A check fails when the file is not what the plan says or would not deform
    as a character at all. It needs review when the file is sound but a person
    should look: parts cutting into each other, open edges, loose weights.
    """
    settings = {**DEFAULT_LIMITS, **(limits or {})}
    findings: dict[str, list[str]] = {check: [] for check in CHECKS}
    results: dict[str, str] = {}
    meshes = measured["meshes"]
    names = sorted(mesh["name"] for mesh in meshes)

    # -- structure: the file holds the planned parts on the target skeleton
    structure = findings["structure"]
    if measured["armature_count"] != 1:
        structure.append(f"File has {measured['armature_count']} armatures, expected one.")
    if names != sorted(expected_parts):
        missing = sorted(set(expected_parts) - set(names))
        extra = sorted(set(names) - set(expected_parts))
        structure.append(f"Meshes do not match the plan: missing {missing}, unexpected {extra}.")
    if measured.get("other_objects"):
        structure.append("Unexpected objects: " + ", ".join(measured["other_objects"]) + ".")
    structure += [
        "The skeleton is not the target skeleton: " + problem + "."
        for problem in skeleton_problems(
            measured, target_structural=target_fingerprints[0],
            target_bind_pose=target_fingerprints[1], target_rest_matrices=target_rest_matrices)
    ]
    for mesh in meshes:
        if not mesh["bound_to_skeleton"]:
            structure.append(f"{mesh['name']} is not deformed by the skeleton.")
        if mesh["polygon_count"] == 0:
            structure.append(f"{mesh['name']} has no polygons.")
    results["structure"] = "failed" if structure else "passed"

    # -- weights: every vertex bound, and bound with weights that add up
    weights = []
    for mesh in meshes:
        if mesh["unweighted_vertex_count"]:
            findings["weight_integrity"].append(
                f"{mesh['name']}: {mesh['unweighted_vertex_count']} vertices have no weight."
            )
            weights.append("failed")
        elif mesh["max_weight_sum_error"] > settings["weight_sum_tolerance"]:
            findings["weight_integrity"].append(
                f"{mesh['name']}: vertex weights miss a sum of 1 by up to "
                f"{mesh['max_weight_sum_error']:.4f}."
            )
            weights.append("needs_review")
    results["weight_integrity"] = _worst(weights)

    # -- materials
    materials = []
    for mesh in meshes:
        if not mesh["materials"] or None in mesh["materials"]:
            findings["materials"].append(f"{mesh['name']} has a face without a material.")
            materials.append("needs_review")
    for image in measured.get("missing_images", []):
        findings["materials"].append(f"Texture {image} is not in the file and not on disk.")
        materials.append("failed")
    results["materials"] = _worst(materials)

    # -- pose deformation: the meshes follow the skeleton and survive bending
    pose = measured.get("pose")
    if pose is None or results["structure"] == "failed":
        results["pose_deformation"] = "not_run"
        if results["structure"] == "failed":
            findings["pose_deformation"].append("Not run: the structure check failed.")
    else:
        verdicts = []
        if not pose["finite"]:
            findings["pose_deformation"].append("Posing produced non-finite vertex positions.")
            verdicts.append("failed")
        for name, error in sorted(pose["follow_error"].items()):
            if error > settings["follow_tolerance"]:
                findings["pose_deformation"].append(
                    f"{name} lags the skeleton by up to {error:.5f} units when it is moved."
                )
                verdicts.append("failed")
        if pose["max_edge_stretch"] > settings["max_pose_edge_stretch"]:
            findings["pose_deformation"].append(
                f"Turning {pose['worst_bone']} by {settings['bend_degrees']:g} degrees changes "
                f"an edge of {pose['worst_mesh']} by a factor of {pose['max_edge_stretch']:.2f}."
            )
            verdicts.append("needs_review")
        results["pose_deformation"] = _worst(verdicts)

    # -- parts cutting into each other
    overlaps = [pair for pair in measured.get("intersections", []) if pair["face_pairs"]]
    for pair in overlaps:
        findings["intersections"].append(
            f"{pair['a']} and {pair['b']} intersect in {pair['face_pairs']} face pairs."
        )
    results["intersections"] = "needs_review" if overlaps else "passed"

    # -- open edges, where a part was cut from its neighbour
    for mesh in meshes:
        if mesh["boundary_edge_count"]:
            findings["seams"].append(
                f"{mesh['name']} has {mesh['boundary_edge_count']} open boundary edges."
            )
    results["seams"] = "needs_review" if findings["seams"] else "passed"

    overall = _worst(list(results.values()))
    return {
        "results": results,
        "findings": {check: found for check, found in findings.items() if found},
        "overall": "needs_review" if overall == "not_run" else overall,
        "limits": settings,
    }
