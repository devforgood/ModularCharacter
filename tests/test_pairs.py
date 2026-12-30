"""Crossings of parts of different assets that a person approved and asked to keep: what
can be kept, when it counts, and what ends it. Without Blender; that a second assembly is
not asked again is in `test_blender_validate.py`."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_review_requests import ASSEMBLY, said, validation_run
from test_validation import measured, mesh

from modularcharacter import cli, run_cli
from modularcharacter.cli import main
from modularcharacter.core.validation.assembly import evaluate_assembly
from modularcharacter.core.validation.baseline import compare_crossing, describe_origin
from modularcharacter.core.validation.pairs import (
    candidates, pair_id, pairs_to_keep, rested_on, standing_pair, with_pair, without_approval_of,
)

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "schemas"
                     / "pair-baseline.schema.json").read_text(encoding="utf-8"))
SKELETON = "skeleton-" + "1" * 16
FILES = {"boots": "a" * 64, "coat": "b" * 64}


def side(area: float, reach: float) -> dict:
    return {"faces": 4, "area": area, "area_share": 0.1, "max_distance": reach}


CROSSING = {"a": "coat", "b": "boots", "face_pairs": 9,
            "in_a": side(0.2, 0.01), "in_b": side(0.3, 0.02)}
APPROVAL = {"approval_id": "approval-1", "reviewer": "Kim", "approved_at": "t1",
            "kind": "human", "note": None, "accepted": ["they cross"]}
UNKNOWN = {"a": "boots", "b": "coat", "face_pairs": 9, "origin": "no_baseline",
           "measured_on": None}


def part(name: str, asset: str, **more) -> dict:
    return {"part_id": name, "source_asset_id": asset, "file": {"sha256": FILES[name]}, **more}


def plan(crossing: dict = CROSSING, origin: dict = UNKNOWN, **more) -> dict:
    return {"assembly_id": ASSEMBLY, "target_skeleton_profile_id": SKELETON,
            "parts": [part("coat", "asset-1"), part("boots", "asset-2")],
            "validation": {"validated_at": "t0", "intersection_origins": [origin],
                           "measurements": {"intersections": [crossing]}}, **more}


def test_a_pair_has_one_id_for_its_two_files_and_the_skeleton() -> None:
    identity = pair_id(["a" * 64, "b" * 64], SKELETON)
    assert identity == pair_id(["b" * 64, "a" * 64], SKELETON)
    assert identity != pair_id(["a" * 64, "c" * 64], SKELETON)
    assert identity != pair_id(["a" * 64, "b" * 64], SKELETON + "x")


def test_only_the_crossing_of_two_files_of_two_assets_can_be_kept() -> None:
    assert pairs_to_keep(plan()) == ([CROSSING], [])
    grown = {**UNKNOWN, "origin": "increased"}
    for measured_on in ("approved_in_assembly", "approved_pair"):
        assert pairs_to_keep(plan(origin={**grown, "measured_on": measured_on}))[0] == [CROSSING]
    # What nobody was asked about is not approved either.
    assert pairs_to_keep(plan(origin={**UNKNOWN, "origin": "approved_pair"})) == ([], [])

    def refused(record: dict) -> str:
        kept, [why] = pairs_to_keep(record)
        assert kept == []
        return why

    assert "not a person's approval" in refused(plan(origin={**grown, "measured_on": "source"}))
    assert "of one asset" in refused(plan(parts=[part("coat", "asset-1"),
                                                 part("boots", "asset-1")]))
    assert "an anchor placed it" in refused(plan(parts=[
        part("coat", "asset-1"), part("boots", "asset-2", attachment_anchor="bone")]))
    assert "body candidate" in refused(plan(assembly={"parts": [
        {"part_id": "coat", "body_candidate": {"vertex_count": 3}}]}))
    assert "same surface" in refused(plan({**CROSSING, "same_surface": {
        "in_a": {"faces": 4, "area_share": 0.9}, "in_b": {"faces": 4, "area_share": 0.9}}}))
    assert "skeleton" in refused(plan(target_skeleton_profile_id=None))


def test_a_record_speaks_for_its_two_files_on_its_skeleton_and_nothing_else() -> None:
    document = with_pair(None, plan(), CROSSING, APPROVAL, "0")
    Draft202012Validator(SCHEMA).validate(document)
    found = standing_pair(document, FILES, SKELETON)
    assert found["pair"] == CROSSING and found["assembly_id"] == ASSEMBLY
    assert found["approval"]["approval_id"] == "approval-1"
    for files, skeleton in (({**FILES, "coat": "c" * 64}, SKELETON),
                            ({"boots": "a" * 64, "cape": "b" * 64}, SKELETON),
                            (FILES, "skeleton-other"), (FILES, None)):
        assert standing_pair(document, files, skeleton) is None
    assert standing_pair(None, FILES, SKELETON) is None

    # A later approval takes its place; taking that one back leaves nothing standing.
    later = with_pair(document, plan(), {**CROSSING, "face_pairs": 12},
                      {**APPROVAL, "approval_id": "approval-2"}, "0")
    assert standing_pair(later, FILES, SKELETON)["pair"]["face_pairs"] == 12
    assert without_approval_of(later, ["approval-1"], "t2") is None
    ended = without_approval_of(later, ["approval-1", "approval-2"], "t2")
    Draft202012Validator(SCHEMA).validate(ended)
    assert standing_pair(ended, FILES, SKELETON) is None
    assert [entry["approval"]["approval_id"] for entry in ended["superseded"]] == [
        "approval-1", "approval-2"]
    assert without_approval_of(ended, ["approval-2"], "t3") is None


def test_a_record_is_looked_for_where_no_asset_knows_the_pair() -> None:
    expected = [(pair_id(FILES.values(), SKELETON), FILES)]
    assert candidates(plan(), {}) == expected
    assert candidates(plan(), {("boots", "coat"): {"measured_on": "approved_pair"}}) == expected
    assert candidates(plan(), {("boots", "coat"): {"measured_on": "source"}}) == []
    assert candidates(plan(parts=[part("coat", "asset-1"), part("boots", "asset-1")]), {}) == []
    assert candidates(plan(parts=[part("coat", "asset-1", attachment_anchor="bone"),
                                  part("boots", "asset-2")]), {}) == []


def test_a_crossing_as_approved_passes_and_a_larger_one_is_asked_about() -> None:
    known = standing_pair(with_pair(None, plan(), CROSSING, APPROVAL, "0"), FILES, SKELETON)
    same = compare_crossing(CROSSING, known["pair"], known["measured_on"], 0.01)
    assert same["origin"] == "approved_pair" and same["measured_on"] == "approved_in_assembly"
    assert "a person approved it for these two files" in describe_origin(same)
    more = compare_crossing({**CROSSING, "in_a": side(0.21, 0.01)}, known["pair"],
                            known["measured_on"], 0.01)
    assert more["origin"] == "increased"
    assert "More than in the assembly in which a person approved it" in describe_origin(more)
    kept = {("boots", "coat"): known}
    assert [entry["pair_id"] for entry in rested_on([same], kept)] == [known["pair_id"]]
    assert rested_on([more], kept) == []


def test_the_same_surface_twice_is_a_finding_whatever_was_kept() -> None:
    copied = {**CROSSING, "same_surface": {"in_a": {"faces": 4, "area_share": 0.9},
                                           "in_b": {"faces": 4, "area_share": 0.9}}}
    known = standing_pair(with_pair(None, plan(), CROSSING, APPROVAL, "0"), FILES, SKELETON)
    for pair, result in ((CROSSING, "passed"), (copied, "needs_review")):
        verdict = evaluate_assembly(
            measured(meshes=[mesh("boots"), mesh("coat")], intersections=[pair]),
            expected_parts=["boots", "coat"], target_fingerprints=(None, None),
            intersection_baselines={("boots", "coat"): known})
        assert verdict["results"]["intersections"] == result


def crossing_plan(root: Path) -> Path:
    """An assembly whose only open crossing is that of a coat and boots of two assets."""
    validation_run(root, seams="passed", pose_deformation="passed",
                   intersections="needs_review", findings={"intersections": ["They cross."]},
                   intersection_origins=[UNKNOWN], measurements={"intersections": [CROSSING]})
    path = root / "assemblies" / ASSEMBLY / "assembly-plan.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**record, "target_skeleton_profile_id": SKELETON,
                                "parts": plan()["parts"]}), encoding="utf-8")
    return path


def kept(root: Path) -> list[dict]:
    found = [json.loads(path.read_text(encoding="utf-8"))
             for path in sorted((root / "pair-baselines").glob("*.json"))]
    for document in found:
        Draft202012Validator(SCHEMA).validate(document)
    return found


APPROVE = ("--subject", "validation", "--check", "intersections")


def test_pairs_are_kept_when_asked_for_and_end_with_the_approval(tmp_path: Path, capsys) -> None:
    path = crossing_plan(tmp_path)
    assert main(["approve", str(path), *APPROVE, "--reviewer", "Kim"]) == 0
    assert kept(tmp_path) == []                                     # only when asked for
    assert main(["approve", str(path), *APPROVE, "--reviewer", "Kim", "--keep-pairs",
                 "--note", "the boots are worn over it"]) == 0
    assert "kept for other assemblies" in capsys.readouterr().out
    [document] = kept(tmp_path)
    assert document["standing"]["pair"] == CROSSING
    assert document["standing"]["approval"]["note"] == "the boots are worn over it"
    record = json.loads(path.read_text(encoding="utf-8"))
    found = cli.kept_pairs(cli.pairs_folder(path), record, {})
    assert list(found) == [("boots", "coat")]

    # An export that rests on it is refused once it is taken back.
    record["validation"]["approved_pairs"] = rested_on(
        [{**UNKNOWN, "origin": "approved_pair", "measured_on": "approved_in_assembly"}], found)
    assert cli.lapsed_pairs(cli.pairs_folder(path), record) == []
    # An approval of the same check without the option, then all of them taken back.
    assert main(["approve", str(path), *APPROVE, "--reviewer", "Lee"]) == 0
    assert main(["approve", str(path), *APPROVE, "--withdraw"]) == 0
    assert "no longer kept" in capsys.readouterr().out
    assert kept(tmp_path)[0]["standing"] is None
    assert cli.kept_pairs(cli.pairs_folder(path), record, {}) == {}
    [lapsed] = cli.lapsed_pairs(cli.pairs_folder(path), record)
    assert "boots and coat" in lapsed


def test_a_run_says_which_kept_crossings_it_rests_on(tmp_path: Path, monkeypatch) -> None:
    path = crossing_plan(tmp_path)
    assert main(["approve", str(path), *APPROVE, "--reviewer", "Kim", "--keep-pairs"]) == 0
    record = json.loads(path.read_text(encoding="utf-8"))
    found = cli.kept_pairs(cli.pairs_folder(path), record, {})
    record["status"] = "validated"
    record["validation"].update(result="passed", intersections="passed", findings={},
                                review_files=[], approved_pairs=rested_on(
        [{**UNKNOWN, "origin": "approved_pair", "measured_on": "approved_in_assembly"}], found))
    path.write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(cli, "validate", lambda plan, config: record)
    state = {"plan": path, "run_dir": tmp_path}
    outcome = run_cli.validate_stage(cli.PipelineConfig(), state)
    [pair] = kept(tmp_path)
    assert state["approved_pairs"] == [{
        "a": "boots", "b": "coat", "pair_id": pair["pair_id"],
        "approval_id": pair["standing"]["approval"]["approval_id"]}]
    assert "boots and coat cross as Kim approved" in outcome["findings"][1]
    _, approvals = run_cli.page_checks(state, {})
    assert [(entry["check"], entry["reviewer"]) for entry in approvals] == [
        ("intersections", "Kim")]


def test_what_cannot_be_kept_is_refused_before_anything_is_approved(
        tmp_path: Path, capsys) -> None:
    path = crossing_plan(tmp_path)
    approvals = path.parent / "validation-approvals.json"
    keep = [*APPROVE, "--reviewer", "Kim", "--keep-pairs"]
    for arguments in ([*APPROVE, "--withdraw", "--keep-pairs"],
                      ["--subject", "validation", "--check", "seams", "--reviewer", "Kim",
                       "--keep-pairs"]):
        assert main(["approve", str(path), *arguments]) == 2
    record = json.loads(path.read_text(encoding="utf-8"))
    for entry in record["parts"]:
        entry["source_asset_id"] = "asset-1"
    path.write_text(json.dumps(record), encoding="utf-8")
    assert main(["approve", str(path), *keep]) == 2
    assert "of one asset" in capsys.readouterr().err
    # A plan that is in no output root: a later decision could not find what was kept.
    elsewhere = tmp_path / "elsewhere"
    crossing_plan(tmp_path / "other").parent.replace(elsewhere)
    assert main(["approve", str(elsewhere), *keep]) == 2
    assert "output root" in capsys.readouterr().err
    assert not approvals.exists() and not (elsewhere / approvals.name).exists()
    assert kept(tmp_path) == []


@pytest.mark.parametrize("content", ["not JSON", "[]", "{}", '{"standing": {"pair": 1}}'])
def test_a_record_that_cannot_be_read_approves_nothing(tmp_path: Path, content: str) -> None:
    path = crossing_plan(tmp_path)
    assert main(["approve", str(path), *APPROVE, "--reviewer", "Kim", "--keep-pairs"]) == 0
    [file] = (tmp_path / "pair-baselines").glob("*.json")
    file.write_text(content, encoding="utf-8")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert cli.kept_pairs(cli.pairs_folder(path), record, {}) == {}
    assert main(["approve", str(path), *APPROVE, "--withdraw"]) == 0     # not held up by it


def test_a_decision_keeps_the_pairs_its_request_lists_and_a_no_ends_them(
        tmp_path: Path, capsys) -> None:
    path = crossing_plan(tmp_path)
    assert main(["reviews", "--plan", str(path)]) == 1
    [request] = said(capsys)["requests"]
    assert request["pairs_to_keep"] == [{"a": "coat", "b": "boots"}]
    decide = ["decide", "--plan", str(path), request["request_id"], "--reviewer", "Kim",
              "--comment", "looked", "--decision"]
    assert main([*decide, "reject", "--keep-pairs"]) == 2
    assert said(capsys)["reason"] == "bad_input" and kept(tmp_path) == []
    assert main([*decide, "approve", "--keep-pairs"]) == 0
    answer = said(capsys)
    assert answer["run_state"] == "approved" and len(answer["kept_pairs"]) == 1
    assert kept(tmp_path)[0]["standing"]["approval"]["approval_id"] == (
        answer["record"]["approval_id"])
    assert main([*decide, "reject"]) == 0
    assert said(capsys)["kept_pairs"] == []
    assert kept(tmp_path)[0]["standing"] is None
