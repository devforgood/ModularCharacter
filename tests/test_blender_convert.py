"""`modularcharacter convert`, from two characters to an exported one, against a real Blender."""
from __future__ import annotations

import hashlib
import json
import math
import shutil
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender
from jsonschema import Draft202012Validator

from modularcharacter import convert_cli
from modularcharacter.cli import UsageError, main
from modularcharacter.review_cli import decide, listing_of

pytestmark = pytest.mark.blender

RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n"
         "    - {match: shirt, category: clothing, subcategory: top, applies_to: object}\n"
         "    - {match: shirtsleeve, category: clothing, applies_to: object}\n"
         "    - {match: vest, category: clothing, subcategory: top, applies_to: object}\n"
         "    - {match: buckle, category: clothing, applies_to: object}\n")
# Of make_conversion_fixture.py: the heights of the two skeletons, and where its lowest is.
SCALE, LOW = 1.5 / 0.8175, 0.0575


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(REPO_ROOT / "schemas" / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


class Setup:
    def __init__(self, root: Path, blender: str, assets: Path, part_format: str) -> None:
        self.root, self.blender, self.out = root, blender, root / "out"
        script = REPO_ROOT / "tests" / "blender" / "make_conversion_fixture.py"
        made = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", str(script), "--", str(root / "made"))
        assert made.returncode == 0, made.stdout + made.stderr
        self.config = root / "pipeline.yaml"
        self.config.write_text(RULES + f"  export_format: {part_format}\n", encoding="utf-8")
        self.garment = self.extract(root / "made" / "smaller.blend")
        self.target = self.extract(assets / "humanoid_a_every_bone.fbx")

    def extract(self, source: Path) -> Path:
        assert main(["extract", str(source), "--output-root", str(self.out), "--blender",
                     self.blender, "--config", str(self.config)]) == 0
        return self.out / ("asset-" + sha256(source)[:16])

    def part(self, workspace: Path, name: str) -> str:
        return next(entry["part_id"] for entry in read(workspace / "character.json")["parts"]
                    if read(workspace / entry["record"])["source_objects"] == [name])

    def convert(self, *extra: str, garment: str = "Shirt", target: Path | None = None,
                out: Path | None = None) -> int:
        target = target or self.target
        return main(["convert", str(self.garment), "--part", self.part(self.garment, garment),
                     "--target", str(target), "--body", self.part(target, "Body"),
                     "--output-root", str(out or self.out), "--blender", self.blender,
                     "--config", str(self.config), *extra])

    def measure(self, part: Path) -> dict:
        result = self.root / "measured.json"
        script = REPO_ROOT / "tests" / "blender" / "measure_converted.py"
        done = run_blender(self.blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", str(script), "--", str(part), str(result))
        assert done.returncode == 0, done.stdout + done.stderr
        return read(result)

    def plan(self, label: str, *workspaces: Path) -> tuple[int, dict, Path]:
        path = self.root / label / "assembly-plan.json"
        code = main(["plan", *map(str, workspaces), "--target", str(self.target),
                     "--output", str(path), "--output-root", str(self.out)])
        return code, read(path), path


def conversions_in(out: Path) -> list[Path]:
    return [path.parent for path in out.glob("asset-*/conversion.json")]


def approve(workspace: Path, *extra: str) -> int:
    return main(["approve", str(workspace), "--subject", "conversion", "--reviewer", "Tester",
                 "--kind", "development", *extra])


@pytest.fixture(scope="module", params=["blend", "glb"])
def setup(request, blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Setup:
    return Setup(tmp_path_factory.mktemp("convert"), blender, assets, request.param)


@pytest.fixture(scope="module")
def converted(setup: Setup) -> Path:
    before = {path: sha256(path) for path in
              (*setup.garment.rglob("*"), *setup.target.rglob("*")) if path.is_file()}
    assert setup.convert() == 0
    assert {path: sha256(path) for path in
            (*setup.garment.rglob("*"), *setup.target.rglob("*")) if path.is_file()} == before
    assert not list(setup.out.glob(".converting-*"))
    [workspace] = conversions_in(setup.out)
    return workspace


def test_the_derived_asset_says_what_was_replaced_and_by_what(
    setup: Setup, converted: Path
) -> None:
    record = read(converted / "conversion.json")
    assert errors("conversion-record.schema.json", record) == []
    assert converted.name == "asset-" + record["conversion_id"].removeprefix("conversion-")
    assert record["status"] == "needs_review" and record["author_skinning"] == "replaced"
    assert record["scale"]["from"] == "skeleton_height"
    assert record["scale"]["factor"] == pytest.approx(SCALE, abs=1e-5)
    assert record["offset"] == pytest.approx([0, 0, 0.1 - SCALE * LOW], abs=1e-5)
    assert "scale_large" in {item["code"] for item in record["findings"]}
    assert record["measurements"]["preservation"]["problems"] == []
    assert record["measurements"]["transfer_distance"]["largest"] < 1e-5
    # The lower half followed the spine alone, the upper half the chest to three quarters.
    # GLB splits the corners of a box, so the vertices are counted as a share.
    author = {bone["bone"]: bone for bone in record["measurements"]["author_bones"]}
    count = record["measurements"]["transfer_distance"]["vertex_count"]
    assert {name: (bone["vertices"] / count, bone["weight"] / count)
            for name, bone in author.items()} == {
        "Bone02": pytest.approx((1.0, 0.625)), "Bone03": pytest.approx((0.5, 0.375))}
    assert len(record["trial"]["compound_poses"]["poses"]) == 4

    manifest = read(converted / "manifest.json")
    assert errors("manifest.schema.json", manifest) == []
    assert manifest["derived_from"]["asset_id"] == setup.garment.name
    assert all(sha256(converted / name) == digest for name, digest in manifest["files"].items())
    character = read(converted / "character.json")
    assert errors("character.schema.json", character) == []
    [entry] = character["parts"]
    part = read(converted / entry["record"])
    assert errors("part.schema.json", part) == []
    assert (part["category"], part["subcategory"]) == ("clothing", "top")
    assert part["source_objects"] == ["Shirt"] and part["source_asset_id"] == converted.name
    assert part["rig"]["conversion"]["source"]["part_id"] == setup.part(setup.garment, "Shirt")
    target = read(setup.target / read(setup.target / "character.json")[
        "skeleton_profiles"][0]["record"])
    for key in ("skeleton_profile_id", "skeleton_fingerprint", "bind_pose_fingerprint"):
        assert part["rig"][key] == target[key]
    skeleton = read(converted / character["skeleton_profiles"][0]["record"])
    assert errors("skeleton-profile.schema.json", skeleton) == []
    assert skeleton["profile_kind"] == "converted"
    assert skeleton["conversion_id"] == record["conversion_id"]
    assert (converted / record["output"]["review_file"]).is_file()


def test_a_reviewer_gets_the_author_s_skinning_beside_it_and_pictures(
    setup: Setup, converted: Path, blender: str
) -> None:
    record = read(converted / "conversion.json")
    author = record["trial"]["author"]
    assert author["mesh"] == "Shirt" and author["bend"]["follow_error"]["Shirt"] < 1e-5
    compared = record["comparison"]
    # The author gave the shirt to two bones, the body gives it to two others.
    assert compared["bends"]["bones_tested"] == {"author": 2, "transferred": 2}
    assert [pose["name"] for pose in compared["poses"]] == [
        pose["name"] for pose in record["trial"]["compound_poses"]["poses"]]
    assert all(pose["author"] for pose in compared["poses"])

    drawn = {Path(picture["file"]).stem for picture in record["pictures"]}
    if not drawn:       # a machine without a display driver
        assert "no_pictures" in {item["code"] for item in record["findings"]}
        return
    assert {"conversion_rest", "conversion_distance", "conversion_bones",
            "conversion_poses"} <= drawn
    of = read(converted / "review" / "pictures.json")
    for picture in record["pictures"]:
        assert sha256(converted / picture["file"]) == picture["sha256"]
        assert of[Path(picture["file"]).stem] == record["output"]["file_sha256"]


def test_a_conversion_is_listed_and_decided_like_any_other_review(
    setup: Setup, converted: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    def listed(**what) -> dict:
        listing = listing_of(None, **what)
        [request] = listing["requests"]
        assert (request["subject"], request["scope_id"]) == ("conversion", converted.name)
        return {**listing, "request": request}

    copy = tmp_path / "kept"
    shutil.copytree(converted, copy)
    try:
        _, _, path = setup.plan("out/assemblies/asked", converted)
        found = listed(workspace=converted)
        assert found["state"] == "review_required" and found["request"]["pictures_required"]
        assert found["workspace"]["conversion"]["status"] == "needs_review"
        names = {picture["name"] for picture in found["request"]["pictures"]}
        assert names == {Path(picture["file"]).name
                         for picture in read(converted / "conversion.json")["pictures"]}
        identity = found["request"]["request_id"]
        assert [Path(name).name for name in found["request"]["review_files"]] == [
            "conversion.blend"]
        answer = {"workspace": converted, "kind": "development"}
        with pytest.raises(UsageError, match="not approved unseen"):
            decide(None, identity, "approve", "Tester", **answer)
        decide(None, identity, "reject", "Tester", "The collar bends.", **answer)
        assert errors("review-decisions.schema.json",
                      read(converted / "review-decisions.json")) == []
        assert listed(workspace=converted)["state"] == "rejected"
        assert listed(plan=path)["state"] == "rejected"
        decide(None, identity, "approve", "Tester",
               reviewed=[converted / "review" / "conversion.blend"], **answer)
        assert listed(workspace=converted)["state"] == "approved"
        assert setup.plan("decided", converted)[0] == 0
    finally:
        shutil.rmtree(converted)
        shutil.copytree(copy, converted)


def test_every_vertex_has_the_weights_of_the_place_it_lies_on(
    setup: Setup, converted: Path
) -> None:
    """The shirt lies on the box around the spine bone, whose lower end follows spine and
    hips alike and whose upper end the spine alone."""
    [entry] = read(converted / "character.json")["parts"]
    now = setup.measure(converted / entry["file"])
    before = setup.measure(setup.garment / read(
        setup.garment / "parts" / f"{setup.part(setup.garment, 'Shirt')}.json")["file"]["path"])
    assert now["scale"] == pytest.approx([1, 1, 1], abs=1e-6)
    for position, weights in zip(now["positions"], now["weights"], strict=True):
        up = (position[2] - 1.22) / 0.16
        assert weights == pytest.approx({"Bone02": 0.5 + 0.5 * up, "Bone01": 0.5 - 0.5 * up},
                                        abs=1e-4)
    assert {round(position[2], 4) for position in now["positions"]} == {1.26, 1.34}

    def carried(points: list) -> list:
        return [[SCALE * x, SCALE * y, SCALE * (z - LOW) + 0.1] for x, y, z in points]

    for key in ("polygons", "uvs", "colours", "materials", "name"):
        assert now[key] == before[key], key
    for one, other in zip(now["normals"], before["normals"], strict=True):
        assert one == pytest.approx(other, abs=1e-3)
    assert len(now["positions"]) == len(before["positions"])
    for one, other in zip(now["positions"], carried(before["positions"]), strict=True):
        assert one == pytest.approx(other, abs=1e-5)
    assert now["keys"].keys() == before["keys"].keys() and "Loose" in now["keys"]
    for name, points in now["keys"].items():
        for one, other in zip(points, carried(before["keys"][name]), strict=True):
            assert one == pytest.approx(other, abs=1e-5)


def test_the_gate_takes_a_converted_garment_only_as_approved_and_unchanged(
    setup: Setup, converted: Path, capsys: pytest.CaptureFixture, tmp_path: Path
) -> None:
    copy = setup.out / "kept"
    shutil.copytree(converted, copy)
    try:
        code, plan, _ = setup.plan("unapproved", converted)
        [entry] = plan["parts"]
        assert code == 1 and entry["compatibility_class"] == "converted"
        assert entry["reason_codes"] == ["conversion_needs_review"]
        capsys.readouterr()
        assert approve(converted) == 2 and "--reviewed" in capsys.readouterr().err
        assert approve(converted, "--reviewed", str(converted / "review" / "conversion.blend")) == 0
        assert errors("approvals.schema.json", read(converted / "approvals.json")) == []
        code, plan, _ = setup.plan("approved", converted)
        [entry] = plan["parts"]
        assert code == 0 and errors("assembly-plan.schema.json", plan) == []
        assert entry["compatibility_class"] == "converted" and entry["reason_codes"] == []
        assert [item["subject"] for item in entry["approvals"]] == ["conversion"]
        said = " ".join(plan["warnings"])
        assert "are not its author's" in said and "planned without the body" in said
        assert "development approvals" in said
        assert plan["policy"]["accepted_classes"] == ["exact", "converted"]

        # The same conversion again is the one that is there, and its approval stands.
        assert setup.convert() == 0
        assert setup.plan("again", converted)[0] == 0

        record = read(converted / "conversion.json")
        record["reasons"] = ["Nothing to see."]
        (converted / "conversion.json").write_text(json.dumps(record), encoding="utf-8")
        code, plan, _ = setup.plan("edited", converted)
        assert code == 1
        assert plan["parts"][0]["reason_codes"] == ["conversion_needs_review"]
        (converted / "conversion.json").unlink()
        code, plan, _ = setup.plan("gone", converted)
        assert plan["parts"][0]["reason_codes"] == ["conversion_record_missing"]
    finally:
        shutil.rmtree(converted)
        copy.replace(converted)


def test_a_converted_garment_is_assembled_and_exported_and_the_export_says_so(
    setup: Setup, converted: Path, capsys: pytest.CaptureFixture
) -> None:
    review = str(converted / "review" / "conversion.blend")
    assert approve(converted, "--reviewed", review) == 0
    code, plan, path = setup.plan("dressed", converted, setup.target)
    assert code == 0, plan["parts"]
    assert not any("planned without the body" in warning for warning in plan["warnings"])
    options = ["--output-root", str(setup.out), "--blender", setup.blender]
    assert main(["assemble", str(path), *options]) == 0
    main(["validate", str(path), *options])
    assert read(path)["validation"]["shared_skeleton"] == "passed"
    assert read(path)["validation"]["weight_integrity"] == "passed"
    capsys.readouterr()
    assert main(["export", str(path), *options, "--allow-unvalidated"]) == 0
    assert "are not its author's" in capsys.readouterr().out
    manifest = read(path.parent / "export" / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    assert {part["category"]: part["skinning"] for part in manifest["parts"]} == {
        "body": "author", "clothing": "transferred"}
    [entry] = manifest["conversions"]
    assert entry["conversion_id"] == read(converted / "conversion.json")["conversion_id"]
    assert any("are not its author's" in warning for warning in manifest["warnings"])


def test_a_crossing_approved_with_the_conversion_is_not_asked_about_in_an_assembly(
    setup: Setup, tmp_path: Path
) -> None:
    out = tmp_path / "tight"
    assert setup.convert("--scale", "1.7", out=out) == 0        # smaller than the body
    [garment] = conversions_in(out)
    [crossing] = read(garment / "conversion.json")["trial"]["intersections"]
    assert crossing["face_pairs"] > 0
    review = str(garment / "review" / "conversion.blend")
    options = ["--output-root", str(setup.out), "--blender", setup.blender]

    def validated(label: str) -> dict:
        code, plan, path = setup.plan(f"{label}-{tmp_path.name}", garment, setup.target)
        assert code == 0, plan["parts"]
        assert main(["assemble", str(path), "--workspace", str(garment), *options]) == 0
        main(["validate", str(path), *options])
        plan = read(path)
        assert errors("assembly-plan.schema.json", plan) == []
        return plan

    assert approve(garment, "--reviewed", review) == 0
    plan = validated("tight")
    [known] = plan["assembly"]["intersection_baselines"]
    assert known["measured_on"] == "approved_pair" and known["pair"] == crossing
    assert known["approval"]["kind"] == "development"
    [origin] = plan["validation"]["intersection_origins"]
    assert origin["origin"] == "approved_pair" and origin["growth"] == []
    assert origin["baseline_face_pairs"] == crossing["face_pairs"]
    assert plan["validation"]["intersections"] == "passed"
    # The fit is recorded; no check speaks of it.
    fit = plan["validation"]["measurements"]["fit"]
    assert fit["status"] == "measured" and fit["body"] == setup.part(setup.target, "Body")
    [worn] = fit["garments"]
    measured = read(garment / "conversion.json")["measurements"]["transfer_distance"]
    assert worn["median"] == pytest.approx(measured["median"], abs=1e-4)
    assert worn["inside"]["share"] == pytest.approx(measured["inside"]["share"], abs=0.01)
    assert "fit" not in plan["validation"]["findings"]

    # Without a standing approval of the conversion nothing speaks for the pair.
    code, plan, path = setup.plan(f"withdrawn-{tmp_path.name}", garment, setup.target)
    assert code == 0
    assert main(["approve", str(garment), "--subject", "conversion", "--withdraw"]) == 0
    assert main(["assemble", str(path), "--workspace", str(garment), *options]) == 0
    main(["validate", str(path), *options])
    plan = read(path)
    assert plan["assembly"]["intersection_baselines"] == []
    assert plan["validation"]["intersections"] == "needs_review"
    assert plan["validation"]["intersection_origins"][0]["origin"] == "no_baseline"


def test_the_openings_of_a_garment_are_its_own_after_the_conversion_too(
    setup: Setup, tmp_path: Path
) -> None:
    out = tmp_path / "open"
    assert setup.convert(garment="Vest", out=out) == 0
    [garment] = conversions_in(out)
    baseline = read(garment / "intersection-baseline.json")
    assert errors("intersection-baseline.schema.json", baseline) == []
    assert baseline["carried_over"]["part_id"] == setup.part(setup.garment, "Vest")
    assert "intersection-baseline.json" in read(
        garment / "manifest.json")["stages"]["conversion"]["files"]
    review = str(garment / "review" / "conversion.blend")
    assert approve(garment, "--reviewed", review) == 0
    options = ["--output-root", str(setup.out), "--blender", setup.blender]

    def seams(label: str) -> tuple[str, dict]:
        code, plan, path = setup.plan(f"{label}-{tmp_path.name}", garment, setup.target)
        assert code == 0, plan["parts"]
        assert main(["assemble", str(path), "--workspace", str(garment), *options]) == 0
        main(["validate", str(path), *options])
        checked = read(path)["validation"]
        [origin] = [entry for entry in checked["seam_origins"]
                    if entry["mesh"] in baseline["parts"]]
        return checked["seams"], origin

    verdict, origin = seams("open")
    assert origin["boundary_edge_count"] == 8 and origin["origin"] == "asset_as_given"
    assert origin["open_edges"]["as_given"] == 8 and origin["open_edges"]["missing"] == 0
    assert verdict == "passed"

    # An edge that is not where the garment's own one was is for a person, as ever.
    [part] = baseline["open_edges"]["parts"].values()
    part["edges"][0][0] += 0.01
    (garment / "intersection-baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    verdict, origin = seams("elsewhere")
    assert verdict == "needs_review" and origin["origin"] == "source_mesh"
    assert origin["open_edges"]["not_in_part"] == 1 and origin["open_edges"]["missing"] == 1


def test_a_run_converts_the_garment_it_was_told_to_and_waits_for_the_approval(
    setup: Setup, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    out = tmp_path / "run"
    garment, body = setup.part(setup.garment, "Vest"), setup.part(setup.target, "Body")
    target = assets / "humanoid_a_every_bone.fbx"
    command = ["run", str(target), str(setup.root / "made" / "smaller.blend"),
               "--output-root", str(out), "--blender", setup.blender,
               "--config", str(setup.config), "--part", body, "--part", garment]

    def report(code: int, *more: str) -> tuple[dict, Path]:
        assert main([*command, *more]) == code
        path = max(out.glob("runs/*/run-report.json"), key=lambda file: file.stat().st_mtime)
        found = read(path)
        assert errors("run-report.schema.json", found) == []
        return found, path

    # Nothing is converted unasked; the run says how to ask.
    refused, _ = report(1)
    assert refused["status"] == "failed" and refused["stopped_at"] == "plan"
    assert any("--convert GARMENT=BODY" in step for step in refused["next_steps"])
    assert conversions_in(out) == []
    unknown, _ = report(1, "--convert", f"{garment}={garment}")
    assert unknown["stopped_at"] == "convert" and conversions_in(out) == []

    ask = ("--convert", f"{garment}={body}")
    waiting, path = report(1, *ask)
    assert (waiting["status"], waiting["stopped_at"]) == ("needs_review", "plan")
    stages = {stage["stage"]: stage for stage in waiting["stages"]}
    assert stages["convert"]["status"] == "passed"
    [workspace] = conversions_in(out)
    record = read(workspace / "conversion.json")
    listed = {output["path"] for output in stages["convert"]["outputs"]}
    assert listed == {f"{workspace.name}/{name}" for name in
                      ("conversion.json", *(shown["file"] for shown in record["pictures"]))}
    assert any(str(workspace) in step and "--subject conversion" in step
               for step in waiting["next_steps"])
    page = (path.parent / "review.html").read_text(encoding="utf-8")
    for shown in record["pictures"]:
        assert f"../../{workspace.name}/{shown['file']}" in page
    plan = read(out / waiting["plan"])
    assert {entry["part_id"] for entry in plan["parts"]} == {body, record["output"]["part_id"]}
    [request] = listing_of(path.parent)["requests"]
    assert request["subject"] == "conversion" and request["state"] == "review_required"

    # The same run after the approval: the conversion is kept, and so is what was approved.
    before = sha256(workspace / "conversion.json")
    assert approve(workspace, "--reviewed", str(workspace / "review" / "conversion.blend")) == 0
    main(["resume", str(path.parent)])
    done = read(path)
    assert sha256(workspace / "conversion.json") == before
    assert done["stopped_at"] in (None, "validate") and done["policy"]["approvals_used"]
    plan = read(out / done["plan"])
    assert plan["validation"]["seams"] == plan["validation"]["intersections"] == "passed"


def test_a_run_takes_the_mapping_of_a_garment_with_other_bones(
    setup: Setup, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source, target = setup.root / "made" / "sleeve.blend", assets / "humanoid_a_every_bone.fbx"
    clothes, out = setup.extract(source), tmp_path / "run"
    garment, body = setup.part(clothes, "Shirt"), setup.part(setup.target, "Body")
    file = tmp_path / "bones.json"
    assert main(["convert", str(clothes), "--part", garment, "--target", str(setup.target),
                 "--body", body, "--propose-mapping", str(file)]) == 0
    draft = read(file)
    file.write_text(json.dumps({**draft, "reviewed_by": "Tester", "bones": [
        bone if bone["target"] else {**bone, "policy": "drop"} for bone in draft["bones"]]}),
        encoding="utf-8")

    # The gate says that it can be converted, and lets it pass no more than before.
    planned = tmp_path / "plan.json"
    plan = ["plan", str(clothes), "--part", garment, "--output", str(planned),
            "--output-root", str(out)]
    capsys.readouterr()
    assert main([*plan, "--target", str(setup.target), "--mapping", str(file)]) == 1
    assert "`convert --mapping`" in capsys.readouterr().out
    found = read(planned)
    assert errors("assembly-plan.schema.json", found) == []
    [entry] = found["parts"]
    assert (entry["accepted"], entry["compatibility_class"]) == (False, "convertible")
    assert {"skeleton_structure_mismatch", "conversion_required"} <= set(entry["reason_codes"])
    assert found["bone_mappings"] == [{
        "file_name": "bones.json", "sha256": sha256(file),
        "source_skeleton_profile_id": draft["source_skeleton_profile_id"]}]
    # A file for other skeletons says nothing about this plan.
    assert main([*plan, "--target", str(clothes), "--mapping", str(file)]) == 2
    assert "target skeleton is" in capsys.readouterr().err

    def run(*more: str) -> tuple[dict, Path]:
        assert main(["run", str(target), str(source), "--output-root", str(out), "--blender",
                     setup.blender, "--config", str(setup.config), "--part", body,
                     "--part", garment, "--convert", f"{garment}={body}", *more]) == 1
        path = max(out.glob("runs/*/run-report.json"), key=lambda place: place.stat().st_mtime)
        report = read(path)
        assert errors("run-report.schema.json", report) == []
        return report, path

    without, _ = run()
    assert (without["status"], without["stopped_at"]) == ("failed", "convert")
    assert any("--propose-mapping" in step and garment in step for step in without["next_steps"])
    assert conversions_in(out) == []

    waiting, path = run("--mapping", str(file))
    assert (waiting["status"], waiting["stopped_at"]) == ("needs_review", "plan")
    [workspace] = conversions_in(out)
    record = read(workspace / "conversion.json")
    assert record["mapping"]["sha256"] == waiting["bone_mappings"][0]["sha256"] == sha256(file)
    assert approve(workspace, "--reviewed", str(workspace / "review" / "conversion.blend")) == 0
    main(["resume", str(path.parent)])
    done = read(path)
    assert done["stopped_at"] in (None, "validate") and done["policy"]["approvals_used"]
    assert read(workspace / "conversion.json") == record


def test_what_is_not_converted_is_refused_and_leaves_nothing(
    setup: Setup, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    def refused(said: str, **options) -> None:
        capsys.readouterr()
        assert setup.convert(out=tmp_path / "none", **options) == 2
        assert said in capsys.readouterr().err
        assert not list((tmp_path / "none").glob("**/*.json"))

    refused("follows one bone", garment="Buckle")
    refused("only clothing", garment="Body")
    refused("other bones or another hierarchy",
            target=setup.extract(assets / "humanoid_a_plain.fbx"))
    refused("on the target skeleton already", target=setup.garment)
    mapping = tmp_path / "bones.json"
    capsys.readouterr()
    assert setup.convert("--propose-mapping", str(mapping), out=tmp_path / "none") == 2
    assert "no mapping file is taken" in capsys.readouterr().err and not mapping.exists()
    waiting = tmp_path / "waiting"
    shutil.copytree(setup.target, waiting)
    record = waiting / "parts" / f"{setup.part(waiting, 'Body')}.json"
    record.write_text(json.dumps({**read(record), "pose_status": "needs_review"}),
                      encoding="utf-8")
    refused("needs review", target=waiting)


def test_other_bones_are_converted_through_a_reviewed_mapping(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    garment, out = setup.extract(setup.root / "made" / "sleeve.blend"), tmp_path / "mapped"
    before = {path: sha256(path) for path in garment.rglob("*") if path.is_file()}
    body = setup.part(setup.target, "Body")
    file = tmp_path / "bones.json"

    def convert(*extra: str) -> tuple[int, str]:
        capsys.readouterr()
        code = main(["convert", str(garment), "--part", setup.part(garment, "Shirt"),
                     "--target", str(setup.target), "--body", body, "--output-root", str(out),
                     "--blender", setup.blender, "--config", str(setup.config), *extra])
        said = capsys.readouterr()
        return code, said.out + said.err

    code, said = convert()
    assert code == 2 and "--propose-mapping" in said
    code, said = convert("--propose-mapping", str(file))
    assert code == 0 and "19 of 21 bones" in said, said
    code, said = convert("--propose-mapping", str(file))
    assert code == 2 and "not written over" in said
    draft = read(file)
    assert errors("bone-mapping.schema.json", draft) == []
    code, said = convert("--mapping", str(file))
    assert code == 2 and "reviewed_by is empty" in said

    hanging = [bone for bone in draft["bones"] if bone["target"] is None]
    assert sorted(bone["source"] for bone in hanging) == ["Hang", "HangEnd"]
    for bone in hanging:
        bone["policy"] = "drop"
    forearm = next(bone for bone in draft["bones"] if bone["role"] == "left_forearm")

    def write(bones: list[dict]) -> None:
        file.write_text(json.dumps({**draft, "reviewed_by": "Tester", "bones": bones}),
                        encoding="utf-8")

    write([{**bone, "target": next(other["target"] for other in draft["bones"]
                                   if other["role"] == "right_forearm")}
           if bone is forearm else bone for bone in draft["bones"]])
    code, said = convert("--mapping", str(file))
    assert code == 2 and "is the left forearm of the garment's skeleton" in said
    # A bone nobody speaks of is not dropped by leaving it out.
    write([bone for bone in draft["bones"] if bone["source"] != "Hang"])
    code, said = convert("--mapping", str(file))
    assert code == 2 and "does not say what becomes of these bones" in said and "Hang" in said
    assert not list(out.glob("**/*.json"))

    write(draft["bones"])
    code, said = convert("--mapping", str(file))
    assert code == 0, said
    assert {path: sha256(path) for path in garment.rglob("*") if path.is_file()} == before
    [workspace] = conversions_in(out)
    record = read(workspace / "conversion.json")
    assert errors("conversion-record.schema.json", record) == []
    assert record["mapping"] == {"by": "file", "file": "bones.json", "sha256": sha256(file),
                                 "reviewed_by": "Tester"}
    measured = record["measurements"]
    count = measured["transfer_distance"]["vertex_count"]
    assert {bone["bone"]: (bone["vertices"] / count, bone["weight"] / count)
            for bone in measured["dropped_bones"]} == {
        "Hang": pytest.approx((0.5, 0.25)), "HangEnd": pytest.approx((0.5, 0.125))}
    assert {bone["bone"]: bone["target"] for bone in measured["author_bones"]} == {
        "Hang": None, "HangEnd": None, forearm["source"]: forearm["target"]}
    assert 0 < measured["limb_agreement"]["corresponding"]["mean_share"] < 1
    assert [item["code"] for item in record["findings"]].count("bone_dropped") == 2
    target = read(setup.target / read(setup.target / "character.json")[
        "skeleton_profiles"][0]["record"])
    [entry] = read(workspace / "character.json")["parts"]
    part = read(workspace / entry["record"])
    assert part["rig"]["skeleton_fingerprint"] == target["skeleton_fingerprint"]
    assert not {"Hang", "HangEnd"} & set(part["attributes"]["vertex_groups"])

    # The same file under another name is the same conversion.
    kept = sha256(workspace / "conversion.json")
    code, _ = convert("--mapping", str(file.rename(tmp_path / "renamed.json")))
    assert code == 0 and sha256(workspace / "conversion.json") == kept
    assert approve(workspace, "--reviewed", str(workspace / "review" / "conversion.blend")) == 0
    code, plan, _ = setup.plan("mapped", workspace, setup.target)
    entry = next(entry for entry in plan["parts"] if entry["conversion"])
    assert errors("assembly-plan.schema.json", plan) == []
    assert code == 0 and entry["compatibility_class"] == "converted"
    assert entry["conversion"]["mapping_sha256"] == record["mapping"]["sha256"]


def test_a_sleeve_is_fitted_to_the_joints_of_the_target_when_asked(
    setup: Setup, tmp_path: Path
) -> None:
    def joints(workspace: Path) -> dict[str, list[float]]:
        return {mark["name"]: mark["position"]
                for mark in read(workspace / "pose-profile.json")["joint_landmarks"]}

    def rings(points: list) -> list[tuple[list[float], float]]:
        """Middle and radius of the sleeve's three rings, from the shoulder down. GLB splits
        the corners and may order them anew, so places are put together."""
        places = sorted({tuple(round(value, 5) for value in point) for point in points})
        shoulder = joints(setup.target)["left_shoulder"]
        places.sort(key=lambda point: math.dist(point, shoulder))
        assert len(places) == 12
        found = []
        for start in (0, 4, 8):
            ring = places[start:start + 4]
            middle = [sum(point[axis] for point in ring) / 4 for axis in range(3)]
            found.append((middle, max(math.dist(point, middle) for point in ring)))
        return found

    plain, out = tmp_path / "plain", tmp_path / "fitted"
    assert setup.convert(garment="ShirtSleeve", out=plain) == 0
    assert setup.convert("--fit-limbs", garment="ShirtSleeve", out=out) == 0
    [before], [after] = conversions_in(plain), conversions_in(out)
    assert before.name != after.name
    record, other = read(after / "conversion.json"), read(before / "conversion.json")
    assert errors("conversion-record.schema.json", record) == []
    assert errors("conversion-record.schema.json", other) == []
    assert other["fit"] is None and "fit_limbs" not in other["settings"]
    assert record["settings"]["fit_limbs"] is True
    assert "limbs_fitted" in {item["code"] for item in record["findings"]}
    assert "limbs_fitted" not in {item["code"] for item in other["findings"]}
    assert record["measurements"]["preservation"]["problems"] == []
    assert record["measurements"]["fit"]["largest_move"] > 0.01

    [entry] = read(after / "character.json")["parts"]
    now = setup.measure(after / entry["file"])
    ours, theirs = joints(setup.garment), joints(setup.target)

    def between(marks: dict, first: str, second: str, share: float) -> list[float]:
        return [a + share * (b - a) for a, b in zip(
            marks[f"left_{first}"], marks[f"left_{second}"], strict=True)]

    for points, radius in ((now["positions"], 0.03), (now["keys"]["Wide"], 0.045)):
        for (middle, wide), way in zip(rings(points), (
                ("shoulder", "elbow", 0.3), ("elbow", "wrist", 0.0),
                ("elbow", "wrist", 0.7)), strict=True):
            assert middle == pytest.approx(between(theirs, *way), abs=2e-4)
            assert wide == pytest.approx(SCALE * radius, rel=0.03)
    # The author's normals point away from the arm, and still do. Blender keeps 16 bits.
    corners = [corner for polygon in now["polygons"] for corner in polygon]
    middles = [middle for middle, _ in rings(now["positions"])]
    seen = 0
    for corner, normal in zip(corners, now["normals"], strict=True):
        point = now["positions"][corner]
        middle = min(middles, key=lambda one: math.dist(one, point))
        if middle is not middles[1]:        # at the elbow the arm has two directions
            away = math.dist(point, middle)
            assert normal == pytest.approx(
                [(a - b) / away for a, b in zip(point, middle, strict=True)], abs=6e-3)
            seen += 1
    assert seen >= 16        # of 32 corners; GLB has triangles
    # The other one is where scale and offset leave it: not on the arm.
    [entry] = read(before / "character.json")["parts"]
    [first, *_] = rings(setup.measure(before / entry["file"])["positions"])
    x, y, z = between(ours, "shoulder", "elbow", 0.3)
    assert first[0] == pytest.approx([SCALE * x, SCALE * y, SCALE * (z - LOW) + 0.1], abs=1e-4)
    assert math.dist(first[0], between(theirs, "shoulder", "elbow", 0.3)) > 0.01

    # Its openings went with it: each recorded edge lies between two of its vertices.
    [part] = read(after / "intersection-baseline.json")["open_edges"]["parts"].values()
    assert part["count"] == 8
    for edge in part["edges"]:
        for end in (edge[:3], edge[3:]):
            assert min(math.dist(end, point) for point in now["positions"]) < 1e-5


def test_check_measures_and_converts_nothing(setup: Setup, tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    assert setup.convert("--check", "--output", str(report), out=tmp_path / "none") == 0
    found = read(report)
    assert found["status"] == "checked" and found["output"] is None
    assert found["measurements"]["transfer_distance"]["vertex_count"] >= 8
    assert not [path for path in (tmp_path / "none").rglob("*")]


def test_a_given_scale_is_another_conversion_and_may_lie_far_from_the_body(
    setup: Setup, converted: Path, tmp_path: Path
) -> None:
    out = tmp_path / "given"
    assert setup.convert("--scale", "3.0", out=out) == 0
    [workspace] = conversions_in(out)
    record = read(workspace / "conversion.json")
    assert record["scale"]["from"] == "given" and record["scale"]["factor"] == 3.0
    assert record["conversion_id"] != read(converted / "conversion.json")["conversion_id"]
    assert record["measurements"]["transfer_distance"]["median"] > 0.01


def test_a_conversion_that_broke_something_is_failed_and_cannot_be_approved(
    setup: Setup, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    real = convert_cli.run_script

    def broken(*args, **options):
        result = real(*args, **options)
        result["output"]["weights"]["unweighted_vertices"] = 3
        return result

    monkeypatch.setattr(convert_cli, "run_script", broken)
    out = tmp_path / "failed"
    assert setup.convert(out=out) == 1
    [workspace] = conversions_in(out)
    record = read(workspace / "conversion.json")
    assert errors("conversion-record.schema.json", record) == []
    assert record["status"] == "failed" and record["reasons"] == ["3 vertices have no weight."]
    assert errors("manifest.schema.json", read(workspace / "manifest.json")) == []
    assert not list(workspace.rglob("*.blend"))
    capsys.readouterr()
    assert approve(workspace, "--reviewed", str(workspace / "conversion.json")) == 2
    assert "cannot be approved" in capsys.readouterr().err
    assert main(["plan", str(workspace), "--target", str(setup.target), "--output",
                 str(tmp_path / "plan.json")]) == 2


def test_the_arithmetic_of_the_transfer(blender: str) -> None:
    script = REPO_ROOT / "tests" / "blender" / "check_weight_transfer.py"
    done = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                       "--python", str(script))
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("OK test_") == 5
