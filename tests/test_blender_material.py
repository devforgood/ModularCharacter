"""End-to-end tests for the Blender material refinement stage."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from fake_comfyui import FakeComfyUI
from modularcharacter.cli import main

pytestmark = pytest.mark.blender
ROOT = Path(__file__).resolve().parents[1]
MAKE_FIXTURE = ROOT / "tests" / "blender" / "make_material_fixture.py"


def run_blender(blender: str, output: Path, *more: str) -> None:
    result = subprocess.run(
        [blender, "--background", "--python-exit-code", "1", "--python", str(MAKE_FIXTURE),
         "--", str(output), *more], capture_output=True, text=True, timeout=300, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_errors(manifest: dict) -> list[str]:
    schema = read(ROOT / "schemas" / "material-manifest.schema.json")
    return [error.message for error in Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER).iter_errors(manifest)]


@pytest.fixture(scope="module")
def outfit(blender: str, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A skinned mesh with two leather materials, a fabric one and an unknown one."""
    directory = tmp_path_factory.mktemp("material_fixture")
    run_blender(blender, directory / "leather.blend", str(directory / "outfit.blend"))
    return directory / "outfit.blend"


def workspace_of(root: Path, source: Path) -> Path:
    return root / ("asset-" + digest(source)[:16]) / "materials"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_inspect_and_refine_preserve_source(blender: str, tmp_path: Path) -> None:
    source = tmp_path / "leather.blend"
    run_blender(blender, source)
    before = digest(source)
    root = tmp_path / "output"

    assert main(["material", "inspect", str(source), "--output-root", str(root),
                 "--blender", blender]) == 0
    assert main(["material", "refine", str(source), "--mode", "parameters",
                 "--profile", "worn_leather", "--output-root", str(root),
                 "--blender", blender]) == 0

    workspace = root / ("asset-" + before[:16]) / "materials"
    inventory = json.loads((workspace / "inventory.json").read_text(encoding="utf-8"))
    refined = json.loads((workspace / "refined.json").read_text(encoding="utf-8"))
    manifest = json.loads((workspace / "material-manifest.json").read_text(encoding="utf-8"))
    assert any(item["material_type"] == "leather" for item in inventory["materials"])
    assert refined["refinement"]["status"] == "completed"
    assert refined["refinement"]["changes"][0]["changes"]["roughness"]["after"] == pytest.approx(0.68)
    assert (workspace / "refined.blend").is_file()
    assert manifest["source"]["sha256"] == before
    assert digest(source) == before


def test_inventory_says_what_drives_each_input_and_what_is_missing(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    assert main(["material", "inspect", str(outfit), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    workspace = workspace_of(tmp_path, outfit)
    materials = {item["name"]: item for item in read(workspace / "inventory.json")["materials"]}
    assert {name: item["material_type"] for name, item in materials.items()} == {
        "Leather_Coat": "leather", "Leather_Strap": "leather", "Linen_Shirt": "fabric",
        "Material.001": "unknown"}
    coat, strap = materials["Leather_Coat"], materials["Leather_Strap"]
    assert coat["connections"]["Roughness"] == {"linked": False, "images": [], "nodes": []}
    assert coat["connections"]["Normal"]["images"] == ["coat_normal"]
    assert coat["connections"]["Normal"]["nodes"] == ["BUMP", "NORMAL_MAP", "TEX_IMAGE"]
    assert strap["connections"]["Roughness"]["images"] == ["strap_roughness"]
    assert [entry["polygon_count"] for entry in coat["assignments"]] == [2]
    assert coat["problems"] == [] and strap["problems"] == []
    assert any("has no image" in problem for problem in materials["Material.001"]["problems"])
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["operation"] == "inspect" and manifest["materials"] == []
    assert manifest["files"] == {name: digest(workspace / name)
                                 for name in ("inventory.json", "logs/inspect.log")}


def test_refinement_changes_one_material_and_keeps_everything_else(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    before = digest(outfit)
    assert main(["material", "refine", str(outfit), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    assert "Material refine: completed" in capsys.readouterr().out
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "completed" and manifest["review_required"] is False
    assert manifest["profile_id"] == "worn_leather" and manifest["profile_version"] == "1.3"
    assert manifest["preservation"]["status"] == "passed"
    assert manifest["preservation"]["checks"] == {
        "geometry": "passed", "uvs": "passed", "material_assignments": "passed",
        "skin_weights": "passed", "armatures": "passed"}
    assert manifest["files"] == {name: digest(workspace / name)
                                 for name in ("refined.json", "refined.blend", "logs/refine.log")}
    assert digest(outfit) == before

    assert [entry["source_material"] for entry in manifest["materials"]] == ["Leather_Coat"]
    entry = manifest["materials"][0]
    assert entry["refined_material"] == "Leather_Coat_refined_worn_leather"
    assert entry["classification_confidence"] == 0.75
    assert entry["changes"]["roughness"] == {"before": pytest.approx(0.2),
                                             "after": pytest.approx(0.68)}
    assert entry["changes"]["coat_weight"] == {"before": 0.5, "after": 0.0}
    assert entry["changes"]["normal_strength"] == {"before": 1.0, "after": 0.25}
    assert entry["changes"]["bump_strength"] == {"before": 1.0, "after": 0.12}
    assert entry["skipped"] == {}

    # The refined file, inspected as an asset of its own, says the same.
    refined = workspace / "refined.blend"
    assert main(["material", "inspect", str(refined), "--output-root", str(tmp_path / "again"),
                 "--blender", blender]) == 0
    again = {item["name"]: item for item in read(
        workspace_of(tmp_path / "again", refined) / "inventory.json")["materials"]}
    assert main(["material", "inspect", str(outfit), "--output-root", str(tmp_path / "source"),
                 "--blender", blender]) == 0
    source = {item["name"]: item for item in read(
        workspace_of(tmp_path / "source", outfit) / "inventory.json")["materials"]}
    new = again["Leather_Coat_refined_worn_leather"]
    assert new["principled"]["roughness"] == pytest.approx(0.68)
    assert new["principled"]["metallic"] == 0.0
    assert new["assignments"] == source["Leather_Coat"]["assignments"]
    assert new["connections"] == source["Leather_Coat"]["connections"]
    assert again["Leather_Coat"]["assignments"] == []  # the source material, kept and unused
    assert again["Leather_Coat"]["principled"] == source["Leather_Coat"]["principled"]
    for name in ("Leather_Strap", "Linen_Shirt", "Material.001"):
        assert again[name]["principled"] == source[name]["principled"]
        assert again[name]["assignments"] == source[name]["assignments"]


def test_all_materials_means_every_material_of_the_profile_type_only(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    assert main(["material", "refine", str(outfit), "--all-materials",
                 "--output-root", str(tmp_path), "--blender", blender]) == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert [entry["source_material"] for entry in manifest["materials"]] == [
        "Leather_Coat", "Leather_Strap"]
    strap = manifest["materials"][1]
    # A number behind a texture does nothing, so it is not reported as a change.
    assert "roughness" not in strap["changes"] and "metallic" in strap["changes"]
    assert strap["skipped"]["roughness"] == "Roughness is driven by a texture or node"
    assert "Leather_Strap: roughness not set" in capsys.readouterr().out
    assert any("Leather_Strap: roughness not set" in warning for warning in manifest["warnings"])
    assert manifest["preservation"]["status"] == "passed"


def test_nothing_to_refine_needs_review_and_writes_no_file(
    blender: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = tmp_path / "shirt.blend"
    run_blender(blender, tmp_path / "leather.blend", str(source), "plain")
    assert main(["material", "refine", str(source), "--output-root", str(tmp_path / "out"),
                 "--blender", blender]) == 1
    printed = capsys.readouterr().out
    assert "No material is classified as leather" in printed and "--material" in printed
    workspace = workspace_of(tmp_path / "out", source)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "needs_review" and manifest["review_required"] is True
    assert manifest["output"] is None and manifest["materials"] == []
    assert not (workspace / "refined.blend").exists()


def test_bad_input_is_refused_before_blender_runs(tmp_path: Path, blender: str,
                                                  capsys: pytest.CaptureFixture) -> None:
    source = tmp_path / "asset.blend"
    source.write_bytes(b"placeholder")
    common = ["--output-root", str(tmp_path / "out"), "--blender", blender]
    assert main(["material", "inspect", str(tmp_path / "nothing.fbx"), *common]) == 2
    assert main(["material", "refine", str(source), "--profile", "made_up", *common]) == 2
    assert "Material profile not found" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    # A file Blender cannot read is a failed run, not bad input.
    assert main(["material", "refine", str(source), *common]) == 1
    assert "Material refine failed" in capsys.readouterr().err


def test_a_named_material_is_refined_whatever_it_is_called(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "refine", str(outfit), "--material", "Material.001", *common]) == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert [(entry["source_material"], entry["classification_method"],
             entry["classification_confidence"]) for entry in manifest["materials"]] == [
        ("Material.001", "user", 1.0)]
    assert manifest["materials"][0]["changes"]["roughness"]["before"] == pytest.approx(0.1)
    capsys.readouterr()
    assert main(["material", "refine", str(outfit), "--material", "Nothing", *common]) == 1
    assert "No material named Nothing. The asset has: Leather_Coat" in capsys.readouterr().err
    assert not (workspace_of(tmp_path, outfit) / "refined.blend").exists()


# -- full mode: the base colour repainted by a (stand-in) ComfyUI ------------------------

WORKFLOW = ROOT / "config" / "comfyui" / "inpaint_base_color.example.json"
# Where the composite must be the generated colour, and where it must be the original:
# the middle of every UV triangle of the coat, and of every triangle of the shirt.
CHECK_COMPOSITE = """
import json, sys
import bpy, numpy
out = sys.argv[sys.argv.index("--") + 1]
def pixels(image):
    flat = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
    image.pixels.foreach_get(flat)
    return flat.reshape(image.size[1], image.size[0], 4)
mesh = bpy.data.objects["Outfit"]
names = [slot.material.name for slot in mesh.material_slots]
new, old = pixels(bpy.data.images["outfit_color_ai"]), pixels(bpy.data.images["outfit_color"])
mesh.data.calc_loop_triangles()
uv = mesh.data.uv_layers.active.data
found = {}
for triangle in mesh.data.loop_triangles:
    u = sum(uv[loop].uv[0] for loop in triangle.loops) / 3
    v = sum(uv[loop].uv[1] for loop in triangle.loops) / 3
    x, y = int(u * new.shape[1]), int(v * new.shape[0])
    found.setdefault(names[triangle.material_index], []).append(
        {"new": [round(float(c), 3) for c in new[y, x]],
         "old": [round(float(c), 3) for c in old[y, x]]})
json.dump({"materials": found, "images": sorted(image.name for image in bpy.data.images),
           "packed": bpy.data.images["outfit_color_ai"].packed_file is not None,
           "shirt_image": [n.image.name for n in bpy.data.materials["Linen_Shirt"].node_tree.nodes
                           if n.type == "TEX_IMAGE"]}, open(out, "w"))
"""


def full(outfit: Path, root: Path, blender: str, url: str, *extra: str) -> int:
    return main(["material", "refine", str(outfit), "--mode", "full", "--workflow",
                 str(WORKFLOW), "--comfyui-url", url, "--output-root", str(root),
                 "--blender", blender, *extra])


def test_full_mode_repaints_the_materials_own_texels_and_no_others(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    before = digest(outfit)
    with FakeComfyUI(colour=(0, 255, 0)) as fake:
        assert full(outfit, tmp_path, blender, fake.url, "--seed", "11") == 0
        assert len(fake.uploads) == 2 and len(fake.prompts) == 1
        sent = fake.prompts[0]["prompt"]
    assert sent["7"]["inputs"]["seed"] == 11
    assert "worn leather" in sent["4"]["inputs"]["text"]  # the profile's prompt
    assert sent["2"]["inputs"]["image"].endswith("_00_base_color.png")
    assert sent["3"]["inputs"]["image"].endswith("_00_mask.png")
    assert digest(outfit) == before

    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["schema_version"] == "1.5" and manifest["mode"] == "full"
    assert manifest["status"] == "completed" and manifest["ai_stage"] == "completed"
    # Nothing judges what an image model painted: a person must look at it.
    assert manifest["review_required"] is True
    assert manifest["preservation"]["status"] == "passed"
    assert manifest["ai"]["preservation"]["status"] == "passed"
    assert manifest["ai"]["server"] == {"comfyui_version": "fake-1"}
    assert manifest["ai"]["workflow"] == {"file": WORKFLOW.name, "sha256": digest(WORKFLOW)}
    assert [model["input"] for model in manifest["ai"]["models"]] == ["ckpt_name"]
    assert manifest["ai"]["seed"] == 11
    assert sorted(manifest["files"]) == [
        "ai/00_base_color.png", "ai/00_composite.png", "ai/00_generated.png", "ai/00_mask.png",
        "logs/apply-ai.log", "logs/refine.log", "refined.blend", "refined.json"]
    assert all(manifest["files"][name] == digest(workspace / name) for name in manifest["files"])
    made = manifest["materials"][0]["ai"]
    assert made["image"] == "outfit_color_ai" and made["source_image"] == "outfit_color"
    assert made["size"] == [32, 32] and made["generated_size"] == [8, 8] and made["resized"]
    assert 0.0 < made["mask_coverage"] < 1.0
    assert made["changed_texel_fraction"] == made["mask_coverage"]
    assert made["max_difference_outside_mask"] == 0.0
    assert made["prompt_id"] == "job1"
    tiles = made["tile_changes"]
    assert tiles["tile_size"] == 32 and tiles["tiles_measured"] in (0, 1)
    # Measures for the reviewer. The texture is one flat colour painted another flat
    # colour: no detail to lose, no line drawn; the mask touches its one tile in part.
    assert manifest["ai"]["protect_detail_level"] is None and "protected_detail" not in made
    assert made["uv_overlap"]["covered_texels"] > 0 and made["uv_overlap"]["overlap_ratio"] == 0
    detail = made["tile_detail"]
    assert detail["tiles_measured"] == 1 and detail["loss_candidates"] == 0
    assert made["new_lines"]["line_texels_before"] == 0
    seams = made["seams"]
    assert seams["seam_edges"] >= 0 and seams["edges_grown"] <= seams["seam_edges"]
    if seams["seam_edges"]:
        assert seams["before"]["max"] == 0.0     # one colour on both sides of every seam

    check = tmp_path / "check.py"
    check.write_text(CHECK_COMPOSITE, encoding="utf-8")
    result = subprocess.run(
        [blender, "--background", str(workspace / "refined.blend"), "--python-exit-code", "1",
         "--python", str(check), "--", str(tmp_path / "check.json")],
        capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    found = read(tmp_path / "check.json")
    original = [pytest.approx(v, abs=0.01) for v in (0.5, 0.25, 0.125, 1.0)]
    assert len(found["materials"]["Leather_Coat_refined_worn_leather"]) == 4
    for texel in found["materials"]["Leather_Coat_refined_worn_leather"]:
        assert texel["new"] == [0.0, 1.0, 0.0, 1.0] and texel["old"] == original
    # The shirt shows other texels of the same image: none of them changed. (The strap
    # and the unknown material do not use the image; the mask may reach under them.)
    assert len(found["materials"]["Linen_Shirt"]) == 2
    for texel in found["materials"]["Linen_Shirt"]:
        assert texel["new"] == texel["old"] == original
    assert found["packed"] and found["shirt_image"] == ["outfit_color"]


RUN_CASES = """
import runpy, sys
root = sys.argv[sys.argv.index("--") + 1]
sys.path[:0] = [root + "/src", root + "/tests"]
runpy.run_path(root + "/tests/repaint_measure_cases.py", run_name="__main__")
"""


def test_the_repaint_measures_in_blenders_python(blender: str, tmp_path: Path) -> None:
    """The cases of repaint_measure_cases.py, where numpy is: this environment has none."""
    script = tmp_path / "cases.py"
    script.write_text(RUN_CASES, encoding="utf-8")
    result = subprocess.run(
        [blender, "--background", "--factory-startup", "--python-exit-code", "1",
         "--python", str(script), "--", str(Path(__file__).resolve().parents[1])],
        capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    cases = (Path(__file__).with_name("repaint_measure_cases.py")).read_text(encoding="utf-8")
    written = len(re.findall(r"^def case_", cases, flags=re.MULTILINE))
    assert written > 0      # none run is no pass, and neither is one left out
    assert re.findall(r"^REPAINT MEASURE CASES PASSED: (\d+)", result.stdout,
                      flags=re.MULTILINE) == [str(written)]


GRAINY = """
import sys
import bpy, numpy
out = sys.argv[sys.argv.index("--") + 1]
image = bpy.data.images["outfit_color"]
values = numpy.random.default_rng(5).uniform(0.0, 1.0, (image.size[1], image.size[0], 1))
pixels = numpy.concatenate([numpy.repeat(values, 3, axis=2), numpy.ones_like(values)], axis=2)
image.pixels.foreach_set(pixels.astype("float32").ravel())
image.pack()
bpy.ops.wm.save_as_mainfile(filepath=out, copy=True)
"""


def test_detail_can_be_kept_out_of_a_repaint(blender: str, outfit: Path, tmp_path: Path) -> None:
    # Flat colour has no detail: whatever the level, nothing is taken out of the mask.
    with FakeComfyUI(colour=(0, 255, 0)) as fake:
        assert full(outfit, tmp_path, blender, fake.url, "--protect-detail", "0.001") == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == [] and manifest["ai"]["protect_detail_level"] == 0.001
    made = manifest["materials"][0]["ai"]
    assert made["protected_detail"] == {"level": 0.001, "tile_size": 32, "texels": 0}
    assert made["mask_coverage"] > 0

    # The same asset with a grainy texture: its one tile is kept as it was.
    grainy = tmp_path / "grainy.blend"
    script = tmp_path / "grainy.py"
    script.write_text(GRAINY, encoding="utf-8")
    result = subprocess.run(
        [blender, "--background", str(outfit), "--python-exit-code", "1",
         "--python", str(script), "--", str(grainy)],
        capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    with FakeComfyUI(colour=(0, 255, 0)) as fake:
        assert full(grainy, tmp_path, blender, fake.url, "--protect-detail", "5") == 0
    manifest = read(workspace_of(tmp_path, grainy) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    kept = manifest["materials"][0]["ai"]
    assert kept["protected_detail"]["texels"] > 0
    assert kept["mask_coverage"] == 0.0 and kept["changed_texel_fraction"] == 0.0
    assert kept["max_difference_outside_mask"] == 0.0
    assert kept["tile_detail"]["tiles_measured"] == 0      # the repaint touched no tile
    with FakeComfyUI(colour=(0, 255, 0)) as fake:
        assert full(outfit, tmp_path / "bad", blender, fake.url, "--protect-detail", "0") == 2


def test_full_mode_without_a_server_fails_and_keeps_nothing(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    with FakeComfyUI() as fake:
        url = fake.url  # closed again below: nothing answers there
    assert full(outfit, tmp_path, blender, url) == 1
    printed = capsys.readouterr()
    assert "No ComfyUI server answered" in printed.err
    assert "Material refine: failed" in printed.out and "--mode parameters" in printed.out
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "failed" and manifest["ai_stage"] == "unavailable"
    assert manifest["output"] is None and manifest["materials"] == []
    assert manifest["review_required"] is True
    assert not (workspace / "refined.blend").exists()


def test_a_failed_job_fails_the_run_and_keeps_no_refined_file(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    with FakeComfyUI(fail_jobs=True) as fake:
        assert full(outfit, tmp_path, blender, fake.url) == 1
    assert "The AI stage failed: The ComfyUI job failed" in capsys.readouterr().out
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "failed" and manifest["ai_stage"] == "failed"
    assert not (workspace / "refined.blend").exists()


def test_a_material_without_a_base_colour_texture_makes_the_result_partial(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    with FakeComfyUI() as fake:
        assert full(outfit, tmp_path, blender, fake.url, "--all-materials") == 1
        assert len(fake.prompts) == 1
    printed = capsys.readouterr().out
    assert "Material refine: needs_review" in printed
    assert "Leather_Strap: base colour not repainted, 0 images drive Base Color" in printed
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["status"] == "needs_review" and manifest["ai_stage"] == "partial"
    assert manifest["output"] == "refined.blend" and (workspace / "refined.blend").is_file()
    coat, strap = manifest["materials"]
    assert coat["ai"]["image"] == "outfit_color_ai"
    assert strap["ai"] == {"skipped": "0 images drive Base Color; exactly one is needed"}


def test_full_mode_refuses_bad_requests_before_anything_runs(
    blender: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    source = tmp_path / "asset.blend"
    source.write_bytes(b"placeholder")
    common = ["material", "refine", str(source), "--mode", "full",
              "--output-root", str(tmp_path / "out"), "--blender", blender]
    assert main(common) == 2
    assert "Full mode needs --workflow" in capsys.readouterr().err
    assert main([*common, "--workflow", str(WORKFLOW),
                 "--comfyui-url", "http://192.168.0.10:8188"]) == 2
    assert "is not this machine" in capsys.readouterr().err
    assert main([*common, "--workflow", str(tmp_path / "none.json")]) == 2
    assert "Cannot read workflow" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


# -- baking and validation ---------------------------------------------------------------

# The baked textures at the middle of each UV triangle of the coat.
CHECK_BAKE = """
import json, sys
import bpy, numpy
out, directory = sys.argv[sys.argv.index("--") + 1:][:2]
def pixels(image):
    flat = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
    image.pixels.foreach_get(flat)
    return flat.reshape(image.size[1], image.size[0], 4)
mesh = bpy.data.objects["Outfit"]
names = [slot.material.name for slot in mesh.material_slots]
mesh.data.calc_loop_triangles()
uv = mesh.data.uv_layers.active.data
found = {}
material_name = sys.argv[-1]
for suffix in ("BaseColor", "Roughness", "Normal", "Metallic"):
    image = bpy.data.images.load(
        directory + "/T_" + material_name.replace(".", "_") + "_" + suffix + ".png")
    data = pixels(image)
    found[suffix] = {"size": list(image.size), "texels": [
        [round(float(c), 3) for c in data[
            int(sum(uv[l].uv[1] for l in t.loops) / 3 * data.shape[0]),
            int(sum(uv[l].uv[0] for l in t.loops) / 3 * data.shape[1])][:3]]
        for t in mesh.data.loop_triangles
        if names[t.material_index] == material_name]}
found["images_in_file"] = sorted(image.name for image in bpy.data.images
                                 if image.name.startswith("bake"))
json.dump(found, open(out, "w"))
"""


def validation_errors(report: dict) -> list[str]:
    schema = read(ROOT / "schemas" / "material-validation.schema.json")
    return [error.message for error in Draft202012Validator(
        schema, format_checker=Draft202012Validator.FORMAT_CHECKER).iter_errors(report)]


def baked_texels(blender: str, workspace: Path, tmp_path: Path,
                 material: str = "Leather_Coat_refined_worn_leather") -> dict:
    script = tmp_path / "check_bake.py"
    script.write_text(CHECK_BAKE, encoding="utf-8")
    result = subprocess.run(
        [blender, "--background", str(workspace / "refined.blend"), "--python-exit-code", "1",
         "--python", str(script), "--", str(tmp_path / "bake.json"),
         str(workspace / "textures"), material], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return read(tmp_path / "bake.json")


def test_baked_textures_hold_what_the_refined_material_shows(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "refine", str(outfit), "--bake", "--bake-size", "64",
                 *common]) == 0
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == [] and manifest["schema_version"] == "1.5"
    stem = "textures/T_Leather_Coat_refined_worn_leather_"
    assert manifest["materials"][0]["baked"] == {
        "base_color": {"file": stem + "BaseColor.png", "size": [64, 64], "colorspace": "sRGB"},
        "roughness": {"file": stem + "Roughness.png", "size": [64, 64],
                      "colorspace": "Non-Color"},
        # A flat surface: no texel of its normal map points sideways.
        "normal": {"file": stem + "Normal.png", "size": [64, 64], "colorspace": "Non-Color",
                   "sideways": {"texels": 64 * 64, "sideways_texels": 0,
                                "sideways_ratio": 0.0}},
        "metallic": {"file": stem + "Metallic.png", "size": [64, 64],
                     "colorspace": "Non-Color"}}
    refined_hash = digest(workspace / "refined.blend")
    assert {name for name in manifest["files"] if name.startswith("textures/")} == {
        stem + suffix + ".png" for suffix in ("BaseColor", "Roughness", "Normal", "Metallic")}

    found = baked_texels(blender, workspace, tmp_path)
    assert len(found["BaseColor"]["texels"]) == 4
    for texel in found["BaseColor"]["texels"]:  # the texture's colour, though Metallic was 0.4
        assert texel == [pytest.approx(v, abs=0.02) for v in (0.5, 0.25, 0.125)]
    for texel in found["Roughness"]["texels"]:  # the profile's roughness
        assert texel == [pytest.approx(0.68, abs=0.01)] * 3
    for texel in found["Normal"]["texels"]:
        assert texel[2] > 0.5  # pointing out of the surface
    for texel in found["Metallic"]["texels"]:  # the profile's metallic, not the source's 0.4
        assert texel == [0.0, 0.0, 0.0]
    # Baking left nothing behind: the refined file is the one refinement wrote.
    assert found["images_in_file"] == []
    assert digest(workspace / "refined.blend") == refined_hash == manifest["files"][
        "refined.blend"]

    assert main(["material", "validate", str(outfit), *common]) == 0
    report = read(workspace / "validation.json")
    assert validation_errors(report) == []
    assert report["status"] == "passed" and report["review_required"] is False
    assert {name: outcome["result"] for name, outcome in report["checks"].items()} == {
        "source_unchanged": "passed", "files_unchanged": "passed", "geometry": "passed",
        "uvs": "passed", "material_assignments": "passed", "skin_weights": "passed",
        "armatures": "passed", "refined_materials": "passed",
        "source_materials_kept": "passed", "textures_readable": "passed",
        "ai_composites": "not_applicable", "baked_textures": "passed"}


def test_a_repainted_base_colour_is_baked_and_validated(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    with FakeComfyUI(colour=(0, 255, 0)) as fake:
        assert full(outfit, tmp_path, blender, fake.url, "--bake", "--bake-size", "64") == 0
    workspace = workspace_of(tmp_path, outfit)
    found = baked_texels(blender, workspace, tmp_path)
    for texel in found["BaseColor"]["texels"]:
        assert texel == [pytest.approx(v, abs=0.02) for v in (0.0, 1.0, 0.0)]
    assert main(["material", "validate", str(outfit), "--output-root", str(tmp_path),
                 "--blender", blender]) == 0
    report = read(workspace / "validation.json")
    assert report["checks"]["ai_composites"]["result"] == "passed"
    assert report["ai_stage"] == "completed"


TAMPER = """
import bpy
material = bpy.data.materials["Leather_Coat_refined_worn_leather"]
next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED").inputs[
    "Roughness"].default_value = 0.1
bpy.data.objects["Outfit"].data.vertices[0].co.x += 0.5
bpy.ops.wm.save_mainfile()
"""


def test_validation_finds_what_no_longer_matches(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "validate", str(outfit), *common]) == 2
    assert "run `material refine` on this file first" in capsys.readouterr().err
    assert main(["material", "refine", str(outfit), "--bake", "--bake-size", "32",
                 *common]) == 0
    workspace = workspace_of(tmp_path, outfit)

    baked = workspace / "textures" / "T_Leather_Coat_refined_worn_leather_Roughness.png"
    original = baked.read_bytes()
    baked.write_bytes(original + b"\0")
    capsys.readouterr()
    assert main(["material", "validate", str(outfit), *common]) == 1
    assert "failed files_unchanged: textures/T_Leather_Coat_refined_worn_leather_Roughness.png" \
        " has changed since the run" in capsys.readouterr().out
    baked.write_bytes(original)

    # A refined file edited afterwards, with the manifest made to agree about its hash:
    # the content is compared, not only the hash.
    script = tmp_path / "tamper.py"
    script.write_text(TAMPER, encoding="utf-8")
    result = subprocess.run(
        [blender, "--background", str(workspace / "refined.blend"), "--python-exit-code", "1",
         "--python", str(script)], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    manifest = read(workspace / "material-manifest.json")
    manifest["files"]["refined.blend"] = digest(workspace / "refined.blend")
    (workspace / "material-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert main(["material", "validate", str(outfit), *common]) == 1
    report = read(workspace / "validation.json")
    assert validation_errors(report) == []
    failed = sorted(name for name, outcome in report["checks"].items()
                    if outcome["result"] == "failed")
    assert failed == ["geometry", "refined_materials"]
    assert "roughness is [0.1" in report["checks"]["refined_materials"]["findings"][0]

    # Nothing to validate after a run that kept no refined file.
    assert main(["material", "inspect", str(outfit), *common]) == 0
    assert main(["material", "validate", str(outfit), *common]) == 2


# -- several profiles in one run ---------------------------------------------------------

def test_each_profile_goes_to_the_materials_of_its_type(
    blender: str, outfit: Path, tmp_path: Path
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "refine", str(outfit), "--profile", "worn_leather",
                 "--profile", "woven_fabric", "--all-materials", *common]) == 0
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert manifest["profile_id"] is None  # several: they are under `profiles`
    assert [item["profile_id"] for item in manifest["profiles"]] == [
        "worn_leather", "woven_fabric"]
    assert [(entry["source_material"], entry["profile_id"], entry["refined_material"])
            for entry in manifest["materials"]] == [
        ("Leather_Coat", "worn_leather", "Leather_Coat_refined_worn_leather"),
        ("Leather_Strap", "worn_leather", "Leather_Strap_refined_worn_leather"),
        ("Linen_Shirt", "woven_fabric", "Linen_Shirt_refined_woven_fabric")]
    shirt = manifest["materials"][2]["changes"]
    assert shirt["roughness"] == {"before": pytest.approx(0.3), "after": pytest.approx(0.85)}
    assert shirt["sheen_weight"]["after"] == pytest.approx(0.3)
    assert manifest["preservation"]["status"] == "passed"
    assert main(["material", "validate", str(outfit), *common]) == 0


def test_named_materials_take_the_profile_given_for_each(
    blender: str, outfit: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    common = ["--output-root", str(tmp_path), "--blender", blender]
    assert main(["material", "refine", str(outfit), "--material", "Material.001=worn_metal",
                 "--material", "Linen_Shirt=aged_wood", "--bake", "--bake-size", "32",
                 *common]) == 0
    workspace = workspace_of(tmp_path, outfit)
    manifest = read(workspace / "material-manifest.json")
    assert manifest_errors(manifest) == []
    assert [(entry["source_material"], entry["profile_id"], entry["material_type"],
             entry["classification_method"]) for entry in manifest["materials"]] == [
        ("Material.001", "worn_metal", "metal", "user"),
        ("Linen_Shirt", "aged_wood", "wood", "user")]
    assert manifest["materials"][0]["changes"]["metallic"]["after"] == 1.0
    found = baked_texels(blender, workspace, tmp_path, "Material.001_refined_worn_metal")
    assert found["Metallic"]["texels"] and all(
        texel == [1.0, 1.0, 1.0] for texel in found["Metallic"]["texels"])
    assert main(["material", "validate", str(outfit), *common]) == 0

    capsys.readouterr()
    assert main(["material", "refine", str(outfit), "--profile", "worn_leather", "--profile",
                 "worn_metal", "--material", "Material.001", *common]) == 2
    assert "say which profile, as NAME=PROFILE" in capsys.readouterr().err
    assert main(["material", "refine", str(outfit), "--profile", "velvet", *common]) == 2
    assert "There are: aged_wood, natural_skin, worn_leather, worn_metal, woven_fabric" \
        in capsys.readouterr().err


@pytest.mark.comfyui
def test_full_mode_against_a_real_local_comfyui(blender: str, outfit: Path,
                                                tmp_path: Path) -> None:
    """Real inference, not the stand-in: that the server, the workflow and the model run
    together and the result is kept only inside the mask. Nothing is asserted of how the
    painted texture looks; that is for a person (docs/MATERIAL_REFINEMENT.md)."""
    url, workflow = os.environ.get("COMFYUI_URL"), os.environ.get("COMFYUI_WORKFLOW")
    if not url or not workflow or not Path(workflow).is_file():
        pytest.skip("No real ComfyUI here; set COMFYUI_URL and COMFYUI_WORKFLOW.")
    code = main(["material", "refine", str(outfit), "--mode", "full", "--workflow", workflow,
                 "--comfyui-url", url, "--output-root", str(tmp_path), "--blender", blender,
                 "--seed", "3"])
    manifest = read(workspace_of(tmp_path, outfit) / "material-manifest.json")
    assert code == 0, manifest.get("warnings")
    assert manifest["ai_stage"] == "completed" and manifest["review_required"] is True
    assert manifest["ai"]["server"].get("comfyui_version") not in (None, "fake-1")
    made = manifest["materials"][0]["ai"]
    assert made["max_difference_outside_mask"] == 0.0
    assert (workspace_of(tmp_path, outfit) / "ai" / made["generated_file"]).is_file()
