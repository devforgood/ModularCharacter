"""`texture-contamination repair` on a generated figure, in a real Blender."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender
from jsonschema import Draft202012Validator
from test_blender_texture_contamination import figure, inspect

from modularcharacter.cli import main
from modularcharacter.core.inspection.files import sha256_file

pytestmark = [pytest.mark.blender, pytest.mark.usefixtures("quick_pictures")]

READ = """import bpy, numpy, sys
source, target = sys.argv[-2:]
bpy.ops.wm.open_mainfile(filepath=source)
found = {}
for node in bpy.data.objects["Figure"].active_material.node_tree.nodes:
    if node.type == "TEX_IMAGE":
        flat = numpy.empty(len(node.image.pixels), dtype=numpy.float32)
        node.image.pixels.foreach_get(flat)
        shape = (node.image.size[1], node.image.size[0], 4)
        found[node.outputs[0].links[0].to_socket.name.split()[0]] = flat.reshape(shape)
numpy.savez(target, **found)
"""


def repair(folder: Path, source: Path, blender: str, *options: str) -> tuple[int, dict]:
    code = main(["texture-contamination", "repair", str(folder), "--source", str(source),
                 "--labels", str(source.with_name("labels.json")), "--blender", blender,
                 *options])
    if code == 2:
        return code, {}
    report = json.loads((folder / "repair" / "texture-repair.json").read_text(encoding="utf-8"))
    schema = json.loads((REPO_ROOT / "schemas" / "texture-contamination-repair.schema.json")
                        .read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(report)
    assert {path.relative_to(folder / "repair").as_posix()
            for path in (folder / "repair").rglob("*") if path.is_file()} == {
        *report["files"], "texture-repair.json"}
    return code, report


def textures(blender: str, folder: Path, source: Path) -> dict:
    """What the material of a .blend reads, by the input it drives."""
    numpy = pytest.importorskip("numpy")
    script, target = folder / "read.py", folder / f"{source.stem}.npz"
    script.write_text(READ, encoding="utf-8")
    run_blender(blender, "--factory-startup", "--python", str(script), "--", str(source),
                str(target))
    return dict(numpy.load(target))


def test_stains_are_filled_across_the_seam_and_nothing_else_changes(
        blender: str, tmp_path: Path) -> None:
    numpy = pytest.importorskip("numpy")
    source = figure(blender, tmp_path, "stain", "sleeve", "woven", "rough")
    before = sha256_file(source)
    _, inspection, folder = inspect(source, blender)
    code, report = repair(folder, source, blender)
    # Everything went well, and still it is a person who accepts it.
    assert code == 1 and report["review_reasons"] == ["not_reviewed"], report
    assert sha256_file(source) == before and report["source"]["unchanged"]
    assert report["preservation"]["checked"] > 0
    assert [one["action"] for one in report["regions"]] == ["repaired"] * 2
    for region in report["regions"]:
        quality = region["quality"]
        assert not quality["still_found"] and quality["seam"] < 1.5
        # A grain that is random from texel to texel is the worst case: read between texels
        # it keeps two thirds of its strength.
        assert 0.6 < quality["detail"] < 1.3
        colour, rough = region["maps"]
        assert colour["repaired"] and colour["without_detail"] == 0.0
        # Roughness is judged by itself: only the stain on the cloth is in it.
        assert rough["input"] == "Roughness"
        assert rough["repaired"] == (region["lies_on"] == "clothing")
        assert (folder / "repair" / region["picture"]["file"]).is_file()

    old = textures(blender, tmp_path, source)
    new = textures(blender, tmp_path, folder / "repair" / "repaired.blend")
    height, across = numpy.meshgrid((numpy.arange(512) + 0.5) / 512 * 1.8,
                                    (numpy.arange(512) + 0.5) / 512 * 0.4 * numpy.pi,
                                    indexing="ij")
    across = numpy.minimum(across, 0.4 * numpy.pi - across)
    stain, sleeve = (numpy.hypot(across, height - middle) for middle in (1.4, 0.4))
    for name, discs in (("Base", (stain, sleeve)), ("Roughness", (stain,))):
        changed = (old[name] != new[name]).any(axis=2)
        near = numpy.min(discs, axis=0)
        assert changed[near < 0.05].all() and not changed[near > 0.08].any()
        assert (old[name][..., 3] == new[name][..., 3]).all()
    clothes, skin = new["Base"][stain < 0.05][:, :3], new["Base"][sleeve < 0.05][:, :3]
    assert numpy.allclose(clothes.mean(axis=0), (0.12, 0.20, 0.45), atol=0.02)
    assert numpy.allclose(skin.mean(axis=0), (0.80, 0.58, 0.47), atol=0.02)
    # The grain of the cloth goes on; it is not a blur. Both sides of the UV seam.
    assert 0.6 < clothes[:, 2].std() / 0.02 < 1.3
    assert numpy.allclose(new["Roughness"][stain < 0.05][:, 0], 0.8, atol=0.02)

    code, accepted = repair(folder, source, blender, "--reviewer", "somebody")
    assert code == 0 and accepted["status"] == "completed"
    assert accepted["textures"] == report["textures"]
    pictures = [name for name in report["files"] if name.endswith(".png")]
    assert pictures and all(accepted["files"][name] == report["files"][name]
                            for name in pictures)       # the same every time
    # A new inspection does not keep a repair of the old one.
    inspect(source, blender)
    assert not (folder / "repair").exists() and len(inspection["regions"]) == 2


def test_texels_that_show_elsewhere_are_left_alone_whoever_asks(
        blender: str, tmp_path: Path) -> None:
    source = figure(blender, tmp_path, "stain", "twin")
    _, _, folder = inspect(source, blender)
    for options in ((), ("--regions", "0")):
        code, report = repair(folder, source, blender, *options)
        assert code == 1 and report["result"] is None and report["textures"] == []
        assert report["regions"][0]["reasons"] == ["texels_shared"]
        assert report["review_reasons"] == ["regions_left"]


def test_a_doubtful_region_is_repaired_when_a_person_chose_it(
        blender: str, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    source = figure(blender, tmp_path, "stain", "cover")
    _, _, folder = inspect(source, blender)
    code, report = repair(folder, source, blender)
    assert code == 1 and report["regions"][0]["reasons"] == ["ambiguous"]
    code, report = repair(folder, source, blender, "--regions", "0")
    region, = report["regions"]
    assert region["action"] == "repaired" and not region["quality"]["still_found"]
    assert report["chosen_by_person"] and region["picture"] is None    # no view shows it

    # Nothing is written on the word of an inspection that no longer fits.
    earlier = sha256_file(folder / "repair" / "repaired.blend")
    assert repair(folder, source, blender, "--regions", "7")[0] == 2
    assert "no region 7" in capsys.readouterr().err
    labels = source.with_name("labels.json")
    text = labels.read_text(encoding="utf-8")
    labels.write_text(text + " ", encoding="utf-8")
    assert repair(folder, source, blender)[0] == 2
    assert "label file" in capsys.readouterr().err
    labels.write_text(text, encoding="utf-8")
    mask = folder / "mask_0.png"
    mask.write_bytes(mask.read_bytes() + b"0")
    assert repair(folder, source, blender)[0] == 2
    assert "mask_0.png" in capsys.readouterr().err
    assert sha256_file(folder / "repair" / "repaired.blend") == earlier
