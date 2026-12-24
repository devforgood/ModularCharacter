"""The mesh and the skeleton must be the same data at every stage.

Source file, pose conversion, part files, assembled file and exported files are
each read again and measured (tests/blender/measure_mesh.py). A stage that
drops a triangle, moves a vertex, loses a weight or moves a joint fails here.

Real characters are third-party files and are not in the repository. To run the
same checks over a folder of them, set MODULARCHARACTER_SAMPLES to that folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
from pathlib import Path

import pytest

from modularcharacter.cli import main
from conftest import REPO_ROOT, run_blender

pytestmark = pytest.mark.blender

MEASURE = REPO_ROOT / "tests" / "blender" / "measure_mesh.py"
FBX_61 = REPO_ROOT / "tests" / "fixtures" / "rigged61.fbx"
SAMPLES = os.environ.get("MODULARCHARACTER_SAMPLES")
CATCH_ALL = ("extraction:\n  category_rules:\n"
             "    - {match: '*', category: body, applies_to: object}\n")
TOLERANCE = 1e-4  # metres; files store 32-bit floats


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def workspace_of(root: Path, source: Path) -> Path:
    return root / ("asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])


def measure(blender: str, out: Path, files: dict[str, Path]) -> dict[str, dict]:
    result = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                         "--python", str(MEASURE), "--", str(out),
                         *(str(path) for path in files.values()))
    assert result.returncode == 0, result.stdout + result.stderr
    measured = read(out)
    return {name: measured[str(path)] for name, path in files.items()}


def glb_triangles(path: Path) -> int:
    """Triangles stored in a GLB file, read from the file and not through an importer."""
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    document = json.loads(data[20:20 + length])
    return sum(document["accessors"][primitive["indices"]]["count"] // 3
               for mesh in document["meshes"] for primitive in mesh["primitives"])


def assert_same_topology(expected: dict, actual: dict, where: str) -> None:
    for key in ("triangles", "boundary_edges", "non_manifold_edges"):
        assert actual[key] == expected[key], (where, key)
    assert {name: bone["parent"] for name, bone in actual["bones"].items()} == {
        name: bone["parent"] for name, bone in expected["bones"].items()}, where


def assert_same_attributes(expected: dict, actual: dict, where: str, *,
                            normals: bool = True) -> None:
    """Compare index-independent mesh attributes after a file round trip."""
    before, after = expected["attributes"], actual["attributes"]
    for key in ("uv_layer_names", "uv_corner_fingerprint",
                "material_assignment_fingerprint", "skin_weight_fingerprint"):
        assert after[key] == before[key], (where, key)
    if normals:
        assert after["split_normal_fingerprint"] == before["split_normal_fingerprint"], (
            where, "split_normal_fingerprint")


def assert_same_data(expected: dict, actual: dict, where: str, *, weights: bool = True) -> None:
    assert_same_topology(expected, actual, where)
    assert_same_attributes(expected, actual, where)
    # Not compared across pose conversion: turning an arm can bring two vertices
    # within the rounding step of each other, or apart.
    assert actual["positions"] == expected["positions"], where
    size = max(high - low for low, high in zip(*expected["bounds"], strict=True))
    assert actual["area"] == pytest.approx(expected["area"], rel=1e-4), where
    for corner, other in zip(expected["bounds"], actual["bounds"], strict=True):
        assert other == pytest.approx(corner, abs=max(TOLERANCE, size * 1e-5)), where
    for name, bone in expected["bones"].items():
        assert actual["bones"][name]["head"] == pytest.approx(
            bone["head"], abs=max(TOLERANCE, size * 1e-5)), (where, name)
    if weights:
        assert list(actual["weights"]) == list(expected["weights"]), where
        for name, total in expected["weights"].items():
            assert actual["weights"][name] == pytest.approx(total, abs=1e-2), (where, name)


class Run:
    """One source file taken through every stage, with the files each stage wrote."""

    def __init__(self, blender: str, source: Path, root: Path, config_text: str,
                 *, plan_options: tuple[str, ...] = (), export_options: tuple[str, ...] = (),
                 validate: bool = True) -> None:
        config = root / "pipeline.yaml"
        config.write_text(config_text, encoding="utf-8")
        common = ["--blender", blender, "--config", str(config)]
        rooted = ["--output-root", str(root), *common]
        assert main(["extract", str(source), *rooted]) == 0
        self.source_workspace = workspace_of(root, source)
        stage = read(self.source_workspace / "manifest.json")["stages"]["pose_normalization"]
        derived = stage.get("derived_file")
        # Parts of a converted asset are in the workspace of the converted copy.
        self.workspace = root / stage["derived_asset_id"] if derived else self.source_workspace
        plan_path = root / "plan" / "assembly-plan.json"
        assert main(["plan", str(self.workspace), "--target", str(self.workspace),
                     "--output", str(plan_path), "--config", str(config), *plan_options]) == 0
        assert main(["assemble", str(plan_path), *rooted]) == 0
        if validate:
            self.validation_code = main(["validate", str(plan_path), *common])
        assert main(["export", str(plan_path), *common, "--name", "Hero",
                     *export_options]) == 0
        self.plan = read(plan_path)
        export = plan_path.parent / "export"
        self.review_glb = export / "Hero_review.glb"
        self.part_files = sorted((self.workspace / "parts").glob("part-*.*"))
        self.part_files = [path for path in self.part_files if path.suffix != ".json"]
        self.files = {"source": source}
        if derived:
            self.files["converted"] = self.source_workspace / derived
        self.files["assembled"] = plan_path.parent / self.plan["output"]["path"]
        self.files["combined fbx"] = export / "SK_Hero.fbx"
        for index, path in enumerate(self.part_files):
            self.files[f"part {index}"] = path
        self.measured = measure(blender, root / "measured.json", self.files)

    def check(self) -> None:
        """Topology never changes; positions and weights do not after pose conversion."""
        source = self.measured["source"]
        base = self.measured.get("converted", source)
        assert_same_topology(source, base, "converted")
        for name in ("assembled", "combined fbx"):
            assert_same_data(base, self.measured[name], name)
        parts = [self.measured[name] for name in self.measured if name.startswith("part ")]
        assert sum(part["triangles"] for part in parts) == source["triangles"]
        assert sum(part["area"] for part in parts) == pytest.approx(base["area"], rel=1e-4)
        assert glb_triangles(self.review_glb) == source["triangles"]


def test_a_triangle_folded_onto_a_quad_survives_every_stage(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    """Triangulated, it is the same triangle twice: a format that drops one changes the mesh."""
    # Validation asks for review, rightly: three faces meet at two edges.
    run = Run(blender, assets / "humanoid_a_folded.fbx", tmp_path, CATCH_ALL,
              export_options=("--allow-unvalidated",))
    assert run.validation_code == 1
    # Its one open edge is the asset's own, and still not passed: it is the free side
    # of the folded triangle.
    [seam] = run.plan["validation"]["seam_origins"]
    assert seam["origin"] == "source_mesh" and seam["open_edges"]["as_given"] == 1
    assert seam["open_edges"]["at_folds"] == 1
    # The file for the person who reviews draws that edge as one at a fold: a bar of
    # six vertices in pure red after the mesh's own.
    [review] = [entry for entry in run.plan["validation"]["review_files"]
                if entry["check"] == "seams"]
    assert review["file"] == "review/seams.blend"
    review_file = tmp_path / "plan" / review["file"]
    assert hashlib.sha256(review_file.read_bytes()).hexdigest() == review["sha256"]
    counted = tmp_path / "seams.json"
    result = run_blender(blender, str(review_file), "--python-expr", (
        "import bpy, json; "
        "mesh = next(o for o in bpy.data.objects if o.type == 'MESH').data; "
        "colours = [tuple(round(c, 3) for c in item.color) "
        "for item in mesh.color_attributes['open_edges'].data]; "
        f"open({str(counted)!r}, 'w').write(json.dumps("
        "{'fold': mesh['open_edges_fold'], 'asset': mesh['open_edges_asset'], "
        "'other': mesh['open_edges_other'], "
        "'red': colours.count((1.0, 0.0, 0.0, 1.0)), "
        "'white': colours.count((1.0, 1.0, 1.0, 1.0)), 'all': len(colours)}))"))
    assert result.returncode == 0, result.stderr
    drawn = json.loads(counted.read_text(encoding="utf-8"))
    assert {key: drawn[key] for key in ("fold", "asset", "other", "red")} == {
        "fold": 1, "asset": 0, "other": 0, "red": 6}
    assert drawn["white"] == drawn["all"] - 6
    assert run.measured["source"]["triangles"] == 13  # six quads and the folded triangle
    assert run.measured["source"]["non_manifold_edges"] == 2
    assert [path.suffix for path in run.part_files] == [".blend"]
    run.check()
    assert_same_data(run.measured["source"], run.measured["part 0"], "part")


def test_an_assembled_glb_that_loses_a_triangle_stops_the_assembly(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The part record says what the mesh is; the assembled file is held to it."""
    config = tmp_path / "pipeline.yaml"
    config.write_text(CATCH_ALL, encoding="utf-8")
    source = assets / "humanoid_a_folded.fbx"
    rooted = ["--output-root", str(tmp_path), "--blender", blender, "--config", str(config)]
    assert main(["extract", str(source), *rooted]) == 0
    workspace = workspace_of(tmp_path, source)
    record = read(next((workspace / "parts").glob("part-*.json")))
    assert record["schema_version"] == "1.3"
    assert record["geometry"]["triangulated"] == {
        "triangle_count": 13, "boundary_edge_count": 0, "non_manifold_edge_count": 3}
    plan_path = tmp_path / "plan" / "assembly-plan.json"
    assert main(["plan", str(workspace), "--target", str(workspace),
                 "--output", str(plan_path), "--config", str(config)]) == 0
    capsys.readouterr()
    assert main(["assemble", str(plan_path), *rooted, "--format", "glb"]) == 1
    printed = capsys.readouterr()
    assert "does not hold the parts as they were extracted" in printed.out + printed.err
    assert "12 triangles instead of 13" in printed.out + printed.err
    assert read(plan_path)["status"] == "failed"
    assert not list(plan_path.parent.glob("assembly-*.glb"))
    assert main(["assemble", str(plan_path), *rooted]) == 0  # .blend, the default
    assert read(plan_path)["status"] == "assembled"


def test_glb_parts_that_lose_a_triangle_stop_the_extraction(
    blender: str, assets: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text(CATCH_ALL + "  export_format: glb\n", encoding="utf-8")
    source = assets / "humanoid_a_folded.fbx"
    assert main(["extract", str(source), "--output-root", str(tmp_path),
                 "--blender", blender, "--config", str(config)]) == 1
    printed = capsys.readouterr()
    assert "does not hold the mesh that was extracted" in printed.out + printed.err
    assert "12 triangles instead of 13" in printed.out + printed.err
    assert "Set extraction.export_format to blend" in printed.out + printed.err
    assert not list(workspace_of(tmp_path, source).glob("parts/part-*"))


def test_glb_parts_of_an_ordinary_mesh_are_still_accepted(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    run = Run(blender, assets / "humanoid_a.fbx", tmp_path,
              CATCH_ALL + "  export_format: glb\nassembly:\n  export_format: glb\n")
    assert [path.suffix for path in run.part_files] == [".glb"]
    assert run.files["assembled"].suffix == ".glb"
    run.check()
    source = run.measured["source"]
    assert_same_topology(source, run.measured["assembled"], "assembled")
    assert_same_topology(source, run.measured["combined fbx"], "combined fbx")


def test_pose_conversion_keeps_the_mesh_and_later_stages_keep_the_converted_one(
    blender: str, assets: Path, tmp_path: Path
) -> None:
    rules = ("extraction:\n  category_rules:\n"
             "    - {match: body, category: body, applies_to: object}\n"
             "    - {match: sleeve, category: clothing, applies_to: object}\n")
    run = Run(blender, assets / "humanoid_t_sleeve.fbx", tmp_path,
              rules + "pose: {accept_converted: true}\n")
    assert "converted" in run.files and run.validation_code == 0
    run.check()
    moved = run.measured["converted"]["bounds"][1][0] - run.measured["source"]["bounds"][1][0]
    assert abs(moved) > 0.01  # the arms did turn, so equal data would not be a coincidence


def test_an_fbx_6_1_file_goes_through_every_stage(
    blender: str, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The standard importer cannot read this file. The path around it is tested here."""
    run = Run(blender, FBX_61, tmp_path, CATCH_ALL, plan_options=("--allow-unknown-pose",),
              export_options=("--allow-unvalidated",))
    inspection = read(run.source_workspace / "inspection.json")
    assert any("ASCII FBX file (version 6.1)" in warning for warning in inspection["warnings"])
    source = run.measured["source"]
    assert source["triangles"] == 12 and source["positions"] == 8
    assert source["bones"]["Tip"]["parent"] == "Root"
    assert source["weights"] and source["boundary_edges"] == 0
    run.check()
    assert_same_data(source, run.measured["part 0"], "part")


def sample_files() -> list:
    if not SAMPLES:
        return [pytest.param(None, marks=pytest.mark.skip(
            reason="MODULARCHARACTER_SAMPLES is not set."))]
    return [pytest.param(path, id=path.stem) for path in sorted(Path(SAMPLES).glob("*.fbx"))]


@pytest.mark.parametrize("sample", sample_files())
def test_a_real_character_keeps_its_mesh_and_skeleton(
    blender: str, tmp_path: Path, sample: Path
) -> None:
    run = Run(blender, sample, tmp_path, CATCH_ALL + "pose: {accept_converted: true}\n",
              plan_options=("--allow-unknown-pose",), export_options=("--allow-unvalidated",),
              validate=False)
    assert run.measured["source"]["triangles"] > 0 and run.measured["source"]["bones"]
    run.check()
