"""The record of the sample character: what is published, and how a build is compared with
it. Without Blender; the build itself is in `test_blender_sample.py`."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("build_sample",
                                                  ROOT / "tools" / "build_sample.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def published(tool) -> dict:
    return json.loads(tool.PUBLISHED.read_text(encoding="utf-8"))


def test_the_published_sample_passed_everything_without_an_approval(published: dict) -> None:
    assert published["run"]["status"] == "completed" and published["run"]["approvals"] == []
    assert set(published["run"]["stages"].values()) == {"passed", "skipped"}
    assert set(published["checks"].values()) == {"passed"}
    assert published["export"]["validated"] is True and published["export"]["warnings"] == []
    assert [part["category"] for part in published["export"]["parts"]] == [
        "body", "hair", "clothing", "clothing", "clothing"]


def test_a_difference_is_named_by_its_place(tool, published: dict) -> None:
    made = copy.deepcopy(published)
    assert tool.compare(made, published) == []
    made["checks"]["seams"] = "needs_review"
    made["export"]["parts"][1]["vertex_count"] += 1
    made["export"]["textures"] = []
    found = tool.compare(made, published)
    assert [line.split(":")[0] for line in found] == [
        "/checks/seams", "/export/parts/1/vertex_count", "/export/textures"]
    assert "'needs_review', published 'passed'" in found[0]


def test_bytes_are_compared_only_on_the_system_that_made_them(tool, published: dict) -> None:
    made = copy.deepcopy(published)
    made["bytes"]["sha256"]["outfit.glb"] = "0" * 64
    assert len(tool.compare(made, published)) == 1
    for key in ("system", "blender_version"):
        other = {**made, "bytes": {**made["bytes"], key: "another"}}
        assert tool.compare(other, published) == []


def test_a_folder_that_is_not_a_sample_is_left_alone(tool, tmp_path: Path) -> None:
    (tmp_path / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="is not empty"):
        tool.build(Path(sys.executable), tmp_path)
    assert (tmp_path / "mine.txt").is_file()
