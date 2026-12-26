from __future__ import annotations

import hashlib
import json
from pathlib import Path

from modularcharacter.body_review_cli import main


def test_body_review_cli_lists_requests_as_json(tmp_path, capsys):
    workspace = tmp_path / "workspace"
    paths = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = tmp_path / name
        path.write_text(name, encoding="utf-8")
        paths[key] = path
    report = {"schema_version": "1.1",
              "source": {"asset_id": "asset-cli",
                         "sha256": hashlib.sha256(paths["source_mesh"].read_bytes()).hexdigest()},
              "regions": [{"region_id": "head", "geometry_validation": {
                  "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    code = main(["list", str(workspace), str(report_path),
                 "--source-mesh", str(paths["source_mesh"]),
                 "--candidate-mesh", str(paths["candidate_mesh"]),
                 "--topology", str(paths["topology"])])
    output = json.loads(capsys.readouterr().out)
    assert code == 1
    assert output["requests"][0]["region_id"] == "head"
    assert output["requests"][0]["approvable"] is True


def test_body_review_cli_records_an_approval(tmp_path, capsys):
    workspace = tmp_path / "workspace"
    paths = {}
    for name, key in (("source.obj", "source_mesh"), ("candidate.obj", "candidate_mesh"),
                      ("topology.json", "topology")):
        path = tmp_path / name
        path.write_text(name, encoding="utf-8")
        paths[key] = path
    report = {"schema_version": "1.1",
              "source": {"asset_id": "asset-cli",
                         "sha256": hashlib.sha256(paths["source_mesh"].read_bytes()).hexdigest()},
              "regions": [{"region_id": "head", "geometry_validation": {
                  "status": "needs_review", "review_reasons": ["boundary_gap"]}}]}
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    common = [str(workspace), str(report_path), "--source-mesh", str(paths["source_mesh"]),
              "--candidate-mesh", str(paths["candidate_mesh"]), "--topology", str(paths["topology"])]
    main(["list", *common])
    request = json.loads(capsys.readouterr().out)["requests"][0]
    code = main(["decide", *common, "head", "--request-id", request["request_id"],
                 "--decision", "approve", "--reviewer", "reviewer"])
    decision = json.loads(capsys.readouterr().out)
    assert code == 0
    assert decision["decision"] == "approved"
