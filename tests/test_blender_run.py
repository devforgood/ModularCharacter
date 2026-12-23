"""`modularcharacter run`: the stages in one command, stopping where a person is needed."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender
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
    [path] = (root / "runs").glob("*/run-report.json")
    report = read(path)
    schema = read(SCHEMAS / "run-report.schema.json")
    assert [error.message for error in Draft202012Validator(schema).iter_errors(report)] == []
    return code, report


def statuses(report: dict) -> dict[str, str]:
    return {entry["stage"]: entry["status"] for entry in report["stages"]}


def test_a_sound_asset_goes_from_file_to_export(
    blender: str, assets: Path, tmp_path: Path, capsys
) -> None:
    source = assets / "humanoid_a.fbx"
    code, report = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert code == 0 and report["status"] == "completed" and report["stopped_at"] is None
    assert statuses(report) == {**dict.fromkeys(
        ("extract", "plan", "assemble", "validate", "export"), "passed"), "segment": "skipped"}
    assert report["segmentation_labels"] is None
    assert report["inputs"] == [{"file_name": "humanoid_a.fbx",
                                 "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]
    assert report["policy"] == {"require_pose_profile": True, "require_validated": True,
                                "approvals_used": []}
    assert report["next_steps"] == []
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
    assert "not extracted again" in again["stages"][0]["findings"][0]
    assert again["stages"][0]["outputs"] == report["stages"][0]["outputs"]
    # A part changed by hand is: the workspace is no longer what extraction left.
    workspace = tmp_path / report["workspaces"][0]
    part = next((workspace / "parts").glob("*.json"))
    part.write_text(part.read_text(encoding="utf-8") + " ", encoding="utf-8")
    code, third = run(tmp_path, blender, source, more=("--name", "Hero"))
    assert code == 0 and "not extracted again" not in third["stages"][0]["findings"][0]


def test_parts_that_cross_stop_at_validation_and_nothing_is_exported(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    code, report = run(tmp_path, blender, assets / "humanoid_a.fbx",
                       assets / "humanoid_a_shifted.fbx")
    assert code == 1 and report["status"] == "needs_review"
    assert report["stopped_at"] == "validate"
    assert statuses(report) == {"extract": "passed", "segment": "skipped", "plan": "passed",
                                "assemble": "passed", "validate": "needs_review",
                                "export": "not_run"}
    stopped = report["stages"][4]
    assert any(finding.startswith("intersections:") for finding in stopped["findings"])
    assert any(output["path"].endswith("review/intersections.blend")
               for output in stopped["outputs"])
    assert "cannot be approved" in report["next_steps"][0]
    assert not (tmp_path / report["plan"]).parent.joinpath("export").exists()
    assert len(report["workspaces"]) == 2


def test_a_pose_that_needs_review_stops_at_the_gate_until_a_person_approves_it(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    source = assets / "humanoid_t.fbx"       # converted to A-pose, which nobody has accepted
    code, report = run(tmp_path, blender, source)
    assert code == 1 and report["status"] == "needs_review" and report["stopped_at"] == "plan"
    assert statuses(report)["assemble"] == "not_run"
    assert any("pose_not_validated" in finding for finding in report["stages"][2]["findings"])
    assert "--subject pose" in report["next_steps"][0]
    [workspace] = report["workspaces"]
    assert main(["approve", str(tmp_path / workspace), "--subject", "pose",
                 "--reviewer", "Kim"]) == 0
    code, again = run(tmp_path, blender, source)
    assert again["run_id"] == report["run_id"]
    assert "not extracted again" in again["stages"][0]["findings"][0]
    assert statuses(again)["plan"] == "passed" and len(again["policy"]["approvals_used"]) == 1
    assert any("approval" in finding for finding in again["stages"][2]["findings"])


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
    [hint] = report["next_steps"]
    assert "category" in hint and "approve" not in hint
    assert main(["run", str(tmp_path / "nothing.fbx"), "--output-root", str(tmp_path / "other"),
                 "--blender", blender]) == 2
    assert "not found" in capsys.readouterr().err
    assert not (tmp_path / "other" / "runs").exists()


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
    assert statuses(report) == {"extract": "passed", "segment": "needs_review",
                                "plan": "needs_review", "assemble": "not_run",
                                "validate": "not_run", "export": "not_run"}
    assert report["segmentation_labels"]["kind"] == "labels"
    assert report["segmentation_labels"]["sha256"] == hashlib.sha256(
        labels.read_bytes()).hexdigest()
    segmented = report["stages"][1]
    assert len(segmented["outputs"]) == 5 and "low_confidence" in segmented["findings"][-1]
    assert "--subject segmentation" in report["next_steps"][0]

    [workspace] = report["workspaces"]
    assert main(["approve", str(tmp_path / workspace), "--subject", "segmentation",
                 "--reviewer", "Kim"]) == 0
    code, again = run(tmp_path, blender, source, config=blend, more=more)
    assert again["run_id"] == report["run_id"]
    # Neither extracted nor segmented again, so the approval is of the files that are there.
    assert "not extracted again" in again["stages"][0]["findings"][0]
    assert "not segmented again" in again["stages"][1]["findings"][0]
    assert again["stages"][1]["outputs"] == segmented["outputs"]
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
    assert "not segmented again" not in changed["stages"][1]["findings"][0]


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
    assert report["stages"][1]["findings"]
