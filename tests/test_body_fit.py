"""Inputs, solve and measures of `body-fit`, without Blender."""
from __future__ import annotations

import json
import math
from pathlib import Path

import body_fit_cases as cases
import pytest
from jsonschema import Draft202012Validator

from modularcharacter import cli
from modularcharacter.core.body_fit import BodyFitError, fit_body, places_of, read_inputs

SHA = "a" * 64
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def inputs(request=None, profile=None, **more) -> dict:
    return read_inputs(request or cases.request(), profile or cases.profile(),
                       cases.assessment(SHA, **more), SHA)


def fit(given: dict, points=None, faces=None):
    faces = faces or cases.triangles()
    return fit_body(points or cases.source_points(), cases.edges(faces), faces, given,
                    asset_sha256=SHA, topology_sha256="b" * 64)


def test_the_cases_are_what_the_schemas_ask_for() -> None:
    for name, document in (("body-fit-request", cases.request()),
                           ("body-template-profile", cases.profile()),
                           ("body-reconstruction-report", cases.assessment(SHA))):
        schema = json.loads((SCHEMAS / f"{name}.schema.json").read_text(encoding="utf-8"))
        assert [error.message for error in Draft202012Validator(schema).iter_errors(document)] == []


def test_the_arm_comes_to_the_template_and_is_measured() -> None:
    displacement, report = fit(inputs())
    assert (report["status"], report["review_reasons"]) == ("candidate", [])
    arm, torso = report["regions"]
    assert (arm["region_id"], arm["status"], torso["status"]) == ("arm", "fitted", "held")
    assert arm["landmark_rms_before"] == pytest.approx(math.hypot(*cases.SHIFT))
    assert arm["landmark_rms_after"] == pytest.approx(0.0, abs=1e-9)
    assert arm["displacement"]["max"] == pytest.approx(math.hypot(*cases.SHIFT))
    assert 0 < arm["displacement"]["p50"] <= arm["displacement"]["p95"]
    landmark, between = 24 * cases.SIDES + 2, 24 * cases.SIDES
    derived, template = displacement["derived_vertices"], cases.template_points()
    assert derived[landmark] == pytest.approx(template[landmark])
    # Between landmarks the displacement has faded a little: a known limit of the method.
    assert 0 < math.dist(derived[between], template[between]) < 0.1 * math.hypot(*cases.SHIFT)
    assert arm["vertex_count"] + torso["vertex_count"] == report["mesh"]["vertex_count"]
    # The regions share out the whole surface, and a closed one has a volume.
    whole = 2 * math.pi * 0.15 * 2.4
    assert arm["surface_area_before"] + torso["surface_area_before"] == pytest.approx(whole, rel=0.1)
    assert report["mesh"]["closed"]
    assert report["mesh"]["volume_after"] == pytest.approx(math.pi * 0.15 ** 2 * 2.4, rel=0.06)


def test_vertices_split_at_a_seam_move_together() -> None:
    """A format that splits every face apart gives the same surface back, not a torn one."""
    points, faces = [], []
    for face in cases.triangles():
        faces.append(tuple(range(len(points), len(points) + 3)))
        points += [cases.source_points()[index] for index in face]
    request = cases.request()
    for mark in request["landmarks"].values():
        mark["vertex_index"] = points.index(cases.source_points()[mark["vertex_index"]])
    displacement, report = fit(inputs(request), points, faces)
    whole, _ = fit(inputs())
    assert report["status"] == "candidate"
    assert report["mesh"]["place_count"] == len(cases.source_points()) < len(points)
    split = [index for face in cases.triangles() for index in face]
    for index, moved in zip(split, displacement["derived_vertices"], strict=True):
        assert moved == pytest.approx(whole["derived_vertices"][index])


def test_places_are_found_across_the_border_of_a_cell() -> None:
    assert places_of([(0.9999999e-6, 0, 0), (1.0000001e-6, 0, 0), (1.0, 0, 0)]) == [0, 0, 2]


def test_nothing_to_fit_changes_nothing() -> None:
    displacement, report = fit(inputs(arm="clothing_occluded"))
    assert (report["status"], report["vertices"]["moved"]) == ("no_change", 0)
    assert displacement["derived_vertices"] == [list(point) for point in cases.source_points()]


def test_what_was_not_fitted_and_should_be_goes_to_review() -> None:
    request = cases.request()
    request["limits"]["max_displacement"] = 0.01
    _, report = fit(inputs(request))
    assert report["status"] == "needs_review"
    assert report["review_reasons"] == ["mean_displacement_over_limit"]
    request = cases.request()
    request["limits"]["falloff_radius"] = 0.3
    _, report = fit(inputs(request))
    assert report["review_reasons"] == ["vertices_without_a_decided_region"]
    assert report["vertices"]["undecided"] > 0 and report["mesh"]["surface_area_undecided"] > 0


def test_inputs_that_do_not_belong_together_are_refused() -> None:
    with pytest.raises(BodyFitError, match="another file"):
        read_inputs(cases.request(), cases.profile(), cases.assessment("d" * 64), SHA)
    profile = cases.profile()
    profile["asset"]["sha256"] = "d" * 64
    with pytest.raises(BodyFitError, match="against this template"):
        inputs(profile=profile)

    def broken(change, message: str) -> None:
        request = cases.request()
        change(request)
        with pytest.raises(BodyFitError, match=message):
            fit(inputs(request))

    broken(lambda r: r["landmarks"].update(nose={"vertex_index": 1, "confidence": 1.0}),
           "no landmark nose")
    broken(lambda r: r["landmarks"]["arm-0"].update(vertex_index=10 ** 6), "outside the mesh")
    broken(lambda r: r["landmarks"]["arm-0"].update(vertex=1), "unknown fields: vertex")
    broken(lambda r: r["limits"].pop("max_rms_error"), "limits.max_rms_error")
    broken(lambda r: r["limits"].update(falloff_radius=0), "limits.falloff_radius")
    broken(lambda r: r.update(region_adjacency=[["arm", "head"]]), "region_adjacency")
    broken(lambda r: r.update(schema_version="9"), "schema_version")


def test_the_command_refuses_before_it_starts_blender(tmp_path: Path, capsys) -> None:
    source = tmp_path / "body.obj"
    source.write_text("v 0 0 0\n", encoding="utf-8")
    paths = {}
    for name, document in (("request", cases.request()), ("template", cases.profile()),
                           ("assessment", cases.assessment(SHA))):
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(document), encoding="utf-8")
    code = cli.main(["body-fit", str(source), "--output-root", str(tmp_path / "out"),
                     *(f"--{name}={path}" for name, path in paths.items())])
    assert code == 2 and "another file" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
