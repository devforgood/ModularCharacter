from __future__ import annotations

import json

from modularcharacter import body_prior_candidate_cli


def test_candidate_cli_writes_review_report_and_returns_review_status(tmp_path, monkeypatch):
    output = tmp_path / "review" / "candidate-review.json"
    monkeypatch.setattr(
        body_prior_candidate_cli,
        "validate_body_prior_candidate",
        lambda *_args: {
            "status": "needs_review",
            "approval_ready": False,
            "candidate": {"file": "candidate.ply"},
        },
    )
    code = body_prior_candidate_cli.main([
        "--fit-result", str(tmp_path / "fit.json"),
        "--source", str(tmp_path / "source.obj"),
        "--template", str(tmp_path / "template.json"),
        "--artifact-root", str(tmp_path),
        "--output", str(output),
    ])
    assert code == 1
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["approval_ready"] is False
    assert report["status"] == "needs_review"



def test_candidate_cli_refuses_to_overwrite_source_or_candidate(tmp_path, monkeypatch, capsys):
    source = tmp_path / "source.obj"
    source.write_text("keep me", encoding="ascii")
    monkeypatch.setattr(
        body_prior_candidate_cli,
        "validate_body_prior_candidate",
        lambda *_args: {
            "status": "needs_review",
            "approval_ready": False,
            "candidate": {"file": "candidate.ply"},
        },
    )
    code = body_prior_candidate_cli.main([
        "--fit-result", str(tmp_path / "fit.json"),
        "--source", str(source),
        "--template", str(tmp_path / "template.json"),
        "--artifact-root", str(tmp_path),
        "--output", str(source),
    ])
    assert code == 2
    assert source.read_text(encoding="ascii") == "keep me"
    assert "must not overwrite" in capsys.readouterr().err
