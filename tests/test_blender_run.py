"""`modularcharacter run`: the stages in one command, stopping where a person is needed."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
import test_blender_segmentation as segmentation
from test_running import gone_pid, left_marker

pytestmark = pytest.mark.blender
# The one-mesh character of the segmentation tests, and their stand-in for the model.
character = segmentation.character
sam2_stand_in = segmentation.sam2_stand_in
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
RULES = "extraction:\n  category_rules:\n    - {match: body, category: body, applies_to: object}\n"


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def run(root: Path, blender: str, *sources: Path, config: str = RULES,
        more: tuple[str, ...] = ()) -> tuple[int, dict]:
    settings = root / "pipeline.yaml"
    settings.write_text(config, encoding="utf-8")
    code = main(["run", *map(str, sources), "--output-root", str(root), "--blender", blender,
                 "--config", str(settings), *more])
    path = max((root / "runs").glob("*/run-report.json"), key=lambda found: found.stat().st_mtime)
    report = read(path)
    schema = read(SCHEMAS / "run-report.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    return code, report


def pictures_for_review(root: Path, report: dict, names: set[str]) -> None:
    """The stop names pictures of what is to be reviewed, or says none could be drawn."""
    hint = report["next_steps"][-1]
    folder = root / "runs" / report["run_id"] / "review"
    if "could not be drawn" in hint:        # a Blender without a display driver
        assert not list(folder.glob("*.png"))
        return
    assert str(folder) in hint
    listed = {Path(output["path"]).name for output in report["stages"][3]["outputs"]}
    for name in names:
        assert f"{name}.png" in hint and f"{name}.png" in listed
        assert (folder / f"{name}.png").stat().st_size > 0
        assert {f"{name}_{view}.png" for view in ("front", "side", "back")} <= {
            path.name for path in folder.iterdir()}


def statuses(report: dict) -> dict[str, str]:
    return {entry["stage"]: entry["status"] for entry in report["stages"]}


def test_a_sound_asset_goes_from_file_to_export(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    source = assets / "humanoid_a.fbx"
    code, report = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert code == 0 and report["status"] == "completed" and report["stopped_at"] is None
    assert statuses(report) == {**dict.fromkeys(
        ("extract", "plan", "assemble", "validate", "export"), "passed"), "materials": "skipped", "segment": "skipped"}
    assert report["material_refinement"] is None
    assert report["segmentation_labels"] is None
    assert report["inputs"] == [{"file_name": "humanoid_a.fbx",
                                 "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]
    assert report["policy"] == {"require_pose_profile": True, "require_validated": True,
                                "approvals_used": [], "validation_approvals": []}
    assert report["next_steps"] == []
    # What Blender printed in each stage that started it, as it lies there.
    logs = {entry["stage"]: entry["logs"] for entry in report["stages"]}
    assert all(logs[stage] for stage in ("extract", "assemble", "validate", "export"))
    assert logs["materials"] == logs["segment"] == logs["plan"] == []
    for log in (log for found in logs.values() for log in found):
        assert hashlib.sha256((tmp_path / log["path"]).read_bytes()).hexdigest() == log["sha256"]
    # How it was given, so that `resume` can give it again. Paths of this machine:
    # they are in the report and in nothing that is exported with the character.
    assert report["schema_version"] == "1.10"
    assert report["invocation"] == {
        "inputs": [str(source.resolve())], "name": "Hero", "mode": None,
        "segmentation": None, "refine_material": [], "anchors": None, "parts": [],
        "config": {"path": str((tmp_path / "pipeline.yaml").resolve()),
                   "sha256": hashlib.sha256(
                       (tmp_path / "pipeline.yaml").read_bytes()).hexdigest()},
        "output_root": str(tmp_path.resolve()), "blender": os.path.abspath(blender)}
    exported = (tmp_path / report["plan"]).parent.joinpath("export", "export.json").read_text(
        encoding="utf-8")
    place = source.resolve().parent
    for spelled in (str(place), place.as_posix(), json.dumps(str(place))[1:-1]):
        assert spelled not in exported
    assert not (tmp_path / "runs" / report["run_id"] / "running.json").exists()
    # Every file a stage names is there and is the file it hashed.
    for entry in report["stages"]:
        if entry["status"] == "skipped":
            continue
        assert entry["outputs"] and entry["seconds"] >= 0
        for output in entry["outputs"]:
            written = tmp_path / output["path"]
            assert written.is_file() and output["sha256"]
            if output["path"] != report["plan"]:       # later stages write to the plan again
                assert hashlib.sha256(written.read_bytes()).hexdigest() == output["sha256"]
    plan = read(tmp_path / report["plan"])
    assert plan["status"] == "validated" and plan["export"]["validated"]
    assert (tmp_path / report["plan"]).parent.joinpath("export", "SK_Hero.fbx").is_file()
    assert "Run " + report["run_id"] + ": completed." in capsys.readouterr().out
    # The same inputs are the same run: running again replaces the report.
    code, again = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert code == 0 and again["run_id"] == report["run_id"]
    # What was extracted and is unchanged is not extracted again.
    assert "not extracted again" in again["stages"][1]["findings"][0]
    assert again["stages"][1]["outputs"] == report["stages"][1]["outputs"]
    # A part changed by hand is: the workspace is no longer what extraction left.
    workspace = tmp_path / report["workspaces"][0]
    part = next((workspace / "parts").glob("*.json"))
    part.write_text(part.read_text(encoding="utf-8") + " ", encoding="utf-8")
    code, third = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert code == 0 and "not extracted again" not in third["stages"][1]["findings"][0]


def test_parts_that_cross_stop_at_validation_and_nothing_is_exported(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    code, report = run(tmp_path, blender, assets / "humanoid_a.fbx",
                       assets / "humanoid_a_shifted.fbx")
    assert code == 1 and report["status"] == "needs_review"
    assert report["stopped_at"] == "validate"
    assert statuses(report) == {"materials": "skipped", "extract": "passed",
                                "segment": "skipped", "plan": "passed",
                                "assemble": "passed", "validate": "needs_review",
                                "export": "not_run"}
    stopped = report["stages"][5]
    assert any(finding.startswith("intersections:") for finding in stopped["findings"])
    assert any(output["path"].endswith("review/intersections.blend")
               for output in stopped["outputs"])
    assert "--subject validation --check <check>" in report["next_steps"][1]
    assert "(intersections;" in report["next_steps"][1]
    folder = (tmp_path / report["plan"]).parent
    assert not folder.joinpath("export").exists()
    assert len(report["workspaces"]) == 2
    assert "categories did not pass and cannot be approved" in report["next_steps"][2]

BAND = ("extraction:\n  category_rules:\n"
        "    - {match: body, category: body, applies_to: object}\n"
        "    - {match: band, category: clothing, applies_to: object}\n"
        "pose:\n  accept_converted: true\n")


def test_a_reviewed_check_a_person_approved_lets_the_run_go_on(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    # Lowering the arms brought the band into a face of the body it did not cross.
    source = assets / "humanoid_t_band.fbx"
    code, report = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and report["stopped_at"] == "plan"        # the converted pose first
    assert main(["approve", str(tmp_path / report["workspaces"][0]), "--subject", "pose",
                 "--reviewer", "Kim", "--kind", "development"]) == 0
    code, report = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and report["stopped_at"] == "validate"
    assert "(intersections, pose_deformation;" in report["next_steps"][1]
    assert len(report["next_steps"]) == 4
    folder = (tmp_path / report["plan"]).parent
    # The page for the person who decides: where it stopped, each check with the
    # command that approves it, and the pictures when this Blender can draw.
    run_dir = tmp_path / "runs" / report["run_id"]
    page = (run_dir / "review.html").read_text(encoding="utf-8")
    assert "검증 단계에서 멈췄습니다" in page
    for check in ("intersections", "pose_deformation"):
        assert f"--subject validation --check {check}" in page
    drawn = sorted(path.name for path in (run_dir / "review" / "validation").glob("*.png"))
    if "could not be drawn" in report["next_steps"][3]:
        assert not drawn
    else:
        for name in ("assembled.png", "intersections.png", "intersections_detail.png",
                     "pose_deformation.png"):
            assert name in drawn and f"review/validation/{name}" in page
        assert "intersections_front.png" in drawn and "intersections_front.png" not in page
        # They are pictures of this assembly, so an approval may name them.
        of = read(run_dir / "review" / "validation" / "pictures.json")
        assert set(of.values()) == {read(folder / "assembly-plan.json")["output"]["sha256"]}
    assembled = read(folder / "assembly-plan.json")["output"]["sha256"]

    # A person lets the crossing pass; the same run then goes on to the export.
    assert main(["approve", str(folder), "--subject", "validation", "--check", "intersections",
                 "--reviewer", "Kim", "--kind", "development"]) == 0
    # One of two checks is not enough, and a tear is not approved unseen.
    code, again = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and "(pose_deformation;" in again["next_steps"][1]
    tear = ["approve", str(folder), "--subject", "validation", "--check", "pose_deformation",
            "--reviewer", "Kim", "--kind", "development"]
    assert main(tear) == 2
    picture = run_dir / "review" / "validation" / "pose_deformation.png"
    if not picture.is_file():       # a Blender that cannot draw: a picture of one's own
        picture = tmp_path / "pose_deformation.png"
        picture.write_bytes(b"what the reviewer looked at")
    assert main([*tear, "--reviewed", str(picture)]) == 0
    approvals = read(folder / "validation-approvals.json")["approvals"]
    code, again = run(tmp_path, blender, source, config=BAND)
    assert code == 0 and again["status"] == "completed"
    assert again["policy"]["validation_approvals"] == [
        approval["approval_id"] for approval in approvals]
    assert [approval["check"] for approval in approvals] == ["intersections", "pose_deformation"]
    assert approvals[1]["reviewed"][0]["name"] == "pose_deformation.png"
    assert statuses(again)["validate"] == "passed" and statuses(again)["export"] == "passed"
    assert any("accepted on a person's approval: intersections" in finding
               and "pose_deformation" in finding for finding in again["stages"][5]["findings"])
    manifest = read(folder / "export" / "export.json")
    assert manifest["validated"] is False
    assert [entry["check"] for entry in manifest["validation_approvals"]] == [
        "intersections", "pose_deformation"]
    assert any("development approvals" in warning and "Not a production export" in warning
               for warning in manifest["warnings"])
    page = (run_dir / "review.html").read_text(encoding="utf-8")
    assert "모든 단계가 끝났습니다" in page and "기대고 있는 승인" in page
    assert all(approval["approval_id"] in page for approval in approvals)
    assert "--subject validation --check" not in page
    # The assembly the approval is of was kept, not made anew.
    assert read(folder / "assembly-plan.json")["output"]["sha256"] == assembled
    assert any("not assembled again" in finding for finding in again["stages"][4]["findings"])
    # Without the approval the same run stops where it did.
    assert main(["approve", str(folder), "--subject", "validation", "--check", "intersections",
                 "--withdraw"]) == 0
    code, third = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and third["stopped_at"] == "validate"
    assert third["policy"]["validation_approvals"] == []


def test_a_program_lists_what_waits_in_a_run_and_records_the_decisions(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`reviews` and `decide` on what a run really left, from the gate to the export."""
    source = assets / "humanoid_t_band.fbx"

    def waiting(run_dir: Path) -> tuple[int, dict]:
        capsys.readouterr()
        code = main(["reviews", str(run_dir)])
        return code, json.loads(capsys.readouterr().out)

    def decide(run_dir: Path, request: dict, decision: str, *more: str) -> tuple[int, dict]:
        capsys.readouterr()
        code = main(["decide", str(run_dir), request["request_id"], "--decision", decision,
                     "--reviewer", "Kim", "--kind", "development", *more])
        return code, json.loads(capsys.readouterr().out)

    code, report = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and report["stopped_at"] == "plan"
    run_dir = tmp_path / "runs" / report["run_id"]
    # At the gate one thing waits: the converted pose, with the files it is about.
    code, listing = waiting(run_dir)
    assert code == 1 and listing["state"] == "review_required" and listing["stale"] is None
    [pose] = listing["requests"]
    assert (pose["subject"], pose["state"], pose["approvable"]) == (
        "pose", "review_required", True)
    assert pose["files"] and pose["findings"]
    for picture in pose["pictures"]:
        assert Path(picture["path"] if isinstance(picture, dict) else picture).is_file()
    code, answer = decide(run_dir, pose, "approve")
    assert code == 0 and answer["decision"] == "approved"
    assert listing["resume_command"] == f'modularcharacter resume "{run_dir}"'
    assert answer["next"] == f"Run again with the same inputs: {listing['resume_command']}"

    # `resume` gives the run again from its report, and stops where `run` would.
    capsys.readouterr()
    assert main(["resume", str(run_dir)]) == 1
    assert "stopped at validate" in capsys.readouterr().out
    resumed = read(run_dir / "run-report.json")
    assert resumed["run_id"] == report["run_id"] and resumed["stopped_at"] == "validate"
    assert resumed["invocation"] == report["invocation"]
    assert "not extracted again" in resumed["stages"][1]["findings"][0]
    report = resumed
    code, listing = waiting(run_dir)
    assert code == 1 and listing["state"] == "review_required"
    by_check = {entry["check"]: entry for entry in listing["requests"]}
    assert set(by_check) == {None, "intersections", "pose_deformation"}
    # The approval the plan rests on is the request that was answered.
    assert by_check[None]["request_id"] == pose["request_id"]
    assert by_check[None]["state"] == "approved"
    crossing, tear = by_check["intersections"], by_check["pose_deformation"]
    assert not crossing["pictures_required"] and tear["pictures_required"]
    assert [Path(entry["path"] if isinstance(entry, dict) else entry).name
            for entry in crossing["review_files"]] == ["intersections.blend"]
    drawn = (run_dir / "review" / "validation" / "pose_deformation.png").is_file()
    assert bool(tear["pictures"]) == drawn

    # A "no" says why, is recorded, approves nothing, and the run stops where it did.
    assert decide(run_dir, crossing, "reject")[0] == 2
    code, answer = decide(run_dir, crossing, "reject", "--comment", "The band cuts the arm.")
    assert code == 0 and answer["run_state"] == "rejected"
    folder = (tmp_path / report["plan"]).parent
    assert not (folder / "validation-approvals.json").exists()
    decisions = read(folder / "review-decisions.json")
    assert [entry["decision"] for entry in decisions["decisions"]] == ["rejected"]
    code, again = run(tmp_path, blender, source, config=BAND)
    assert code == 1 and again["stopped_at"] == "validate"
    code, listing = waiting(run_dir)
    assert listing["state"] == "rejected"
    # Nothing changed in what there is to review, so the requests are the same ones.
    assert {entry["request_id"] for entry in listing["requests"]} == {
        entry["request_id"] for entry in by_check.values()}

    # A tear is not approved unseen; with both approved the run goes on to the export.
    assert decide(run_dir, tear, "approve")[0] == 2
    picture = run_dir / "review" / "validation" / "pose_deformation.png"
    if not drawn:                   # a Blender that cannot draw: a picture of one's own
        picture = tmp_path / "pose_deformation.png"
        picture.write_bytes(b"what the reviewer looked at")
    assert decide(run_dir, tear, "approve", "--reviewed", str(picture))[0] == 0
    code, answer = decide(run_dir, crossing, "approve", "--comment", "Looked again.")
    assert code == 0 and answer["run_state"] == "approved"
    # With an input that changed it would be another run, and `resume` refuses.
    kept = source.read_bytes()
    changed = tmp_path / "changed.fbx"
    report_path = run_dir / "run-report.json"
    recorded = report_path.read_text(encoding="utf-8")
    changed.write_bytes(kept + b" ")
    report_path.write_text(json.dumps({**read(report_path), "invocation": {
        **read(report_path)["invocation"], "inputs": [str(changed)]}}), encoding="utf-8")
    capsys.readouterr()
    assert main(["resume", str(run_dir)]) == 2
    assert "not the file this run was given" in capsys.readouterr().err
    report_path.write_text(recorded, encoding="utf-8")
    # From the report as it is, it goes on to the export: nothing but `run` again.
    assert main(["resume", str(run_dir)]) == 0
    done = read(report_path)
    assert done["status"] == "completed" and statuses(done)["export"] == "passed"
    assert len(done["policy"]["validation_approvals"]) == 2
    code, listing = waiting(run_dir)
    assert code == 0 and listing["state"] == "completed"
    crossing = next(entry for entry in listing["requests"]
                    if entry["check"] == "intersections")
    assert [entry["decision"] for entry in crossing["history"]] == ["rejected", "approved"]
    # A request that is not there is refused, and writes nothing.
    code, answer = decide(run_dir, {"request_id": "review-0000000000000000"}, "approve")
    assert code == 1 and answer["reason"] == "stale_request"


def test_a_run_that_is_going_is_not_started_a_second_time(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = assets / "humanoid_a.fbx"
    code, report = run(tmp_path, blender, source)
    assert code == 0
    run_dir = tmp_path / "runs" / report["run_id"]
    before = (run_dir / "run-report.json").read_bytes()
    plan = (tmp_path / report["plan"]).read_bytes()
    # As if another process were at it: a marker of a process that lives.
    marker = left_marker(run_dir, os.getpid(), run_id=report["run_id"], stage="assemble")
    capsys.readouterr()
    settings = ["--output-root", str(tmp_path), "--blender", blender,
                "--config", str(tmp_path / "pipeline.yaml")]
    for command in (["run", str(source), *settings], ["resume", str(run_dir)]):
        assert main(command) == 1
        said = capsys.readouterr()
        assert "This run is going" in said.err and str(marker) in said.err
    assert (run_dir / "run-report.json").read_bytes() == before
    assert (tmp_path / report["plan"]).read_bytes() == plan and marker.is_file()
    assert main(["reviews", str(run_dir)]) == 1
    listing = json.loads(capsys.readouterr().out)
    assert listing["state"] == "running" and listing["running"]["stage"] == "assemble"
    # A marker whose process is gone was left by an interrupted run, and is replaced.
    left_marker(run_dir, gone_pid(), run_id=report["run_id"], stage="assemble")
    assert main(["reviews", str(run_dir)]) == 1
    assert json.loads(capsys.readouterr().out)["state"] == "interrupted"
    assert main(["resume", str(run_dir)]) == 0
    assert "without finishing" in capsys.readouterr().err
    assert not marker.exists()
    assert main(["reviews", str(run_dir)]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "completed"


def test_a_pose_that_needs_review_stops_at_the_gate_until_a_person_approves_it(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_t.fbx"       # converted to A-pose, which nobody has accepted
    code, report = run(tmp_path, blender, source)
    assert code == 1 and report["status"] == "needs_review" and report["stopped_at"] == "plan"
    assert statuses(report)["assemble"] == "not_run"
    assert any("pose_not_validated" in finding for finding in report["stages"][3]["findings"])
    assert "--subject pose" in report["next_steps"][0]
    # The asset as it was given and as it was converted, to compare.
    pictures_for_review(tmp_path, report, {"pose_source", "pose_converted"})
    [workspace] = report["workspaces"]
    assert main(["approve", str(tmp_path / workspace), "--subject", "pose",
                 "--reviewer", "Kim"]) == 0
    code, again = run(tmp_path, blender, source)
    assert again["run_id"] == report["run_id"]
    assert "not extracted again" in again["stages"][1]["findings"][0]
    assert statuses(again)["plan"] == "passed" and len(again["policy"]["approvals_used"]) == 1
    assert any("approval" in finding for finding in again["stages"][3]["findings"])


def test_the_run_does_not_take_the_shortcuts_a_configuration_offers(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    relaxed = (RULES + "compatibility:\n  require_pose_profile: false\n"
               "export:\n  require_validated: false\n")
    code, report = run(tmp_path, blender, assets / "humanoid_t.fbx", config=relaxed)
    assert code == 1 and report["stopped_at"] == "plan"
    assert report["policy"]["require_pose_profile"] and report["policy"]["require_validated"]


def test_a_rig_the_gate_rejects_fails_and_a_missing_file_is_bad_input(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    code, report = run(tmp_path, blender, assets / "humanoid_a.fbx", assets / "fixture.fbx")
    assert code == 1 and report["status"] == "failed" and report["stopped_at"] == "plan"
    # Nothing here is a matter of review: no approval is offered, only what the parts lack.
    skeleton, category, anchor = report["next_steps"]
    assert "cannot be combined" in skeleton and "category" in category and "--anchors FILE" in anchor
    assert not any("approve" in hint for hint in report["next_steps"])
    assert main(["run", str(tmp_path / "nothing.fbx"), "--output-root", str(tmp_path / "other"),
                 "--blender", blender]) == 2
    assert "not found" in capsys.readouterr().err
    assert not (tmp_path / "other" / "runs").exists()


def test_a_run_uses_only_the_parts_chosen_and_says_which_there_are(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    sources = (assets / "humanoid_a.fbx", assets / "fixture.fbx")
    code, report = run(tmp_path, blender, *sources)
    assert code == 1 and report["chosen_parts"] is None
    plan = read(tmp_path / report["plan"])
    findings = report["stages"][3]["findings"]
    for source in sources:
        assert any(line.startswith(f"Parts of {source.name}: part-") for line in findings)
    # The rejection says which bones differ, and the next step names the parts that fit.
    [difference] = {json.dumps(entry["skeleton_difference"]) for entry in plan["parts"]
                    if "skeleton_structure_mismatch" in entry["reason_codes"]}
    assert json.loads(difference)["missing"]
    assert any("Deform bones: missing" in line for line in findings)
    own = [entry["part_id"] for entry in plan["parts"]
           if entry["source_asset_id"] == report["workspaces"][0]]
    assert own and all(f"--part {part}" in report["next_steps"][0] for part in own)

    chosen = tuple(word for part in own for word in ("--part", part))
    code, fewer = run(tmp_path, blender, *sources, more=chosen)
    assert code == 0 and fewer["status"] == "completed"
    assert fewer["run_id"] != report["run_id"] and fewer["chosen_parts"] == sorted(own)
    assert [entry["part_id"] for entry in read(tmp_path / fewer["plan"])["parts"]] == sorted(own)
    assert any("chosen with --part" in line for line in fewer["stages"][3]["findings"])
    capsys.readouterr()
    assert main(["resume", str(tmp_path / "runs" / fewer["run_id"])]) == 0

    code, unknown = run(tmp_path, blender, *sources, more=("--part", "part-nowhere"))
    assert code == 1 and unknown["status"] == "failed" and unknown["stopped_at"] == "plan"
    [said] = unknown["stages"][3]["findings"]
    assert "part-nowhere" in said and all(part in said for part in own)
    assert "--part" in unknown["next_steps"][0]


def test_a_mesh_of_body_and_clothing_is_divided_and_stops_for_its_review(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_a.fbx"
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps({"schema_version": "1.0", "object": "Body", "face_count": 6,
                                  "labels": ["clothing"] * 3 + ["body"] * 3}), encoding="utf-8")
    blend = "extraction:\n  export_format: blend\n"
    more = ("--segment-labels", str(labels))
    code, report = run(tmp_path, blender, source, config=blend, more=more)
    # A box cut along its edges: the segmentation needs review, and the gate holds it.
    assert code == 1 and report["status"] == "needs_review" and report["stopped_at"] == "plan"
    assert statuses(report) == {"materials": "skipped", "extract": "passed",
                                "segment": "needs_review",
                                "plan": "needs_review", "assemble": "not_run",
                                "validate": "not_run", "export": "not_run"}
    assert report["segmentation_labels"]["kind"] == "labels"
    assert report["segmentation_labels"]["sha256"] == hashlib.sha256(
        labels.read_bytes()).hexdigest()
    segmented = report["stages"][2]
    assert len(segmented["outputs"]) == 5 and "low_confidence" in segmented["findings"][-1]
    assert "--subject segmentation" in report["next_steps"][0]
    pictures_for_review(tmp_path, report, {"segmentation_body", "segmentation_clothing"})

    [workspace] = report["workspaces"]
    # The pictures the run drew are named as what was looked at, where it could draw them.
    review = tmp_path / "runs" / report["run_id"] / "review"
    pictures = sorted(review.glob("segmentation_body.png")) + sorted(
        review.glob("segmentation_clothing.png"))
    assert main(["approve", str(tmp_path / workspace), "--subject", "segmentation",
                 "--reviewer", "Kim", *(["--reviewed", *map(str, pictures)] if pictures else [])
                 ]) == 0
    [approval] = json.loads((tmp_path / workspace / "approvals.json").read_text(
        encoding="utf-8"))["approvals"]
    assert approval["kind"] == "human"
    assert [picture["name"] for picture in approval["reviewed"]] == [p.name for p in pictures]
    for picture, path in zip(approval["reviewed"], pictures, strict=True):
        assert picture["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert picture["of"] in approval["files"].values()    # drawn of an approved part file
    code, again = run(tmp_path, blender, source, config=blend, more=more)
    assert again["run_id"] == report["run_id"]
    # Neither extracted nor segmented again, so the approval is of the files that are there.
    assert "not extracted again" in again["stages"][1]["findings"][0]
    assert "not segmented again" in again["stages"][2]["findings"][0]
    assert again["stages"][2]["outputs"] == segmented["outputs"]
    assert statuses(again)["plan"] == "passed" and statuses(again)["assemble"] == "passed"
    assert len(again["policy"]["approvals_used"]) == 1
    # The halves of the box are open where they were cut: validation asks a person.
    assert again["stopped_at"] == "validate" and statuses(again)["export"] == "not_run"

    # Other labels are another run and another segmentation; the approval does not carry over.
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"schema_version": "1.0", "object": "Body", "face_count": 6,
                                 "labels": ["clothing"] * 2 + ["body"] * 4}), encoding="utf-8")
    settings = tmp_path / "pipeline.yaml"
    assert main(["run", str(source), "--output-root", str(tmp_path), "--blender", blender,
                 "--config", str(settings), "--segment-labels", str(other)]) == 1
    reports = [read(path) for path in (tmp_path / "runs").glob("*/run-report.json")]
    assert len(reports) == 2
    [changed] = [found for found in reports if found["run_id"] != report["run_id"]]
    assert changed["stopped_at"] == "plan" and changed["policy"]["approvals_used"] == []
    assert "not segmented again" not in changed["stages"][2]["findings"][0]


def test_segmentation_in_a_run_takes_one_input_and_an_existing_label_file(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    labels = tmp_path / "labels.json"
    labels.write_text("{}", encoding="utf-8")
    common = ["--output-root", str(tmp_path / "out"), "--blender", blender]
    assert main(["run", str(assets / "humanoid_a.fbx"), str(assets / "humanoid_a_shifted.fbx"),
                 "--segment-labels", str(labels), *common]) == 2
    assert "one input" in capsys.readouterr().err
    assert main(["run", str(assets / "humanoid_a.fbx"),
                 "--segment-shell-labels", str(tmp_path / "none.json"), *common]) == 2
    assert not (tmp_path / "out").exists()
    # A label file `segment` cannot use fails the stage, and the report says why.
    assert main(["run", str(assets / "humanoid_a.fbx"), "--segment-labels", str(labels),
                 *common]) == 1
    [path] = (tmp_path / "out" / "runs").glob("*/run-report.json")
    report = read(path)
    assert report["status"] == "failed" and report["stopped_at"] == "segment"
    assert report["stages"][2]["findings"]


def test_words_for_local_models_label_shells_and_leave_the_rest_to_a_person(
    blender: str, character: Path, tmp_path: Path, monkeypatch
) -> None:
    """The model is a stand-in that paints from the true labels; see test_sam2_local.py."""
    from modularcharacter import segment_cli
    painted = sam2_stand_in(blender, character)
    hidden: list[str] = []

    def run_sam2(python, script, job, *rest, **more):
        found = painted(python, script, job, *rest, **more)
        for label in hidden:          # as if the model had found nothing of that kind
            for mask in Path(job["output_dir"]).glob(f"*_{label}.png"):
                mask.unlink()
            found["masks"] = [mask for mask in found["masks"]
                              if not mask["file"].endswith(f"_{label}.png")]
        return found

    monkeypatch.setattr(segment_cli.sam2, "run_sam2", run_sam2)
    checkpoint, python = tmp_path / "sam2.1_hiera_tiny.pt", tmp_path / "python"
    checkpoint.write_bytes(b"not")
    python.write_bytes(b"")
    detector = tmp_path / "detector"
    detector.mkdir()
    (detector / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("SAM2_PYTHON", str(python))
    monkeypatch.setenv("SAM2_CHECKPOINT", str(checkpoint))
    monkeypatch.setenv("GROUNDING_DINO_MODEL", str(detector))
    blend = "extraction:\n  export_format: blend\n"

    def words(name: str, other: str) -> Path:
        path = tmp_path / name
        path.write_text(json.dumps({"clothing": ["sleeve", other], "body": ["skin"]}),
                        encoding="utf-8")
        return path

    # Every shell found: the parts go on to the gate like any others.
    root = tmp_path / "all"
    root.mkdir()
    given = words("all.json", "glove")
    code, report = run(root, blender, character, config=blend,
                       more=("--segment-words", str(given)))
    assert report["segmentation_labels"] == {
        "kind": "words", "file_name": "all.json",
        "sha256": hashlib.sha256(given.read_bytes()).hexdigest()}
    assert statuses(report)["segment"] == "passed" and report["stopped_at"] == "plan"
    assert "The masks decided 2 of 2 shells" in report["stages"][2]["findings"][-1]
    code, again = run(root, blender, character, config=blend,
                      more=("--segment-words", str(given)))
    assert "not segmented again" in again["stages"][2]["findings"][0]

    # A shell the model found nothing on has no label, and nobody plans a part of unknown.
    hidden.append("accessory")
    root = tmp_path / "some"
    root.mkdir()
    code, report = run(root, blender, character, config=blend,
                       more=("--segment-words", str(words("some.json", "boot"))))
    assert code == 1 and report["status"] == "needs_review"
    assert report["stopped_at"] == "segment" and statuses(report)["plan"] == "not_run"
    assert "The masks decided 1 of 2 shells" in report["stages"][2]["findings"][-1]
    voted = root / report["workspaces"][0] / "segmentation" / "shell-labels-voted.json"
    # The run leaves what a person needs to name the rest: the labels so far, to fill
    # in, outside the workspace, and a picture of every shell.
    run_dir = root / "runs" / report["run_id"]
    todo = run_dir / "shell-labels-to-complete.json"
    assert read(todo) == read(voted)
    assert report["stages"][2]["outputs"][-1]["path"].endswith("shell-labels-to-complete.json")
    [open_shell] = [number for number, label in read(todo)["shells"].items()
                    if label == "unknown"]
    hint = report["next_steps"][0]
    assert f"1 shells have no label: {open_shell}." in hint
    assert f"--segment-shell-labels {todo}" in hint
    [pictures] = run_dir.glob("shells/*/segmentation/shells")
    assert str(pictures) in hint and (pictures / f"shell_{int(open_shell):03d}.png").is_file()
    # The listing did not touch the segmentation in the workspace.
    assert voted.is_file() and (voted.parent / "segmentation-report.json").is_file()

    # A person fills it in. Stopping again at the same place keeps what they wrote.
    todo.write_text(json.dumps(read(todo)).replace('"unknown"', '"accessory"'),
                    encoding="utf-8")
    code, again = run(root, blender, character, config=blend,
                      more=("--segment-words", str(tmp_path / "some.json")))
    assert again["stopped_at"] == "segment" and "unknown" not in todo.read_text("utf-8")
    code, done = run(root, blender, character, config=blend,
                     more=("--segment-shell-labels", str(todo)))
    assert statuses(done)["segment"] in ("passed", "needs_review")
    assert done["stopped_at"] == "plan"


def test_words_without_a_model_fail_the_stage_and_say_what_is_missing(
    blender: str, assets: Path, tmp_path: Path, monkeypatch
) -> None:
    for variable in ("SAM2_PYTHON", "SAM2_CHECKPOINT", "GROUNDING_DINO_MODEL"):
        monkeypatch.delenv(variable, raising=False)
    words = tmp_path / "words.json"
    words.write_text(json.dumps({"clothing": ["sleeve"], "body": ["skin"]}), encoding="utf-8")
    code, report = run(tmp_path, blender, assets / "humanoid_a.fbx",
                       more=("--segment-words", str(words)))
    assert code == 1 and report["status"] == "failed" and report["stopped_at"] == "segment"
    assert "SAM 2 needs" in report["stages"][2]["findings"][0]


def test_named_materials_are_refined_before_extraction(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_a_tex.blend"
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    asked = ("--refine-material", "Skin=worn_leather")
    code, report = run(tmp_path, blender, source, more=asked)
    assert code == 0 and report["status"] == "completed", report["stages"]
    assert statuses(report)["materials"] == "passed"
    assert report["material_refinement"] == [{"material": "Skin", "profile_id": "worn_leather"}]
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    refined = report["stages"][0]["outputs"][-1]
    assert refined["path"] == f"asset-{before[:16]}/materials/refined.blend"
    assert report["stages"][0]["findings"][0].startswith("Skin: worn_leather, ")
    # The stages after it work on the refined copy, which is an asset of its own.
    assert report["workspaces"] == ["asset-" + refined["sha256"][:16]]
    manifest = read(tmp_path / report["workspaces"][0] / "manifest.json")
    assert manifest["source"]["sha256"] == refined["sha256"]
    # The same run again refines nothing anew, so the asset and its parts stay.
    code, again = run(tmp_path, blender, source, more=asked)
    assert code == 0 and again["run_id"] == report["run_id"]
    assert "not refined again" in again["stages"][0]["findings"][0]
    assert again["workspaces"] == report["workspaces"]
    assert "not extracted again" in again["stages"][1]["findings"][0]
    # Without the refinement it is another run, on the source itself.
    code, plain = run(tmp_path, blender, source)
    assert plain["run_id"] != report["run_id"]
    assert plain["workspaces"] == [f"asset-{before[:16]}"]


def test_a_material_the_asset_does_not_have_fails_the_materials_stage(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    code, report = run(tmp_path, blender, assets / "humanoid_a_tex.blend",
                       more=("--refine-material", "Nothing=worn_leather"))
    assert code == 1 and report["status"] == "failed" and report["stopped_at"] == "materials"
    assert "Skin" in " ".join(report["stages"][0]["findings"])   # the names it has
    assert statuses(report)["extract"] == "not_run" and report["workspaces"] == []


def test_refinement_takes_one_input_and_a_known_profile(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    source = str(assets / "humanoid_a_tex.blend")
    base = ["run", source, "--output-root", str(tmp_path), "--blender", blender]
    assert main(["run", source, *base[1:], "--refine-material", "Skin=worn_leather"]) == 2
    assert "takes one input" in capsys.readouterr().err
    assert main([*base, "--refine-material", "Skin=no_such_profile"]) == 2
    assert "no_such_profile" in capsys.readouterr().err
    assert main([*base, "--refine-material", "Skin"]) == 2
    assert "NAME=PROFILE" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


# --- stop: a run asked to end before its next stage ----------------------------------------

def test_a_run_stopped_between_stages_is_cancelled_and_resume_completes_it(
    blender: str, assets: Path, tmp_path: Path, capsys, monkeypatch
) -> None:
    """A real run in this process. A person asks it to stop while Blender extracts
    (the `stop` command itself, given as the stage is about to return); the stage
    finishes, nothing after it is begun, and `resume` then takes it to the export."""
    from modularcharacter import run_cli

    real, asked = run_cli.extract_stage, []

    def extract(sources, config, state):
        done = real(sources, config, state)
        if not asked:
            asked.append(main(["stop", str(state["run_dir"]), "--by", "Kim",
                               "--note", "wrong name"]))
        return done

    monkeypatch.setattr(run_cli, "extract_stage", extract)
    source = assets / "humanoid_a.fbx"
    code, report = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert asked == [0]
    assert code == 1 and (report["status"], report["stopped_at"]) == ("cancelled", "plan")
    assert statuses(report) == {
        "materials": "skipped", "extract": "passed", "segment": "skipped",
        **dict.fromkeys(("plan", "assemble", "validate", "export"), "not_run")}
    assert report["stop_request"]["requested_by"] == "Kim"
    assert report["stop_request"]["note"] == "wrong name" and report["stop_request"]["honoured"]
    # Extraction is whole; nothing was planned, assembled or exported.
    assert report["plan"] is None and len(report["workspaces"]) == 1
    workspace = tmp_path / report["workspaces"][0]
    assert read(workspace / "manifest.json")["stages"]["extraction"]["status"] == "completed"
    assert not list(tmp_path.rglob("assembly-plan.json")) and not list(tmp_path.rglob("*.fbx"))
    run_dir = tmp_path / "runs" / report["run_id"]
    assert not (run_dir / "running.json").exists()
    assert not (run_dir / "stop-request.json").exists()
    said = capsys.readouterr().out
    assert f"Run {report['run_id']}: cancelled, stopped at plan." in said
    assert main(["reviews", str(run_dir)]) == 1
    listing = json.loads(capsys.readouterr().out)
    assert listing["state"] == "cancelled" and listing["requests"] == []
    # Asked again now, there is no run to stop.
    assert main(["stop", str(run_dir), "--by", "Kim"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "not_running"
    # `resume` is the same run again and completes it; what was extracted is kept.
    assert main(["resume", str(run_dir)]) == 0
    again = read(run_dir / "run-report.json")
    assert again["run_id"] == report["run_id"] and again["status"] == "completed"
    assert again["stop_request"] is None
    assert "not extracted again" in again["stages"][1]["findings"][0]
    assert (tmp_path / again["plan"]).parent.joinpath("export", "SK_Hero.fbx").is_file()


def test_a_run_in_another_process_is_asked_to_stop_and_ends_cancelled(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """Two real processes: `run` as a command, and `stop` given from here once its
    marker names a stage. Which stage it is at when the request arrives is not
    fixed, so the test holds for any: the run ends by itself, `cancelled`, before a
    stage it did not begin, with its marker and the request gone."""
    import subprocess
    import sys
    import time

    settings = tmp_path / "pipeline.yaml"
    settings.write_text(RULES, encoding="utf-8")        # the run would complete if left alone
    command = [sys.executable, "-m", "modularcharacter", "run", str(assets / "humanoid_a.fbx"),
               "--name", "Hero", "--output-root", str(tmp_path), "--blender", blender,
               "--config", str(settings), "--json"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, encoding="utf-8")
    try:
        marker, waited = None, time.monotonic()
        while marker is None and time.monotonic() - waited < 120:
            for path in (tmp_path / "runs").glob("*/running.json"):
                try:
                    if read(path).get("stage") == "extract":
                        marker = path
                except (OSError, ValueError):
                    pass                         # being rewritten at this moment
            time.sleep(0.05)
        assert marker is not None, "the run named no stage within two minutes"
        assert main(["stop", str(marker.parent), "--by", "Kim"]) == 0
        out, _ = process.communicate(timeout=600)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(30)
    result = json.loads(out)
    assert process.returncode == 1 and result["status"] == "cancelled"
    assert result["stopped_at"] in ("plan", "assemble", "validate", "export")
    report = read(Path(result["report"]))
    assert report["stop_request"]["requested_by"] == "Kim" and report["stop_request"]["honoured"]
    done = [entry["stage"] for entry in report["stages"] if entry["status"] == "passed"]
    assert done and "export" not in done
    assert statuses(report)[result["stopped_at"]] == "not_run"
    assert sorted(entry.name for entry in marker.parent.iterdir() if entry.is_file()) == [
        "review.html", "run-report.json"]
    assert result["resume_command"] == f'modularcharacter resume "{marker.parent}"'


def test_a_run_killed_in_any_stage_is_taken_to_its_end_by_resume(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The process of the run is ended while Blender works, in one stage after another.
    The first time there is no report yet: the marker says how the run was given."""
    import signal
    import subprocess
    import sys
    import time

    settings = tmp_path / "pipeline.yaml"
    settings.write_text(RULES, encoding="utf-8")
    given = ["run", str(assets / "humanoid_a.fbx"), "--name", "Hero", "--output-root",
             str(tmp_path), "--blender", blender, "--config", str(settings)]
    run_dir = None
    for stage in ("extract", "assemble", "validate", "export"):
        process = subprocess.Popen([sys.executable, "-m", "modularcharacter", *given],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   stdin=subprocess.DEVNULL)
        try:
            at, waited = None, time.monotonic()
            while at is None and time.monotonic() - waited < 180 and process.poll() is None:
                for path in (tmp_path / "runs").glob("*/running.json"):
                    try:
                        marker = read(path)
                    except (OSError, ValueError):
                        continue                 # being rewritten at this moment
                    if marker.get("stage") == stage and marker["pid"] != 0:
                        at, run_dir = marker["pid"], path.parent
                time.sleep(0.02)
            assert at is not None, f"the run did not come to {stage}"
            # Until Blender has been started, and not much longer: a stage can be over in
            # a second. Linux says when; elsewhere half a second has to do.
            children, seen = Path(f"/proc/{at}/task/{at}/children"), time.monotonic()
            while time.monotonic() - seen < 0.5 and not (
                    children.is_file() and children.read_text().strip()):
                time.sleep(0.01)
            os.kill(at, signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL)
            process.wait(30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(30)
        assert (run_dir / "running.json").is_file(), f"{stage} had ended before it was killed"
        assert not (run_dir / "run-report.json").exists()
        capsys.readouterr()
        assert main(["reviews", str(run_dir)]) == 1
        listing = json.loads(capsys.readouterr().out)
        assert listing["state"] == "interrupted" and listing["running"]["stage"] == stage
        assert listing["resume_command"] == f'modularcharacter resume "{run_dir}"'
        given = ["resume", str(run_dir)]

    assert main(["resume", str(run_dir)]) == 0
    assert "ended at stage export without finishing" in capsys.readouterr().err
    report = read(run_dir / "run-report.json")
    schema = read(SCHEMAS / "run-report.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    assert report["status"] == "completed" and not (run_dir / "running.json").exists()
    # What was finished before a kill was kept, and what was made again is whole.
    stages = {entry["stage"]: entry for entry in report["stages"]}
    assert any("not extracted again" in text for text in stages["extract"]["findings"])
    assert any("not assembled again" in text for text in stages["assemble"]["findings"])
    for output in (one for entry in report["stages"] for one in entry["outputs"]):
        assert (tmp_path / output["path"]).is_file()
    left = [path.name for path in tmp_path.rglob("*")
            if path.name.startswith(".") and path.name != ".gitignore"]
    assert left == []
