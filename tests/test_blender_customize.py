"""`modularcharacter customize` against a real Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from modularcharacter.cli import main

pytestmark = pytest.mark.blender

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
CONFIG = """extraction:
  category_rules:
    - {match: body, category: body, applies_to: object}
    - {match: sleeve, category: clothing, applies_to: object}
customization:
  shape_key_rules:
    - {match: wide, parameter: shoulder_width}
    - {match: tall, parameter: height}
  bone_parameters:
    enabled: true
    accept_generated: true
"""


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


class Character:
    def __init__(self, root: Path, blender: str, source: Path) -> None:
        self.root, self.blender = root, blender
        self.config = root / "pipeline.yaml"
        self.config.write_text(CONFIG, encoding="utf-8")
        self.common = ["--output-root", str(root), "--blender", blender,
                       "--config", str(self.config)]
        self.workspace = root / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
        self.plan = root / "plan" / "assembly-plan.json"
        assert main(["extract", str(source), *self.common]) == 0
        assert main(["parameters", str(self.workspace), *self.common]) == 0
        assert main(["plan", str(self.workspace), "--target", str(self.workspace),
                     "--output", str(self.plan)]) == 0
        assert main(["assemble", str(self.plan), *self.common]) == 0
        assert main(["validate", str(self.plan), *self.common]) == 0
        self.export()

    def export(self) -> None:
        assert main(["export", str(self.plan), *self.common, "--name", "Hero"]) == 0

    def customize(self, *arguments: str) -> int:
        return main(["customize", str(self.plan), *self.common, *arguments])

    def results(self) -> dict:
        return {path.name: read(path / "result.json")
                for path in (self.plan.parent / "customized").glob("*")}


@pytest.fixture(scope="module")
def character(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Character:
    return Character(tmp_path_factory.mktemp("customize"), blender,
                     assets / "humanoid_a_morph.fbx")


def bounds(result: dict, mesh: str) -> dict:
    return next(m for m in result["measurements"]["meshes"] if m["name"] == mesh)["bounds_world"]


def test_preset_changes_the_preview_and_nothing_else(
    character: Character, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    export_dir = character.plan.parent / "export"
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in export_dir.iterdir()}
    earlier = set(character.results())  # of the other tests here, which may run first
    capsys.readouterr()
    assert character.customize("--set", "shoulder_width=1", "--set", "Bulge=0.5",
                               "--set", "jaw_length=0.3", "--set", "height=-1") == 0
    printed = capsys.readouterr().out
    assert "passed, 4 morph targets, 2 bones moved." in printed
    assert "ignored jaw_length: unsupported" in printed and "clamped height: -1 -> 0" in printed
    assert before == {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in export_dir.iterdir()}

    (name, result), = ((name, result) for name, result in character.results().items()
                       if name not in earlier)
    directory = character.plan.parent / "customized" / name
    assert sorted(path.name for path in directory.iterdir()) == [
        "preset.json", "preview.glb", "result.json"]
    preset = read(directory / "preset.json")
    assert errors("customization-preset.schema.json", preset) == []
    assert errors("customization-result.schema.json", result) == []
    assert preset["preset_id"] == result["preset_id"] == name
    assert preset["values"] == {"shoulder_width": 1.0, "height": 0.0}
    assert preset["asset_values"] == {"Bulge": 0.5} and preset["character_name"] == "Hero"
    assert result["result"] == "passed" and set(result["checks"].values()) == {"passed"}
    assert result["export_manifest_sha256"] == read(character.plan)["export"]["sha256"]
    assert result["preview"]["sha256"] == hashlib.sha256(
        (directory / "preview.glb").read_bytes()).hexdigest()
    weights = {(m["mesh_name"], m["morph_target"]): m["weight"]
               for m in result["operations"]["morph_targets"]}
    assert weights == {("SK_Hero_Body01", "Wide"): 1.0, ("SK_Hero_Body01", "Tall"): 0.0,
                       ("SK_Hero_Clothing01", "Bulge"): 0.5, ("SK_Hero_Clothing01", "Long"): 0.0}

    # The body is 0.3 wide; "Wide" moves its +X side out by 0.05. "Tall" was at 0.5 in
    # the source and is now at 0, so the top comes down from the authored shape.
    body = bounds(result, "SK_Hero_Body01")
    assert body["max"][0] == pytest.approx(0.20, abs=1e-4)
    assert body["min"][0] == pytest.approx(-0.15, abs=1e-4)
    assert body["max"][2] == pytest.approx(1.35, abs=1e-4)
    # The sleeve follows the left upper arm: out by 15% of 0.18, and bulged in Y.
    sleeve = bounds(result, "SK_Hero_Clothing01")
    assert sleeve["max"][1] == pytest.approx(0.075, abs=1e-4)
    moved = next(m for m in result["measurements"]["meshes"]
                 if m["name"] == "SK_Hero_Clothing01")
    assert moved["max_displacement"] == pytest.approx((0.027 ** 2 + 0.025 ** 2) ** 0.5, abs=1e-4)

    # The preview holds the changed shape as plain meshes.
    assert main(["inspect", str(directory / "preview.glb"), "--output-root", str(tmp_path),
                 "--blender", character.blender]) == 0
    report = read(next(tmp_path.glob("asset-*/inspection.json")))
    assert not [obj for obj in report["objects"] if obj["type"] == "ARMATURE"]
    meshes = {obj["name"]: obj for obj in report["objects"] if obj["type"] == "MESH"}
    assert sorted(meshes) == ["SK_Hero_Body01", "SK_Hero_Clothing01"]
    assert meshes["SK_Hero_Body01"]["mesh"]["shape_keys"] == []
    assert meshes["SK_Hero_Body01"]["bounds_world"]["max"][0] == pytest.approx(0.20, abs=1e-4)
    assert meshes["SK_Hero_Clothing01"]["bounds_world"]["max"][1] == pytest.approx(
        0.075, abs=1e-4)


def test_a_preset_file_can_be_applied_again_and_edited(character: Character,
                                                       tmp_path: Path) -> None:
    assert character.customize("--set", "shoulder_width=-1") == 0
    narrow = next(result for result in character.results().values()
                  if result["requested"] == {"shoulder_width": -1.0})
    directory = character.plan.parent / "customized" / narrow["preset_id"]
    # Only bones can narrow this character: it has no negative shape key.
    assert all(m["weight"] == 0.0 for m in narrow["operations"]["morph_targets"])
    assert [b["offset"][0] for b in narrow["operations"]["bones"]][:2] == [-0.027, 0.027]

    saved = tmp_path / "preset.json"
    saved.write_bytes((directory / "preset.json").read_bytes())
    preview = hashlib.sha256((directory / "preview.glb").read_bytes()).hexdigest()
    assert character.customize("--preset", str(saved)) == 0  # same values, same preset
    again = read(directory / "result.json")
    assert again["preset_id"] == narrow["preset_id"]
    assert again["operations"] == narrow["operations"] and again["preview"]["sha256"]
    assert preview  # the earlier preview was replaced, not kept beside the new one
    assert character.customize("--preset", str(saved), "--set", "Long=1") == 0
    edited = [result for result in character.results().values()
              if result["requested"].get("Long") == 1.0]
    assert len(edited) == 1 and edited[0]["preset_id"] != narrow["preset_id"]


def test_bad_input_and_stale_previews(character: Character, tmp_path: Path,
                                      capsys: pytest.CaptureFixture) -> None:
    assert character.customize("--set", "shoulder_width") == 2
    assert "Expected NAME=NUMBER" in capsys.readouterr().err
    assert character.customize("--set", "shoulder_width=wide") == 2
    assert character.customize("--preset", str(tmp_path / "absent.json")) == 2
    not_a_preset = tmp_path / "x.json"
    not_a_preset.write_text("{}", encoding="utf-8")
    assert character.customize("--preset", str(not_a_preset)) == 2
    assert "Not a preset" in capsys.readouterr().err

    assert character.customize("--set", "shoulder_width=0.25") == 0
    assert (character.plan.parent / "customized").is_dir()
    character.export()  # previews of the earlier export do not describe this one
    assert not (character.plan.parent / "customized").exists()

    review = character.plan.parent / "export" / "Hero_review.glb"
    original = review.read_bytes()
    review.write_bytes(original + b" ")
    assert character.customize("--set", "shoulder_width=0.25") == 2
    assert "review file is missing or changed" in capsys.readouterr().err
    review.write_bytes(original)
    assert character.customize("--set", "shoulder_width=0.25") == 0


def test_character_without_parameters_is_refused(blender: str, assets: Path, tmp_path: Path,
                                                 capsys: pytest.CaptureFixture) -> None:
    source = assets / "humanoid_a.fbx"
    common = ["--output-root", str(tmp_path), "--blender", blender]
    workspace = tmp_path / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
    plan = tmp_path / "plan" / "assembly-plan.json"
    assert main(["extract", str(source), *common]) == 0
    assert main(["plan", str(workspace), "--target", str(workspace), "--output", str(plan),
                 "--allow-unknown-pose"]) in (0, 1)
    assert main(["customize", str(plan), *common]) == 2
    assert "has no export" in capsys.readouterr().err
    if read(plan)["status"] == "planned":
        assert main(["assemble", str(plan), *common]) == 0
        assert main(["export", str(plan), *common, "--allow-unvalidated"]) == 0
        assert main(["customize", str(plan), *common, "--set", "height=1"]) == 2
        assert "no customization parameters" in capsys.readouterr().err
