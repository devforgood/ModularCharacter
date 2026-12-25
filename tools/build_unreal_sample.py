"""Build a small sample character for checking Unreal import by hand.

    python tools/build_unreal_sample.py --blender <blender executable> [--output DIR]

Generates the test humanoid (a box body with two shape keys and a sleeve with
two more), runs the whole pipeline on it and applies two presets. Writes the
exported files and `expected.json`, the numbers Unreal should show if the import
behaves as assumed. See docs/UNREAL_VERIFICATION.md.

The sample is a generated test rig, not a character. It accepts its generated
bone parameters without review so that there is something to try.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from modularcharacter.cli import main as pipeline  # noqa: E402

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
NAME = "Sample"
PRESETS = {"rest": [], "wide": ["shoulder_width=1"], "tall_bulge": ["height=1", "Bulge=1"]}


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def to_unreal(bounds: dict) -> dict:
    """Blender metres to Unreal centimetres, assuming X stays, Y flips and Z stays."""
    low, high = bounds["min"], bounds["max"]
    return {"min": [round(low[0] * 100, 3), round(-high[1] * 100, 3), round(low[2] * 100, 3)],
            "max": [round(high[0] * 100, 3), round(-low[1] * 100, 3), round(high[2] * 100, 3)]}


def run(*arguments: str) -> None:
    code = pipeline(list(arguments))
    if code != 0:
        raise SystemExit(f"`modularcharacter {arguments[0]}` ended with exit code {code}.")


def build(blender: Path, output: Path) -> Path:
    output = output.expanduser().resolve()
    if output.exists() and any(output.iterdir()) and not (output / "expected.json").is_file():
        raise SystemExit(f"{output} is not empty and is not an earlier sample; choose another.")
    shutil.rmtree(output, ignore_errors=True)
    output.mkdir(parents=True)
    config = output / "pipeline.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    with tempfile.TemporaryDirectory() as scratch:
        made = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1",
             "--python", str(REPO_ROOT / "tests" / "blender" / "make_fixture.py"),
             "--", scratch],
            capture_output=True, text=True, errors="replace", check=False)
        source = Path(scratch) / "humanoid_a_morph_many_influences.fbx"
        if made.returncode != 0 or not source.is_file():
            raise SystemExit("Blender could not generate the sample rig:\n"
                             + (made.stdout + made.stderr)[-2000:])
        common = ["--output-root", str(output), "--blender", str(blender),
                  "--config", str(config)]
        workspace = output / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
        plan = output / "character" / "assembly-plan.json"
        run("extract", str(source), *common)
        run("parameters", str(workspace), *common)
        run("plan", str(workspace), "--target", str(workspace), "--output", str(plan))
        run("assemble", str(plan), *common)
        validation_code = pipeline(["validate", str(plan), *common])
        if validation_code != 1:
            raise SystemExit(f"Expected the deliberately over-influenced sample to need review; got {validation_code}.")
        run("export", str(plan), *common, "--name", NAME, "--allow-unvalidated")
        presets = {}
        for label, values in PRESETS.items():
            before = set((plan.parent / "customized").glob("preset-*")) \
                if (plan.parent / "customized").is_dir() else set()
            customize_code = pipeline([
                "customize", str(plan), *common,
                *(argument for value in values for argument in ("--set", value)),
            ])
            created, = set((plan.parent / "customized").glob("preset-*")) - before
            preset = read(created / "result.json")
            # This is deliberately an unvalidated Unreal-import diagnostic sample.
            # Its previews must be marked needs_review, not silently promoted.
            if customize_code not in (0, 1) or (
                    customize_code == 1 and preset["result"] != "needs_review"):
                raise SystemExit(
                    f"Unexpected customization result for {label}: "
                    f"exit {customize_code}, {preset['result']}.")
            presets[label] = preset

    manifest = read(plan.parent / "export" / "export.json")
    skeleton = read(next((workspace / "skeletons").glob("*.json")))
    morphs: dict[str, list[str]] = {}
    custom = manifest["customization"]
    for entry in custom["parameters"] + custom["asset_parameters"]:
        for binding in entry["bindings"]:
            if binding["kind"] == "morph_target":
                morphs.setdefault(binding["mesh_name"], []).append(binding["morph_target"])
    expected = {
        "note": "Numbers Unreal should show if FBX import behaves as assumed: 1 Blender "
                "unit is 100 cm, X stays, Y flips, Z stays. The assumption is what is "
                "being checked.",
        "export_directory": "character/export",
        "files": {"combined": manifest["combined"]["file"],
                  "parts": [{"file": part["file"], "mesh_name": part["mesh_name"],
                             "category": part["category"]} for part in manifest["parts"]]},
        "skeleton": {
            "armature_name": manifest["skeleton"]["armature_name"],
            "bone_count": manifest["skeleton"]["bone_count"],
            "bones": [{"name": bone["name"], "parent": bone["parent_name"]}
                      for bone in skeleton["bones"] if bone["use_deform"]],
        },
        "morph_targets": {mesh: sorted(names) for mesh, names in sorted(morphs.items())},
        "parameters": [
            {"parameter_id": entry["parameter_id"], "range": entry["range"],
             "bindings": entry["bindings"]}
            for entry in custom["parameters"] if entry["status"] == "supported"],
        "presets": {
            label: {
                "set": PRESETS[label],
                "operations": result["operations"],
                "preview": f"character/customized/{result['preset_id']}/preview.glb",
                "bounds_blender_m": {mesh["name"]: mesh["bounds_world"]
                                     for mesh in result["measurements"]["meshes"]},
                "bounds_unreal_cm_if_assumed": {
                    mesh["name"]: to_unreal(mesh["bounds_world"])
                    for mesh in result["measurements"]["meshes"]},
            } for label, result in presets.items()},
    }
    (output / "expected.json").write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--blender", type=Path, required=True, help="Blender executable")
    parser.add_argument("--output", type=Path,
                        default=REPO_ROOT / "data" / "output" / "unreal-sample")
    args = parser.parse_args()
    output = build(args.blender, args.output)
    print(f"Sample: {output}")
    print(f"Import the FBX files under {output / 'character' / 'export'}")
    print(f"Compare with {output / 'expected.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
