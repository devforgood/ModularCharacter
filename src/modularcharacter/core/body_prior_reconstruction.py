"""Orchestrate correspondence-driven boundary splitting and seam reconstruction."""
from __future__ import annotations

import json
import math
import tempfile
from pathlib import Path
from typing import Any

from modularcharacter.core.body_prior_seam import (
    BodyPriorSeamError,
    stitch_body_prior_boundary_loops,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json


class BodyPriorReconstructionError(ValueError):
    """A split boundary cannot be safely reconstructed into a seam."""


def reconstruct_body_prior_seam(
    *, split_mesh_path: Path, split_manifest_path: Path, output_path: Path,
    max_gap: float,
) -> dict[str, Any]:
    """Consume a hash-bound split manifest and bridge its two sampled boundary loops.

    Sample indices are restored to each source loop's directed order using their
    original edge/fraction references. The existing seam builder then performs
    gap, winding, degeneracy and manifold checks. No smoothing or approval occurs.
    """
    mesh = Path(split_mesh_path).expanduser().resolve()
    split_manifest = Path(split_manifest_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    report_path = output.with_suffix(output.suffix + ".reconstruction.json")
    seam_report_path = output.with_suffix(output.suffix + ".seam.json")
    if not mesh.is_file() or not split_manifest.is_file():
        raise BodyPriorReconstructionError("split mesh and split manifest must exist")
    if output in {mesh, split_manifest} or report_path in {mesh, split_manifest}:
        raise BodyPriorReconstructionError("output paths must be distinct from inputs")
    if output.exists() or report_path.exists() or seam_report_path.exists():
        raise BodyPriorReconstructionError("reconstruction outputs must be new paths")
    if isinstance(max_gap, bool) or not isinstance(max_gap, (int, float)) or not math.isfinite(max_gap) or max_gap <= 0:
        raise BodyPriorReconstructionError("max_gap must be a finite positive number")
    try:
        report = json.loads(split_manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BodyPriorReconstructionError(f"cannot read split manifest: {error}") from error
    if not isinstance(report, dict) or report.get("schema_version") != "1.0":
        raise BodyPriorReconstructionError("unsupported split manifest schema")
    if report.get("status") != "needs_review" or report.get("approval_ready") is not False:
        raise BodyPriorReconstructionError("split manifest must remain explicitly unapproved")
    if report.get("output_mesh_sha256") != sha256_file(mesh):
        raise BodyPriorReconstructionError("split manifest is not bound to this exact split mesh")
    loops = report.get("boundary_loops")
    sample_indices = report.get("sample_vertex_indices")
    locations = report.get("sample_edge_locations")
    if not all(isinstance(value, dict) for value in (loops, sample_indices, locations)):
        raise BodyPriorReconstructionError("split manifest is missing loop or sample mappings")
    if set(loops) != {"loop_a", "loop_b"} or set(sample_indices) != set(loops) or set(locations) != set(loops):
        raise BodyPriorReconstructionError("split manifest must describe exactly loop_a and loop_b")
    ordered: dict[str, list[int]] = {}
    for name in ("loop_a", "loop_b"):
        loop = loops[name]
        indices = sample_indices[name]
        refs = locations[name]
        if not isinstance(loop, list) or len(loop) < 3 or not isinstance(indices, list) or not isinstance(refs, list) or len(indices) != len(refs) or len(indices) < 3:
            raise BodyPriorReconstructionError(f"{name} has incomplete sample mappings")
        entries = []
        for vertex_index, ref in zip(indices, refs, strict=True):
            if type(vertex_index) is not int or vertex_index < 0 or not isinstance(ref, dict):
                raise BodyPriorReconstructionError(f"{name} has an invalid sample mapping")
            edge_index, fraction = ref.get("edge_index"), ref.get("edge_fraction")
            if type(edge_index) is not int or not 0 <= edge_index < len(loop):
                raise BodyPriorReconstructionError(f"{name} has an invalid source edge index")
            if isinstance(fraction, bool) or not isinstance(fraction, (int, float)) or not math.isfinite(fraction) or not 0 <= fraction < 1:
                raise BodyPriorReconstructionError(f"{name} has an invalid source edge fraction")
            entries.append((edge_index + float(fraction), vertex_index))
        entries.sort(key=lambda item: item[0])
        if len({position for position, _ in entries}) != len(entries) or len({index for _, index in entries}) != len(entries):
            raise BodyPriorReconstructionError(f"{name} has duplicate correspondence samples")
        ordered[name] = [index for _, index in entries]
    if len(ordered["loop_a"]) != len(ordered["loop_b"]):
        raise BodyPriorReconstructionError("correspondence loops must have equal sample counts")

    seam_spec = {
        "schema_version": "1.0",
        "mesh_sha256": sha256_file(mesh),
        "boundary_loops": ordered,
        "max_gap": float(max_gap),
    }
    try:
        with tempfile.TemporaryDirectory(prefix="body-prior-seam-") as temporary:
            spec_path = Path(temporary) / "seam-spec.json"
            spec_path.write_text(json.dumps(seam_spec, indent=2), encoding="utf-8")
            seam_report = stitch_body_prior_boundary_loops(
                mesh_path=mesh, seam_spec_path=spec_path, output_path=output
            )
    except (BodyPriorSeamError, OSError, ValueError) as error:
        raise BodyPriorReconstructionError(f"seam reconstruction failed: {error}") from error

    result = {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "correspondence_driven_boundary_split_and_explicit_seam_v1",
        "split_mesh_sha256": sha256_file(mesh),
        "split_manifest_sha256": sha256_file(split_manifest),
        "output_mesh_sha256": seam_report["output_mesh_sha256"],
        "output": output.name,
        "sample_count": len(ordered["loop_a"]),
        "seam_triangle_count": seam_report["seam_triangle_count"],
        "seam_report": seam_report_path.name,
        "review_reasons": [
            "the seam is a linear bridge, not anatomical surface fairing",
            "self-intersection and normal continuity require independent geometry validation",
            "UVs, materials, vertex groups, shape keys and skin weights are not preserved by ASCII PLY",
            "human review remains mandatory; no approval is granted",
        ],
    }
    write_json(report_path, result)
    return result
