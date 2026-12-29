"""`modularcharacter body-fit` from files to a candidate mesh, in Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import body_fit_cases as cases
import pytest
from jsonschema import Draft202012Validator

from modularcharacter import cli

pytestmark = pytest.mark.blender
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def write_obj(path: Path, points, faces) -> None:
    # An OBJ file has Y up; Blender reads (x, y, z) as (x, -z, y).
    path.write_text("o body\n" + "".join(f"v {x:.7f} {z:.7f} {-y:.7f}\n" for x, y, z in points)
                    + "".join("f " + " ".join(str(index + 1) for index in face) + "\n"
                              for face in faces), encoding="utf-8")


def read_obj(path: Path) -> list[tuple[float, float, float]]:
    rows = [line.split()[1:] for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("v ")]
    return [(float(x), -float(z), float(y)) for x, y, z in rows]


def body_fit(blender: str, folder: Path, points=None, request=None, faces=None) -> tuple[int, dict, Path]:
    folder.mkdir()
    source = folder / "body.obj"
    write_obj(source, points or cases.source_points(), faces or cases.polygons())
    before = source.read_bytes()
    digest = hashlib.sha256(before).hexdigest()
    arguments = ["body-fit", str(source), "--blender", blender, "--output-root",
                 str(folder / "out")]
    for name, document in (("request", request or cases.request()),
                           ("template", cases.profile()),
                           ("assessment", cases.assessment(digest))):
        (folder / f"{name}.json").write_text(json.dumps(document), encoding="utf-8")
        arguments += [f"--{name}", str(folder / f"{name}.json")]
    code = cli.main(arguments)
    results = folder / "out" / "asset-tube" / "body-fit"
    report = json.loads((results / "body-fit-report.json").read_text(encoding="utf-8"))
    schema = json.loads((SCHEMAS / "body-fit-report.schema.json").read_text(encoding="utf-8"))
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    assert source.read_bytes() == before and report["source"]["unchanged"]
    assert not list(results.glob(".*.json"))
    return code, report, results


def test_a_candidate_is_written_and_a_broken_one_is_not(blender: str, tmp_path: Path) -> None:
    code, report, results = body_fit(blender, tmp_path / "good")
    assert (code, report["status"]) == (0, "candidate"), report["messages"]
    moved = read_obj(results / "candidate.obj")
    for place in (0, 24 * cases.SIDES + 2):     # the torso where it was, the arm on the template
        assert moved[place] == pytest.approx(cases.template_points()[place], abs=1e-5)
    assert report["candidate"]["sha256"] == hashlib.sha256(
        (results / "candidate.obj").read_bytes()).hexdigest()
    assert report["topology_sha256"] == report["files"]["topology.json"]
    assert set(report["files"]) == {"candidate.obj", "review.blend", "topology.json",
                                    "logs/fit.log"}
    assert all(report["preservation"].values())
    assert report["blender_geometry"]["self_intersection_pair_count"] == 0

    # A candidate that fails a check is not left behind, and the report says which.
    request = cases.request()
    request["limits"]["max_edge_displacement_delta"] = 0.001
    code, report, results = body_fit(blender, tmp_path / "failed", request=request)
    assert (code, report["status"], report["candidate"]) == (1, "failed", None)
    assert "edge_displacement_discontinuity" in report["messages"][0]
    assert report["blender_geometry"]["maximum_edge_displacement_delta"] > 0.001
    assert not (results / "candidate.obj").exists() and not (results / "review.blend").exists()


def test_a_mesh_split_at_every_edge_is_one_surface(blender: str, tmp_path: Path) -> None:
    """GLB splits vertices at seams; the faces beside a seam do not cross each other."""
    points, faces, request = [], [], cases.request()
    for face in cases.polygons():
        faces.append(tuple(range(len(points), len(points) + len(face))))
        points += [cases.source_points()[index] for index in face]
    for mark in request["landmarks"].values():
        mark["vertex_index"] = points.index(cases.source_points()[mark["vertex_index"]])
    code, report, _ = body_fit(blender, tmp_path / "split", points, request, faces)
    assert (code, report["status"]) == (0, "candidate"), report["messages"]
    assert report["mesh"]["vertex_count"] == len(points)
    assert report["mesh"]["place_count"] == len(cases.source_points())
