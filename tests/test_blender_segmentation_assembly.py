"""Parts cut out of one mesh by face labels, taken through `plan` and `assemble`.

The asset is the generated A-pose humanoid: a box on a rig. Half of its faces are
called clothing, which says nothing about real garments; the point is the path.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
LABELS = ["clothing"] * 3 + ["body"] * 3


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema: str, record: dict) -> list[str]:
    return [error.message for error in
            Draft202012Validator(read(SCHEMAS / schema)).iter_errors(record)]


@pytest.fixture(scope="module")
def job(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """The job workspace of the humanoid after `extract`, and labels for its box."""
    root = tmp_path_factory.mktemp("segmented_assembly")
    config = root / "pipeline.yaml"
    config.write_text("extraction:\n  export_format: blend\n", encoding="utf-8")
    source = assets / "humanoid_a.fbx"
    assert main(["extract", str(source), "--output-root", str(root), "--blender", blender,
                 "--config", str(config)]) == 0
    workspace = root / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    labels = root / "labels.json"
    labels.write_text(json.dumps({"schema_version": "1.0", "object": "Body",
                                  "face_count": 6, "labels": LABELS}), encoding="utf-8")
    return {"root": root, "source": source, "workspace": workspace, "labels": labels,
            "blender": blender, "assets": assets}


def segment(job: dict, *more: str) -> int:
    return main(["segment", str(job["source"]), "--job-workspace", str(job["workspace"]),
                 "--blender", job["blender"], "--labels", str(job["labels"]),
                 "--solver", "none", "--separate", *more])


def plan(job: dict, name: str, *workspaces: Path) -> tuple[int, dict, Path]:
    output = job["root"] / name / "assembly-plan.json"
    code = main(["plan", *map(str, workspaces), "--target", str(job["workspace"]),
                 "--output", str(output), "--output-root", str(job["root"])])
    found = read(output)
    assert errors("assembly-plan.schema.json", found) == []
    return code, found, output


def test_parts_that_need_review_are_not_planned(job: dict) -> None:
    # A box cut along its edges has a boundary of right angles: no confidence in that.
    assert segment(job) == 1
    folder = job["workspace"] / "segmentation"
    report = read(folder / "segmentation-report.json")
    assert report["asset_id"] == job["workspace"].name
    assert report["review_reasons"] == ["low_confidence"]
    assert report["separation"]["status"] == "separated"
    code, found, _ = plan(job, "review", folder)
    assert code == 1 and found["status"] == "rejected"
    assert [entry["reason_codes"] for entry in found["parts"]] == [
        ["segmentation_needs_review"]] * 2


def test_parts_take_the_pose_of_their_job_and_are_assembled(job: dict, capsys) -> None:
    extracted_before = read(job["workspace"] / "manifest.json")["stages"]["extraction"]
    # The person who looked lowers the threshold; nothing else stood in the way.
    assert segment(job, "--confidence-threshold", "0") == 0
    folder = job["workspace"] / "segmentation"
    report = read(folder / "segmentation-report.json")
    pose = read(job["workspace"] / "pose-profile.json")
    assert pose["status"] == "passed"
    for part in report["separation"]["parts"]:
        record = read(folder / part["record"])
        assert errors("part.schema.json", record) == []
        assert record["source_asset_id"] == job["workspace"].name
        assert record["pose_profile_id"] == pose["pose_profile_id"]
        assert record["pose_status"] == "passed" and record["transform"]["pose"] == "a_pose"
        assert record["file"]["path"] == f"segmentation/{part['file']}"
        assert not record["segmentation"]["review_required"]
    manifest = read(job["workspace"] / "manifest.json")
    assert errors("manifest.schema.json", manifest) == []
    assert manifest["stages"]["segmentation"]["part_count"] == 2
    assert manifest["stages"]["extraction"] == extracted_before
    # Where the two parts of the one mesh cut into each other is recorded beside them.
    baseline = read(folder / "intersection-baseline.json")
    assert errors("intersection-baseline.schema.json", baseline) == []
    assert baseline["asset_id"] == job["workspace"].name and baseline["measured_on"] == "source"
    assert baseline["parts"] == {
        part["part_id"]: read(folder / part["record"])["file"]["sha256"]
        for part in report["separation"]["parts"]}
    assert baseline["pair_count"] == 1
    assert report["files"]["intersection-baseline.json"] == manifest["files"][
        "segmentation/intersection-baseline.json"]

    code, found, path = plan(job, "taken", folder)
    assert code == 0 and found["status"] == "planned"
    assert sorted(entry["category"] for entry in found["parts"]) == ["body", "clothing"]
    assert all(entry["accepted"] and entry["reason_codes"] == [] for entry in found["parts"])
    assert not found["policy"]["experimental_override"]      # the pose gate was not relaxed
    assert main(["assemble", str(path), "--output-root", str(job["root"]),
                 "--blender", job["blender"]]) == 0
    assembled = read(path)
    assert assembled["status"] == "assembled" and len(assembled["assembly"]["parts"]) == 2
    # Each half of the box is open along the eight edges the separation cut.
    for part in assembled["assembly"]["parts"]:
        assert part["source_geometry"]["cut_boundary_edge_count"] == 8
    assert (path.parent / assembled["output"]["path"]).is_file()
    # Those edges are not the asset's: by place too they are the separation's, and
    # validation sends them to review.
    main(["validate", str(path), "--output-root", str(job["root"]), "--blender", job["blender"]])
    checked = read(path)["validation"]
    assert checked["seams"] == "needs_review"
    for origin in checked["seam_origins"]:
        assert origin["origin"] == "material_split"
        assert {key: origin["open_edges"][key] for key in (
            "compared_with", "count", "as_given", "opened_by_cut", "not_in_part",
            "missing")} == {"compared_with": "source", "count": 8, "as_given": 0,
                            "opened_by_cut": 8, "not_in_part": 0, "missing": 0}
    assert all("8 where cutting the part opened one" in text
               for text in checked["findings"]["seams"])
    # What is to be looked at is written for the person who reviews.
    [seams_file] = [entry for entry in checked["review_files"] if entry["check"] == "seams"]
    assert seams_file["file"] == "review/seams.blend"
    assert (path.parent / seams_file["file"]).is_file()

    # A person can let that check pass, and only then is the plan exported.
    rooted = ["--output-root", str(job["root"]), "--blender", job["blender"]]
    capsys.readouterr()
    assert main(["export", str(path), *rooted]) == 2
    assert "seams need review and no approval of them stands" in capsys.readouterr().err
    assert main(["approve", str(path.parent), "--subject", "validation", "--check", "seams",
                 "--reviewer", "Kim", "--note", "the cut between the halves"]) == 0
    record = read(path.parent / "validation-approvals.json")
    assert [error.message for error in Draft202012Validator(json.loads(
        (Path(__file__).resolve().parents[1] / "schemas" / "validation-approvals.schema.json"
         ).read_text(encoding="utf-8"))).iter_errors(record)] == []
    [approval] = record["approvals"]
    assert approval["accepted"] == checked["findings"]["seams"]
    assert sorted(approval["files"]) == sorted([assembled["output"]["path"], "seam-baseline.json"])
    assert main(["export", str(path), *rooted]) == 0
    exported = read(path)
    assert exported["status"] == "assembled"            # the checks did not validate it
    assert exported["validation"]["seams"] == "needs_review"
    assert exported["export"]["validated"] is False
    assert exported["export"]["validation_approvals"] == [approval["approval_id"]]
    manifest = read(path.parent / exported["export"]["manifest"])
    assert manifest["validated"] is False and manifest["validation_approvals"] == [{
        "approval_id": approval["approval_id"], "check": "seams", "reviewer": "Kim",
        "approved_at": approval["approved_at"], "kind": "human",
        "accepted": checked["findings"]["seams"]}]
    assert any("a person approved" in warning for warning in manifest["warnings"])
    assert not any("Not a production export" in warning for warning in manifest["warnings"])
    # Validating again says the same, so the approval still stands; withdrawn, it does not.
    main(["validate", str(path), *rooted])
    assert main(["export", str(path), *rooted]) == 0
    assert main(["approve", str(path), "--subject", "validation", "--check", "seams",
                 "--withdraw"]) == 0
    assert main(["export", str(path), *rooted]) == 2
    # Nothing but a check that needs review can be approved.
    assert main(["approve", str(path), "--subject", "validation", "--check", "intersections",
                 "--reviewer", "Kim"]) == 2
    assert "nothing to approve" in capsys.readouterr().err

    # A part file changed after the fact is not taken.
    part_file = job["workspace"] / found["parts"][0]["file"]["path"]
    original = part_file.read_bytes()
    part_file.write_bytes(original + b"x")
    try:
        code, found, _ = plan(job, "changed", folder)
        assert code == 1 and "part_file_changed" in found["parts"][0]["reason_codes"]
    finally:
        part_file.write_bytes(original)

    # The workspace itself still gives the parts `extract` made, as before.
    code, found, _ = plan(job, "extracted", job["workspace"])
    assert [entry["part_id"] for entry in found["parts"]] == [
        entry["part_id"] for entry in read(job["workspace"] / "character.json")["parts"]]


def test_without_a_job_the_parts_have_no_pose_and_are_refused(job: dict, tmp_path: Path) -> None:
    assert main(["segment", str(job["source"]), "--output-root", str(tmp_path),
                 "--blender", job["blender"], "--labels", str(job["labels"]),
                 "--solver", "none", "--separate", "--confidence-threshold", "0"]) == 0
    folder = next(tmp_path.iterdir()) / "segmentation"
    code, found, _ = plan(job, "no_pose", folder)
    assert code == 1
    assert [entry["reason_codes"] for entry in found["parts"]] == [["pose_unknown"]] * 2


def test_the_workspace_must_be_the_one_of_the_file(job: dict, tmp_path: Path, capsys) -> None:
    other = job["assets"] / "humanoid_t.fbx"
    assert main(["segment", str(other), "--job-workspace", str(job["workspace"]),
                 "--blender", job["blender"]]) == 2
    assert "workspace of another file" in capsys.readouterr().err
    assert main(["segment", str(job["source"]), "--job-workspace", str(tmp_path),
                 "--blender", job["blender"]]) == 2
    # A segmentation folder without separated parts is not a source of parts.
    assert main(["segment", str(job["source"]), "--output-root", str(tmp_path),
                 "--blender", job["blender"]]) == 0
    assert main(["plan", str(next(tmp_path.iterdir()) / "segmentation"),
                 "--target", str(job["workspace"]), "--output", str(tmp_path / "p.json")]) == 2


def test_a_reviewed_segmentation_is_planned_once_a_person_approves_it(job: dict, capsys) -> None:
    assert segment(job) == 1
    workspace, folder = job["workspace"], job["workspace"] / "segmentation"
    approve = ["approve", str(workspace), "--subject", "segmentation",
               "--output-root", str(job["root"])]
    assert main(approve) == 2                                  # nobody is named
    assert main([*approve[:1], str(workspace), "--subject", "pose", "--reviewer", "Kim"]) == 2
    assert "passed" in capsys.readouterr().err                 # that pose needs no approval
    assert not (workspace / "approvals.json").exists()

    assert main([*approve, "--reviewer", "Kim", "--note", "the cut follows the box"]) == 0
    document = read(workspace / "approvals.json")
    assert errors("approvals.schema.json", document) == []
    [approval] = document["approvals"]
    report = read(folder / "segmentation-report.json")
    assert approval["accepted"] == ["low_confidence"] == report["review_reasons"]
    assert sorted(approval["details"]["part_ids"]) == sorted(
        part["part_id"] for part in report["separation"]["parts"])
    assert len(approval["files"]) == 1 + 2 * len(report["separation"]["parts"])
    # The report still says what it said: approving changes no result.
    assert report["status"] == "needs_review"

    code, found, path = plan(job, "approved", folder)
    assert code == 0 and found["status"] == "planned"
    assert found["policy"]["approvals_used"] == [approval["approval_id"]]
    assert not found["policy"]["experimental_override"]
    for entry in found["parts"]:
        assert entry["accepted"] and entry["reason_codes"] == []
        assert [(used["subject"], used["reviewer"]) for used in entry["approvals"]] == [
            ("segmentation", "Kim")]
    assert any("the reviewer did" in warning for warning in found["warnings"])
    assert main(["assemble", str(path), "--output-root", str(job["root"]),
                 "--blender", job["blender"]]) == 0
    assert read(path)["status"] == "assembled"

    # The approval was of those files. A part changed afterwards is not covered.
    part_file = workspace / found["parts"][0]["file"]["path"]
    original = part_file.read_bytes()
    part_file.write_bytes(original + b"x")
    try:
        code, found, _ = plan(job, "approved-changed", folder)
        assert code == 1 and found["policy"]["approvals_used"] == []
        assert all("segmentation_needs_review" in entry["reason_codes"]
                   for entry in found["parts"])
    finally:
        part_file.write_bytes(original)
    assert plan(job, "approved-again", folder)[0] == 0

    # Withdrawn, it decides nothing, and stays on record.
    assert main([*approve, "--withdraw"]) == 0
    assert read(workspace / "approvals.json")["superseded"] == [approval]
    assert plan(job, "withdrawn", folder)[0] == 1

    # Segmenting again writes a new report: an approval of the old one does not carry over.
    assert main([*approve, "--reviewer", "Kim"]) == 0
    assert plan(job, "approved-third", folder)[0] == 0
    assert segment(job, "--confidence-threshold", "0.95") == 1
    code, found, _ = plan(job, "segmented-again", folder)
    assert code == 1 and found["policy"]["approvals_used"] == []
    # A segmentation that needs no review has nothing to approve.
    assert segment(job, "--confidence-threshold", "0") == 0
    assert main([*approve, "--reviewer", "Kim"]) == 2


def test_parts_cut_from_one_mesh_share_its_textures_when_exported(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """Each part brings a copy of the material and its images; the export writes each once."""
    config = tmp_path / "pipeline.yaml"
    config.write_text("extraction:\n  export_format: blend\n", encoding="utf-8")
    source = assets / "humanoid_a_tex.blend"
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["extract", str(source), *common, "--config", str(config)]) == 0
    workspace = tmp_path / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"schema_version": "1.0", "object": "Body",
                                  "face_count": 6, "labels": LABELS}), encoding="utf-8")
    assert main(["segment", str(source), "--job-workspace", str(workspace), "--blender", blender,
                 "--labels", str(labels), "--solver", "none", "--separate"]) == 1
    assert main(["approve", str(workspace), "--subject", "segmentation",
                 "--reviewer", "Kim", "--kind", "development"]) == 0
    plan_path = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace / "segmentation"), "--target", str(workspace),
                 "--output", str(plan_path), "--output-root", str(tmp_path)]) == 0
    assert main(["assemble", str(plan_path), *common]) == 0
    assert main(["export", str(plan_path), "--blender", blender, "--allow-unvalidated",
                 "--name", "Hero"]) == 0

    export_dir = plan_path.parent / "export"
    manifest = read(export_dir / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    # Two parts, two copies of the material, and still one file per picture.
    assert sorted(path.name for path in (export_dir / "textures").iterdir()) == [
        "T_SkinGloss.png", "T_Skin_Color.png"]
    assert len(manifest["textures"]) == 2
    for texture in manifest["textures"]:
        assert len(texture["used_by"]) == 2 and len(texture["same_content_images"]) == 1
        assert len({use["material"] for use in texture["used_by"]}) == 2
    assert len({material for part in manifest["parts"] for material in part["materials"]}) == 2
    # The export says that a person's approval, not the checks, let the parts through.
    [used] = manifest["approvals_used"]
    assert (used["subject"], used["reviewer"]) == ("segmentation", "Kim")
    assert used["approval_id"] == read(plan_path)["policy"]["approvals_used"][0]
    # It was a stand-in entered for this test, and the plan and the export both say so.
    assert used["kind"] == "development"
    assert all(approval["kind"] == "development" for entry in read(plan_path)["parts"]
               for approval in entry["approvals"])
    for record in (read(plan_path), manifest):
        assert any("development approvals" in warning for warning in record["warnings"])
    assert any("Not a production export" in warning for warning in manifest["warnings"])
