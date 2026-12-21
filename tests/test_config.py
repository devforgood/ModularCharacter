from __future__ import annotations

from pathlib import Path

import pytest

from modularcharacter.config import ConfigError, PipelineConfig, load_config, parse_config

EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "pipeline.example.yaml"


def test_defaults_without_a_file() -> None:
    config = load_config(None)
    assert config == PipelineConfig()
    assert config.output_root == Path("data/output")
    assert config.extraction.mode == "objects"
    assert config.extraction.export_format == "blend"
    assert config.assembly.export_format == "blend"
    assert config.inspection.weld_tolerance == 1e-5
    assert config.blender.executable is None


def test_empty_file_means_defaults(tmp_path: Path) -> None:
    path = tmp_path / "empty.yaml"
    path.write_text("# nothing set\n", encoding="utf-8")
    assert load_config(path) == PipelineConfig()


def test_values_are_read(tmp_path: Path) -> None:
    path = tmp_path / "pipeline.yaml"
    path.write_text(
        "output_root: out\n"
        "extraction:\n"
        "  mode: materials\n"
        "  category_rules:\n"
        "    - match: 'hair*'\n"
        "      category: hair\n"
        "    - {match: '*boot*', category: clothing, subcategory: footwear,\n"
        "       applies_to: material}\n",
        encoding="utf-8",
    )
    config = load_config(path)
    assert config.output_root == Path("out")
    assert config.extraction.mode == "materials"
    assert [rule.category for rule in config.extraction.category_rules] == ["hair", "clothing"]
    assert [rule.subcategory for rule in config.extraction.category_rules] == [None, "footwear"]
    assert config.extraction.category_rules[0].applies_to == "any"
    assert config.inspection == PipelineConfig().inspection


def test_example_file_is_valid_and_matches_the_defaults() -> None:
    config = load_config(EXAMPLE)
    assert config.model_dump(exclude={"extraction": {"category_rules"}}) == (
        PipelineConfig().model_dump(exclude={"extraction": {"category_rules"}})
    )
    assert config.extraction.category_rules


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"extraction": {"mode": "bones"}}, "extraction.mode"),
        ({"extraction": {"export_format": "usd"}}, "extraction.export_format"),
        ({"extraction": {"category_rules": [{"match": "x", "category": "wings"}]}}, "category"),
        ({"extraction": {"category_rules": [{"match": "x", "category": "footwear"}]}}, "category"),
        ({"extraction": {"category_rules": [{"match": "", "category": "hair"}]}}, "match"),
        ({"inspection": {"weld_tolerance": -1}}, "inspection.weld_tolerance"),
        ({"blender": {"timeout_seconds": 0}}, "blender.timeout_seconds"),
        ({"extration": {}}, "extration"),
        ({"extraction": {"mod": "objects"}}, "extraction.mod"),
    ],
)
def test_invalid_settings_are_rejected_by_name(data: dict, expected: str) -> None:
    with pytest.raises(ConfigError, match=expected):
        parse_config(data)


def test_non_mapping_is_rejected() -> None:
    with pytest.raises(ConfigError, match="mapping"):
        parse_config(["extraction"])


def test_unreadable_and_malformed_files(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Cannot read"):
        load_config(tmp_path / "missing.yaml")
    broken = tmp_path / "broken.yaml"
    broken.write_text("extraction: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(broken)
