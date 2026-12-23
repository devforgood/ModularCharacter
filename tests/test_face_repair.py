"""Repairing a face: what is painted, with which model, and what may stand."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fake_comfyui import FakeComfyUI
from jsonschema import Draft202012Validator

from modularcharacter.adapters.comfyui.client import ComfyUIClient, ComfyUIError
from modularcharacter.core.face_repair.plan import PlanError, drift, judge, plan_repair
from modularcharacter.core.materials.registry import RegistryError, check_models, load_registry
from modularcharacter.core.materials.workflow import WorkflowError, load_workflow, models_used
from modularcharacter.face_repair_run import load_contract

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "comfyui"
SDXL = "sd_xl_base_1.0.safetensors"


def lacks(*parts: str) -> dict:
    return {"findings": [
        *({"kind": "artifact", "finding": "lacks_fine_detail", "where": part} for part in parts),
        {"kind": "artifact", "finding": "metallic_skin", "where": "Skin"},
        {"kind": "blocker", "finding": "uv_shattered", "where": "face_skin"}]}


def test_brows_and_eyes_are_one_job_and_settings_are_left_to_others() -> None:
    plan = plan_repair(lacks("brows", "lips"), ["views_disagree"])
    assert [(job["name"], job["parts"], job["workflow"]) for job in plan["jobs"]] == [
        ("eyes", ["brows"], "face_detail_restore"), ("lips", ["lips"], "face_texture_inpaint")]
    assert plan["left"] == [{"finding": "metallic_skin", "where": "Skin"}]
    # Skin first: what is drawn afterwards on it is not smoothed over again.
    assert [job["name"] for job in plan_repair(lacks("eyes", "skin"), [])["jobs"]] == [
        "skin", "eyes"]
    assert plan_repair(lacks(), [])["jobs"] == []


@pytest.mark.parametrize("reason", ["face_not_found", "regions_out_of_place"])
def test_a_face_whose_parts_are_elsewhere_is_not_painted(reason: str) -> None:
    with pytest.raises(PlanError, match=reason):
        plan_repair(lacks("eyes"), [reason, "views_disagree"])


def test_too_little_detail_and_too_much_are_both_refused() -> None:
    assert [judge("eyes", fine) for fine in (None, 0.5, 3.0, 15.0)] == [False, False, True, False]


def test_landmarks_that_move_are_told_from_ones_not_found() -> None:
    face = [[0.0, 0.0], [100.0, 0.0], [50.0, 50.0]]
    assert drift(face, [[x + 1, y] for x, y in face]) == {
        "moved": 0.01, "limit": 0.03, "passed": True}
    assert drift(face, [[x + 9, y] for x, y in face])["passed"] is False
    assert drift(face, None)["passed"] is None and drift(None, None)["moved"] is None


def entry(**changes) -> dict:
    return {**json.loads((CONFIG / "models.json").read_text("utf-8"))["models"][0],
            "status": "pending", "approved_by": None, "approved_on": None, **changes}


def registry(tmp_path: Path, **changes) -> dict:
    path = tmp_path / "models.json"
    path.write_text(json.dumps({"schema_version": "1.0", "models": [entry(**changes)]}), "utf-8")
    return load_registry(path)


def test_only_an_approved_model_with_the_registered_file_may_paint(tmp_path: Path) -> None:
    used = [{"name": SDXL}]
    approved = registry(tmp_path, status="approved", approved_by="owner", approved_on="2026-12-23")
    good = entry()["sha256"]
    assert check_models(used, approved, {SDXL: good})[0]["file_verified"] is True
    assert check_models(used, approved, {SDXL: None})[0]["file_verified"] is False
    with pytest.raises(RegistryError, match="not the registered file"):
        check_models(used, approved, {SDXL: "0" * 64})
    with pytest.raises(RegistryError, match="license is unknown"):
        check_models([{"name": "sub/other.safetensors"}], approved, {})
    pending = registry(tmp_path)
    with pytest.raises(RegistryError, match="not approved yet"):
        check_models(used, pending, {})
    assert check_models(used, pending, {}, allow_pending=True)[0]["status"] == "pending"
    with pytest.raises(RegistryError, match="disallowed"):
        check_models(used, registry(tmp_path, status="disallowed"), {}, allow_pending=True)
    with pytest.raises(RegistryError, match="without who and when"):
        registry(tmp_path, status="approved")


def test_the_registry_and_workflows_shipped_fit_each_other() -> None:
    data = json.loads((CONFIG / "models.json").read_text("utf-8"))
    schema = json.loads((ROOT / "schemas" / "model-registry.schema.json").read_text("utf-8"))
    Draft202012Validator(schema).validate(data)
    contract, _ = load_contract(CONFIG / "face_workflows.json")
    known = load_registry(CONFIG / "models.json")
    for settings in contract["workflows"].values():
        workflow, _ = load_workflow(CONFIG / settings["file"])
        assert {used["name"] for used in models_used(workflow)} <= set(known)


def test_a_contract_without_a_setting_is_refused(tmp_path: Path) -> None:
    data = json.loads((CONFIG / "face_workflows.json").read_text("utf-8"))
    del data["workflows"]["face_detail_restore"]["denoise"]
    path = tmp_path / "workflows.json"
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(WorkflowError, match="lacks denoise"):
        load_contract(path)


def test_a_server_without_the_node_or_the_file_is_known_before_painting() -> None:
    workflow, _ = load_workflow(CONFIG / "face_inpaint.sdxl_base.json")
    with FakeComfyUI() as fake:
        assert ComfyUIClient(fake.url).lacking(workflow) == []
    with FakeComfyUI(lacks=("SetLatentNoiseMask", "checkpoint")) as fake:
        assert ComfyUIClient(fake.url).lacking(workflow) == [
            f"ckpt_name {SDXL}", "node type SetLatentNoiseMask"]


def test_a_job_given_up_on_is_cancelled() -> None:
    with FakeComfyUI(stall=True) as fake:
        client = ComfyUIClient(fake.url)
        with pytest.raises(ComfyUIError, match="did not finish"):
            client.wait("job1", timeout_seconds=0.05, poll_seconds=0.01)
        assert fake.posts == [("/queue", {"delete": ["job1"]}),
                              ("/interrupt", {"prompt_id": "job1"})]


numpy = pytest.importorskip("numpy")


def picture_of_regions():
    regions = numpy.full((300, 300), "", dtype="<U16")
    regions[60:240, 60:240] = "face_skin"
    regions[100:120, 90:130] = "eye_left"
    regions[80:90, 90:130] = "eyebrow_left"
    shown = numpy.zeros((300, 300), dtype=bool)
    shown[60:240, 60:240] = True
    return regions, shown


def test_the_mask_surrounds_a_part_and_stays_on_the_face() -> None:
    from modularcharacter.adapters.blender.face_patch import FEATHER, GROW, paint_mask, window
    regions, shown = picture_of_regions()
    regions[200, 200] = "eye_left"                       # one stray pixel is not the outline
    eye = paint_mask(regions, shown, [["eye_left", "eyebrow_left"]])
    assert eye[80:120, 90:130].min() == 1.0              # the gap between brow and eye too
    reach = int(GROW + FEATHER) + 1
    assert eye[:80 - reach].max() == 0.0 and eye[120 + reach:].max() == 0.0
    assert eye[~shown].max() == 0.0 and 0.0 < eye[100, 130 + int(GROW) + 4] < 1.0
    left, first, side = window(eye)
    rows, columns = numpy.nonzero(eye)
    assert left <= columns.min() and columns.max() < left + side
    assert first <= rows.min() and rows.max() < first + side
    skin = paint_mask(regions, shown, [["face_skin"]], [["eye_left", "eyebrow_left"]])
    assert skin[80:120, 90:130].max() == 0.0 and skin[200, 150] == 1.0
    assert paint_mask(regions, shown, [["lips"]]).max() == 0.0


def test_an_eye_under_a_patch_is_told_from_one_in_shadow_or_paint() -> None:
    from modularcharacter.adapters.blender.face_patch import apart, covered, hue, like_skin
    regions, _ = picture_of_regions()
    group = ["eye_left", "eyebrow_left"]
    picture = numpy.empty((300, 300, 3))
    picture[:] = (0.64, 0.47, 0.38)
    assert not covered(picture, regions, group)
    picture[60:145, 60:160] = (0.25, 0.17, 0.13)          # deep shadow, still skin
    assert not covered(picture, regions, group)
    picture[60:145, 60:160] = (0.17, 0.17, 0.20)          # dark blue leather
    assert covered(picture, regions, group)
    skin = like_skin(picture, regions)
    assert not skin[60:145, 60:160].any() and skin[150:, :].all()
    assert hue(picture, regions == "lips") is None and apart(None, hue(
        picture, regions == "face_skin")) is None


def test_what_the_mask_leaves_out_stays_as_it_was_to_the_bit() -> None:
    from modularcharacter.adapters.blender.face_patch import (
        grained, paint_mask, put_back, resized, window,
    )
    regions, shown = picture_of_regions()
    mask = paint_mask(regions, shown, [["eye_left"]])
    picture = numpy.random.default_rng(2).random((300, 300, 3))
    place = window(mask)
    result = put_back(picture, numpy.ones((64, 64, 3)), mask, place)
    assert (result[mask == 0.0] == picture[mask == 0.0]).all()
    assert numpy.allclose(result[mask == 1.0], 1.0)
    # Nothing shifts by cutting out, scaling and putting back.
    smooth = numpy.repeat(numpy.linspace(0, 1, 300)[None, :, None], 300, axis=0).repeat(3, axis=2)
    left, first, side = place
    square = smooth[first:first + side, left:left + side]
    for size in (side, 512, 128):
        assert numpy.abs(resized(resized(square, size), side) - square).max() < 0.006
    noisy = grained(picture, mask, 0.04)
    assert (noisy[mask == 0.0] == picture[mask == 0.0]).all() and (noisy != picture).any()
    assert (noisy == grained(picture, mask, 0.04)).all()
