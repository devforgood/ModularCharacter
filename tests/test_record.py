from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from test_schemas import REPORT

from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.inspection.record import (
    asset_id_from_sha256,
    character_record_from_report,
    main,
)

CHARACTER_SCHEMA = Path(__file__).resolve().parents[1] / "schemas" / "character.schema.json"


def schema_errors(record: dict) -> list[str]:
    schema = json.loads(CHARACTER_SCHEMA.read_text(encoding="utf-8"))
    return [error.message for error in Draft202012Validator(schema).iter_errors(record)]


def test_sha256_file_matches_hashlib(tmp_path: Path) -> None:
    path = tmp_path / "asset.bin"
    path.write_bytes(b"modular" * 300_000)
    assert sha256_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()


def test_asset_id_is_derived_from_hash() -> None:
    assert asset_id_from_sha256("ab" * 32) == "asset-abababababababab"


def test_record_is_a_valid_character_record() -> None:
    record = character_record_from_report(REPORT)
    assert schema_errors(record) == []
    assert record["asset_id"] == asset_id_from_sha256(REPORT["source"]["sha256"])
    assert record["source"] == {
        "file_name": "hero.fbx",
        "format": "fbx",
        "license": None,
        "sha256": REPORT["source"]["sha256"],
    }
    inspection = record["inspection"]
    assert inspection["object_count"] == 1
    assert inspection["mesh_count"] == 0
    assert inspection["unit_scale"] == 1.0
    assert inspection["up_axis"] == "Z"
    assert inspection["forward_axis"] == "-Y"
    assert inspection["warnings"] == REPORT["warnings"]
    assert inspection["report_schema_version"] == "1.1"
    assert record["parts"] == []


def test_a_failed_write_leaves_the_earlier_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report, output = tmp_path / "report.json", tmp_path / "character.json"
    report.write_text(json.dumps(REPORT), encoding="utf-8")
    assert main([str(report), "--output", str(output)]) == 0
    before = output.read_bytes()

    def stopped(source: object, target: object) -> None:
        raise OSError("stopped")

    monkeypatch.setattr("os.replace", stopped)
    with pytest.raises(OSError, match="stopped"):
        main([str(report), "--output", str(output), "--asset-id", "hero"])
    assert output.read_bytes() == before


def test_explicit_asset_id_and_license_are_kept() -> None:
    record = character_record_from_report(REPORT, asset_id="hero", license="CC0-1.0")
    assert record["asset_id"] == "hero"
    assert record["source"]["license"] == "CC0-1.0"
    assert schema_errors(record) == []


def test_report_without_hash_needs_an_asset_id() -> None:
    unsaved = {**REPORT, "source": {**REPORT["source"], "sha256": None, "format": "blend"}}
    with pytest.raises(ValueError, match="asset_id"):
        character_record_from_report(unsaved)
    record = character_record_from_report(unsaved, asset_id="scratch")
    assert "sha256" not in record["source"]
    assert schema_errors(record) == []


def test_command_line_writes_a_record(tmp_path: Path) -> None:
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(REPORT), encoding="utf-8")
    output = tmp_path / "out" / "character.json"
    assert main([str(report_path), "--output", str(output), "--license", "CC0-1.0"]) == 0
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["source"]["license"] == "CC0-1.0"
    assert schema_errors(record) == []


def test_command_line_reports_a_missing_hash(tmp_path: Path, capsys) -> None:
    unsaved = {**REPORT, "source": {**REPORT["source"], "sha256": None}}
    report_path = tmp_path / "report.json"
    report_path.write_text(json.dumps(unsaved), encoding="utf-8")
    assert main([str(report_path)]) == 2
    assert "asset_id" in capsys.readouterr().err
