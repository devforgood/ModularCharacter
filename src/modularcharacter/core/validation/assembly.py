"""Turn measurements of an assembled character into check results.

`scripts/blender_validate.py` opens the assembled file and measures; the
functions here decide what the numbers mean (docs/VALIDATION.md). Results use
the shared vocabulary: passed, needs_review, failed, not_run.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from modularcharacter.core.export.naming import same_unreal_names
from modularcharacter.core.rigging.fingerprint import skeleton_problems
from modularcharacter.core.validation.deformation import (
    DEFAULT_TEAR_LIMITS,
    describe_summary,
    describe_tears,
)
from modularcharacter.core.validation.baseline import (
    MEASURED_BY_APPROVAL,
    AS_GIVEN,
    compare_crossing,
    describe_origin,
)
from modularcharacter.core.validation.intersections import describe_copy, describe_crossing

DEFAULT_LIMITS = {
    "weight_sum_tolerance": 1e-3,    # a vertex's weights may miss 1 by this much
    "follow_tolerance": 1e-4,        # scene units a vertex may lag the skeleton by
    "bend_degrees": 30.0,            # how far each bone is turned in the bend test
    "max_pose_edge_stretch": 1.5,    # edges that change by a larger factor are judged
    # A crossing's area or reach may exceed the asset's baseline by this share and still
    # count as the same crossing. Not calibrated: file formats were seen to change neither.
    "intersection_growth_tolerance": 0.01,
    **DEFAULT_TEAR_LIMITS,
}
CHECKS = ("structure", "weight_integrity", "bone_influences", "engine_import", "materials",
          "pose_deformation", "intersections", "seams")
ATTACHMENTS = "attachments"  # judged besides these when a part is attached by an anchor
_ORDER = {"passed": 0, "not_run": 1, "needs_review": 2, "failed": 3}


ENGINE_BONE_INFLUENCES = 8  # bones Unreal Engine keeps for a vertex by default (KI-21)


_SCALE = {"mirrored": "is mirrored (an odd number of its scale's axes is negative)",
          "non_uniform": "has a different scale on each axis"}


def _same_names(what: str, names: Sequence[str], *, bone: bool = False) -> list[str]:
    return [f"{what} {' and '.join(group)} would be one name in Unreal Engine, which drops "
            "what stands before a colon, replaces characters a name cannot hold and does "
            "not tell upper from lower case."
            for group in same_unreal_names(names, bone=bone)]


def evaluate_engine_import(meshes: Sequence[Mapping[str, Any]],
                           skeleton: Mapping[str, Any] | None, *,
                           deform_bones_only: bool = True) -> tuple[str, list[str]]:
    """What importing these meshes into Unreal Engine 5.9 is known to break, and the result.

    Both were seen there (docs/UNREAL_VERIFICATION.md) and neither with a warning. Of
    several roots it keeps the first in the file; the other bones are gone and their
    vertices hang on that root: the file cannot be used, so the check fails. A mesh that
    is mirrored in the scene comes out with its faces inside out; that shows or not by
    its material, so a person decides. `deform_bones_only` is the export's setting: with
    it a root that has no deform bone under it is not written. A skeleton that was not
    measured is not passed.
    """
    if skeleton is None:
        return "not_run", ["Not run: the skeleton was not measured."]
    findings, results = [], []
    roots = skeleton["deform_root_bones" if deform_bones_only else "root_bones"]
    if len(roots) > 1:
        findings.append(
            f"The export has {len(roots)} root bones ({', '.join(roots)}). Unreal Engine "
            "keeps the first one in the file, drops the others with every bone below them, "
            "and binds their vertices to the one it kept. Put them under one root in the "
            "source.")
        results.append("failed")
    for mesh in meshes:
        # A plan validated before the place in the scene was measured has the scale only.
        if mesh.get("mirrored_in_scene", "mirrored" in mesh.get("scale_findings", [])):
            findings.append(f"{mesh['name']} is mirrored in the scene: Unreal Engine imports "
                            "it with its faces inside out.")
            results.append("needs_review")
    return _worst(results), findings


def engine_notes(meshes: Sequence[Mapping[str, Any]],
                 skeleton: Mapping[str, Any] | None = None, *,
                 storage_measured: bool = False) -> list[str]:
    """What a game engine will change in these meshes and this skeleton, or may trip over.

    No check result depends on a note: the meshes are as their sources were. It is what
    a person importing them has to know before the character comes out differently in the
    engine, and the checks `bone_influences` and `engine_import` judge some of it. A mesh
    or skeleton measured before a number was taken says nothing about it. Small weights are
    a hint that 8 bits may not do; where that itself was measured (`storage_measured`,
    weight_storage.py) the hint is left out.
    """
    notes = []
    if skeleton is not None:
        roots, deform = skeleton["root_bones"], skeleton["deform_root_bones"]
        if len(roots) > 1:
            notes.append(
                f"The skeleton has {len(roots)} root bones ({', '.join(roots)})"
                + (f", {len(deform)} of them with deform bones ({', '.join(deform)})"
                   if deform != roots else "")
                + ". Unreal Engine keeps only the first of those that are exported.")
        notes += [f"The armature {_SCALE[finding]}." for finding in skeleton["scale_findings"]]
        notes += _same_names("The bones", skeleton["bones"], bone=True)
    for mesh in meshes:
        notes += [f"{mesh['name']} {_SCALE[finding]}."
                  for finding in mesh.get("scale_findings", [])]
        if mesh.get("mirrored_in_scene"):
            notes.append(f"{mesh['name']} is mirrored in the scene: Unreal Engine imports it "
                         "with its faces inside out.")
        notes += _same_names(f"{mesh['name']}: the materials",
                             [name for name in mesh["materials"] if name])
        notes += _same_names(f"{mesh['name']}: the morph targets", mesh.get("morph_targets", []))
        counts = mesh.get("bone_influence_counts")
        if counts is None:
            continue
        over = sum(vertices for count, vertices in counts.items()
                   if int(count) > ENGINE_BONE_INFLUENCES)
        if over:
            notes.append(
                f"{mesh['name']}: {over} of {mesh['vertex_count']} vertices are weighted to "
                f"more than {ENGINE_BONE_INFLUENCES} bones (up to "
                f"{mesh['max_bone_influences']}). Unreal Engine keeps "
                f"{ENGINE_BONE_INFLUENCES} for a vertex by default, so these vertices will "
                "deform differently there.")
        if mesh.get("small_weight_count") and not storage_measured:
            notes.append(
                f"{mesh['name']}: {mesh['small_weight_count']} weights are smaller than 1/255, "
                "one step of an 8-bit weight. Unreal Engine stores weights in 8 bits by "
                "default; they are kept as they are with high precision skin weights.")
    return notes


def _worst(results: Sequence[str]) -> str:
    return max(results, key=_ORDER.__getitem__, default="passed")


def attachment_findings(planned: Mapping[str, Mapping[str, Any]],
                        measured: Mapping[str, Mapping[str, Any]], tolerance: float) -> list[str]:
    """What is wrong with the parts anchors placed; empty when nothing is."""
    found = []
    for name, wanted in sorted(planned.items()):
        part = measured.get(name)
        if part is None:
            found.append(f"{name} was not measured on its bone {wanted['bone']}.")
            continue
        if part["bone"] != wanted["bone"]:
            found.append(f"{name} is not wholly bound to its bone {wanted['bone']} ("
                         + (f"it is to {part['bone']}" if part["bone"] else
                            "its vertices follow several bones, or one in part") + ").")
        off = max(abs(a - b) for side in ("min", "max")
                  for a, b in zip(part["bounds_world"][side], wanted["bounds_world"][side],
                                  strict=True))
        if not off <= tolerance:
            found.append(f"{name} is not where its anchor puts it: its bounds are {off:.5f} "
                         "units off.")
        if not part["rigid_error"] <= tolerance:
            found.append(f"{name} does not follow {wanted['bone']} rigidly: a vertex is "
                         f"{part['rigid_error']:.5f} units off when the bone turns.")
    return found


def evaluate_assembly(
    measured: Mapping[str, Any],
    *,
    expected_parts: Sequence[str],
    target_fingerprints: tuple[str | None, str | None],
    target_rest_matrices: Mapping[str, Any] | None = None,
    part_geometry: Mapping[str, Mapping[str, Any]] | None = None,
    intersection_baselines: Mapping[tuple[str, str], Mapping[str, Any]] | None = None,
    limits: Mapping[str, float] | None = None,
    attachments: Mapping[str, Mapping[str, Any]] | None = None,
    deform_bones_only: bool = True,
) -> dict[str, Any]:
    """Return {check: result}, the findings behind them, and an overall result.

    A check fails when the file is not what the plan says or would not deform
    as a character at all. It needs review when the file is sound but a person
    should look: parts cutting into each other, open edges, loose weights.

    `intersection_baselines` maps a pair of part IDs (sorted) to what the baseline
    of their asset, or the approved conversion of one onto the other, says of them:
    `{"pair": ..., "measured_on": ...}`. A pair that
    is not in it has no baseline. None means nobody looked for one, and every
    crossing needs review as it did before there were baselines.

    `attachments` has, by part ID, the bone and the bounds in the scene of every part
    an anchor placed. With any, the result has the check `attachments`.
    """
    settings = {**DEFAULT_LIMITS, **(limits or {})}
    findings: dict[str, list[str]] = {check: [] for check in (*CHECKS, ATTACHMENTS)}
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

    # -- more bones on a vertex than an engine keeps by default: the weights are sound,
    # and whether it matters depends on them and on the project's limit, so a person
    # decides. A check of its own: approving it must not let weights that do not add
    # up pass with it.
    for mesh in meshes:
        over_limit = sum(vertices for count, vertices in
                         (mesh.get("bone_influence_counts") or {}).items()
                         if int(count) > ENGINE_BONE_INFLUENCES)
        if over_limit:
            findings["bone_influences"].append(
                f"{mesh['name']}: {over_limit} of {mesh['vertex_count']} vertices use "
                f"more than {ENGINE_BONE_INFLUENCES} bone influences (up to "
                f"{mesh.get('max_bone_influences', 'an unknown number')}); "
                "Unreal Engine's default limit can change their deformation."
            )
    results["bone_influences"] = "needs_review" if findings["bone_influences"] else "passed"

    # -- what the engine is known to break on import
    results["engine_import"], findings["engine_import"] = evaluate_engine_import(
        meshes, measured.get("skeleton"), deform_bones_only=deform_bones_only)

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
        if torn := pose["torn_poses"]:
            others = len({entry["bone"] for entry in torn} - {pose["worst_bone"]})
            findings["pose_deformation"].append(
                f"Turning {pose['worst_bone']} by {settings['bend_degrees']:g} degrees tears "
                f"{pose['worst_mesh']}: {describe_tears(pose['tears'])}"
                + (f" So do {others} other bones." if others else "")
                + (" In that pose, " + describe_summary(pose["edge_changes"])
                   if pose.get("edge_changes") else "")
            )
            verdicts.append("needs_review")
        results["pose_deformation"] = _worst(verdicts)

    # -- anchored parts: rigid on their bone, where the plan put them
    if attachments:
        findings[ATTACHMENTS] = attachment_findings(
            attachments, measured.get("attachments") or {}, settings["follow_tolerance"])
        results[ATTACHMENTS] = "failed" if findings[ATTACHMENTS] else "passed"

    # -- parts cutting into each other
    # A crossing needs review unless the asset its parts are from had it already:
    # sound characters cross themselves, and that is told from a crossing that
    # assembly or a later change added by the baseline of the asset. So is a converted
    # garment on its reference body, by the crossing a person approved with the conversion,
    # and any two parts of different assets whose crossing a person approved to be kept.
    overlaps = [pair for pair in measured.get("intersections", []) if pair["face_pairs"]]
    intersection_origins = []
    for pair in overlaps:
        known = (intersection_baselines or {}).get(tuple(sorted((pair["a"], pair["b"]))))
        origin = compare_crossing(pair, known and known["pair"], known and known["measured_on"],
                                  settings["intersection_growth_tolerance"])
        intersection_origins.append(origin)
        if intersection_baselines is None:        # nobody looked for a baseline
            findings["intersections"].append(describe_crossing(pair))
        elif origin["origin"] not in AS_GIVEN:
            findings["intersections"].append(
                describe_crossing(pair) + " " + describe_origin(origin))
    # The same surface twice is no crossing of two garments, and flat faces that lie on
    # each other need not cross at all. Parts of one asset are as the asset has them.
    for pair in measured.get("intersections", []):
        known = (intersection_baselines or {}).get(tuple(sorted((pair["a"], pair["b"]))))
        if (not known or known["measured_on"] in MEASURED_BY_APPROVAL) and (copied := describe_copy(pair)):
            findings["intersections"].append(copied)
    results["intersections"] = "needs_review" if findings["intersections"] else "passed"

    # -- open edges, where a part was cut from its neighbour
    # Open edges need review, but for those the asset as it was given has: a sleeve
    # or a hem is open in a sound character. That is taken from places, not from
    # counts: every open edge of the mesh has to lie where the part's baseline has
    # one that the asset has too, and none of the part's may be missing. Where only
    # counts are known, the origin is recorded and the edges are reviewed.
    seam_origins = []
    for mesh in meshes:
        count = mesh["boundary_edge_count"]
        known = (part_geometry or {}).get(mesh["name"])
        placed = mesh.get("open_edges")
        origin = {"mesh": mesh["name"], "boundary_edge_count": count,
                  "part_boundary_edge_count": None, "cut_boundary_edge_count": None,
                  "open_edges": placed, "origin": "unknown"}
        text = f"{mesh['name']} has {count} open boundary edges."
        if known is not None:
            before, cut = known["boundary_edge_count"], known.get("cut_boundary_edge_count", 0)
            origin.update(part_boundary_edge_count=before, cut_boundary_edge_count=cut)
            if count != before:
                origin["origin"] = "changed_after_extraction"
                text = (f"{mesh['name']} has {count} open boundary edges, but its part had "
                        f"{before} when it was extracted: assembly or a file round trip "
                        "changed the mesh.")
            elif count:
                origin["origin"] = ("source_mesh" if cut == 0 else
                                    "material_split" if cut >= count else
                                    "source_mesh_and_material_split")
                text = (f"{mesh['name']} has {count} open boundary edges, as many as its part "
                        f"had when it was extracted: {cut} opened by splitting the source "
                        f"mesh, {max(count - cut, 0)} already open in the source mesh.")
            else:
                origin["origin"] = "none"
            if count and count == before and placed:
                if (placed["count"] == count == placed["as_given"]
                        and not placed["missing"] and not placed.get("at_folds")):
                    origin["origin"] = "asset_as_given"
                elif placed.get("at_folds") and placed["as_given"] == count:
                    text += (f" By place they are the asset's own, but {placed['at_folds']} "
                             "end where more than two faces meet: the free side of a "
                             "folded face or a fin, not the rim of an opening.")
                else:
                    text += (f" By place: {placed['as_given']} where the asset as it was "
                             f"given has an open edge, {placed['opened_by_cut']} where "
                             f"cutting the part opened one, {placed['not_in_part']} where "
                             f"the part had none; {placed['missing']} of the part's are "
                             "not in the assembly.")
        if ((count and origin["origin"] != "asset_as_given")
                or origin["origin"] == "changed_after_extraction"):
            findings["seams"].append(text)
        seam_origins.append(origin)
    results["seams"] = "needs_review" if findings["seams"] else "passed"

    overall = _worst(list(results.values()))
    return {
        "results": results,
        "findings": {check: found for check, found in findings.items() if found},
        "overall": "needs_review" if overall == "not_run" else overall,
        "seam_origins": seam_origins,
        "intersection_origins": intersection_origins,
        "limits": settings,
    }
