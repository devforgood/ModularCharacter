"""Rigid parts attached by an anchor, from extraction to FBX, against a real Blender."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from conftest import REPO_ROOT, run_blender
from jsonschema import Draft202012Validator

from modularcharacter.cli import main
from modularcharacter.core.assembly.anchors import bone_frame
from modularcharacter.core.rigging.fingerprint import multiply

pytestmark = pytest.mark.blender

SCHEMAS = REPO_ROOT / "schemas"
MAKE_FIXTURE = REPO_ROOT / "tests" / "blender" / "make_anchor_fixture.py"
MEASURE = REPO_ROOT / "tests" / "blender" / "measure_attachment.py"
RULES = ("extraction:\n  category_rules:\n"
         "    - {match: body, category: body, applies_to: object}\n"
         "    - {match: helmet, category: accessory, applies_to: object}\n"
         "    - {match: buckle, category: accessory, applies_to: object}\n")
HEAD, CHEST = "Bone05", "Bone03"  # of the humanoid fixtures
# On top of the head, turned a quarter about the bone, at half the size.
ON_HEAD = [[0.0, 0.0, 0.5, 0.01], [0.0, 0.5, 0.0, 0.15], [-0.5, 0.0, 0.0, 0.02],
           [0.0, 0.0, 0.0, 1.0]]
IN_FRONT = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, -0.4], [0.0, 0.0, 1.0, 1.3], [0.0, 0.0, 0.0, 1.0]]
CORNERS = [(-0.05, -0.04, -0.03), (0.05, -0.04, -0.03), (0.05, 0.04, -0.03), (-0.05, 0.04, -0.03),
           (-0.05, -0.04, 0.03), (0.05, -0.04, 0.03), (0.07, 0.05, 0.06), (-0.05, 0.04, 0.03)]


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def errors(schema_name: str, document: dict) -> list[str]:
    schema = read(SCHEMAS / schema_name)
    return [error.message for error in Draft202012Validator(schema).iter_errors(document)]


class Setup:
    def __init__(self, root: Path, blender: str, assets: Path) -> None:
        self.root, self.blender = root, blender
        made = run_blender(blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", str(MAKE_FIXTURE), "--", str(root / "props"))
        assert made.returncode == 0, made.stdout + made.stderr
        self.assets = {**{name: assets / f"{name}.fbx" for name in
                          ("humanoid_a", "humanoid_a_cm", "humanoid_a_outfit")},
                       **{name: root / "props" / name for name in
                          ("helmet.blend", "helmet.fbx", "helmet.glb", "buckle.blend")}}
        self.workspaces: dict[tuple[str, str], Path] = {}

    def workspace(self, name: str, part_format: str = "blend") -> Path:
        key = name, part_format
        if key not in self.workspaces:
            source, out = self.assets[name], self.root / f"out_{part_format}"
            config = self.root / f"{part_format}.yaml"
            config.write_text(RULES + f"  export_format: {part_format}\n", encoding="utf-8")
            assert main(["extract", str(source), "--output-root", str(out),
                         "--blender", self.blender, "--config", str(config)]) == 0
            self.workspaces[key] = out / (
                "asset-" + hashlib.sha256(source.read_bytes()).hexdigest()[:16])
        return self.workspaces[key]

    def part(self, name: str, part_format: str = "blend") -> str:
        [entry] = read(self.workspace(name, part_format) / "character.json")["parts"]
        return entry["part_id"]

    def skeleton(self, character: str = "humanoid_a") -> dict:
        workspace = self.workspace(character)
        [entry] = read(workspace / "character.json")["skeleton_profiles"]
        return read(workspace / entry["record"])

    def anchors(self, label: str, *anchors: dict, character: str = "humanoid_a") -> Path:
        document = {"schema_version": "1.0", "anchors": list(anchors),
                    "target_skeleton_profile_id": self.skeleton(character)["skeleton_profile_id"]}
        assert errors("attachment-anchors.schema.json", document) == []
        path = self.root / "anchors" / f"{label}.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def plan(self, label: str, workspaces: list[Path], anchors: Path | None,
             character: str = "humanoid_a") -> tuple[int, Path]:
        path = self.root / "plans" / label / "assembly-plan.json"
        code = main(["plan", *map(str, workspaces), "--target", str(self.workspace(character)),
                     "--output", str(path), *(["--anchors", str(anchors)] if anchors else [])])
        if path.is_file():
            assert errors("assembly-plan.schema.json", read(path)) == []
        return code, path

    def assemble(self, path: Path, *extra: str) -> int:
        roots = sorted({str(workspace) for workspace in self.workspaces.values()})
        code = main(["assemble", str(path), "--blender", self.blender, *extra,
                     *(option for root in roots for option in ("--workspace", root))])
        assert errors("assembly-plan.schema.json", read(path)) == []
        return code

    def measured(self, file: Path, bone: str) -> dict:
        """What Blender finds in a file, by a script that shares nothing with the tool."""
        out = file.parent / f"{file.stem}.measured.json"
        done = run_blender(self.blender, "--factory-startup", "--python-exit-code", "1",
                           "--python", str(MEASURE), "--", str(file), bone, str(out))
        assert done.returncode == 0, done.stdout + done.stderr
        found = read(out)
        out.unlink()
        return found


@pytest.fixture(scope="module")
def setup(blender: str, assets: Path, tmp_path_factory: pytest.TempPathFactory) -> Setup:
    return Setup(tmp_path_factory.mktemp("anchors"), blender, assets)


def placed_corners(setup: Setup, transform: list, bone: str | None,
                   character: str = "humanoid_a") -> list[tuple]:
    """Where the fixture's corners belong, from the numbers alone."""
    matrix = transform
    if bone is not None:
        rest = next(entry["rest_matrix"] for entry in setup.skeleton(character)["bones"]
                    if entry["name"] == bone)
        matrix = multiply(bone_frame(rest), transform)
    return [tuple(sum(matrix[row][k] * value for k, value in enumerate((*corner, 1.0)))
                  for row in range(3)) for corner in CORNERS]


def farthest(points, others) -> float:
    def one_way(these, those) -> float:
        return max(min(sum((a - b) ** 2 for a, b in zip(p, q, strict=True)) for q in those)
                   for p in these) ** 0.5
    return max(one_way(points, others), one_way(others, points))


@pytest.fixture(scope="module")
def dressed(setup: Setup) -> Path:
    """Body, helmet and buckle, taken through every stage under the default policy."""
    anchors = setup.anchors(
        "dressed",
        {"part_id": setup.part("helmet.blend"), "bone": HEAD, "space": "bone",
         "transform": ON_HEAD, "note": "crown of the head"},
        {"part_id": setup.part("buckle.blend"), "bone": CHEST, "space": "scene",
         "transform": IN_FRONT})
    code, path = setup.plan("dressed", [setup.workspace(name) for name in
                                        ("humanoid_a", "helmet.blend", "buckle.blend")], anchors)
    assert code == 0
    assert setup.assemble(path) == 0
    return path


def test_anchored_parts_are_assembled_validated_and_exported(
    setup: Setup, dressed: Path
) -> None:
    helmet, buckle = setup.part("helmet.blend"), setup.part("buckle.blend")
    plan = read(dressed)
    assert plan["policy"]["experimental_override"] is False
    assert plan["anchor_source"]["file_name"] == "dressed.json"
    parts = {part["part_id"]: part for part in plan["assembly"]["parts"]}
    assert [part["part_id"] for part in plan["assembly"]["parts"]] == plan["assembly"]["order"]
    assert parts[helmet]["attachment"]["bone"] == HEAD
    # Left over from another rig, it would have pulled half the helmet to the hips.
    assert parts[helmet]["attachment"]["dropped_vertex_groups"] == ["Bone01"]
    assert parts[buckle]["attachment"]["bone"] == CHEST
    assert "attachment" not in parts[setup.part("humanoid_a")]

    assert main(["validate", str(dressed), "--blender", setup.blender]) == 0
    plan = read(dressed)
    assert errors("assembly-plan.schema.json", plan) == []
    checks = plan["validation"]
    assert plan["status"] == "validated" and checks["attachments"] == "passed"
    assert checks["measurements"]["attachments"][helmet]["bone"] == HEAD

    assert main(["export", str(dressed), "--blender", setup.blender, "--name", "Hero"]) == 0
    directory = dressed.parent / "export"
    manifest = read(directory / "export.json")
    assert errors("export-manifest.schema.json", manifest) == []
    assert manifest["schema_version"] == "1.12" and manifest["validated"] is True
    exported = {part["part_id"]: part for part in manifest["parts"]}
    assert exported[setup.part("humanoid_a")]["anchor"] is None
    assert exported[helmet]["anchor"]["bone"] == HEAD

    for part_id, bone, corners in (
            (helmet, HEAD, placed_corners(setup, ON_HEAD, HEAD)),
            (buckle, CHEST, placed_corners(setup, IN_FRONT, None))):
        name = exported[part_id]["mesh_name"]
        for file in (exported[part_id]["file"], manifest["combined"]["file"]):
            found = setup.measured(directory / file, bone)
            assert found["bones"] == 19 and found["armatures"] == 1
            mesh = found["meshes"][name]
            assert set(mesh["weights"]) == {bone}
            assert mesh["weights"][bone] == pytest.approx([1.0, 1.0])
            assert farthest(mesh["points"], corners) < 1e-4, (file, name)
            # Turned with its bone, the prop keeps its shape and goes where the bone goes.
            assert farthest(mesh["turned"], mesh["expected"]) < 1e-4
            assert farthest(mesh["turned"], mesh["points"]) > 0.01
    # The mesh is the one that was given: its shape key is still there.
    found = setup.measured(directory / exported[helmet]["file"], HEAD)
    assert found["meshes"][exported[helmet]["mesh_name"]]["shape_keys"] == ["Basis", "Plume"]


def test_without_an_anchor_nothing_is_assembled(
    setup: Setup, capsys: pytest.CaptureFixture
) -> None:
    workspaces = [setup.workspace(name) for name in ("humanoid_a", "helmet.blend", "buckle.blend")]
    code, path = setup.plan("bare", workspaces, None)
    plan = read(path)
    assert code == 1 and plan["status"] == "rejected"
    codes = {entry["part_id"]: entry["reason_codes"] for entry in plan["parts"]}
    assert "not_rigged" in codes[setup.part("helmet.blend")]
    # The buckle hung on a bone where it came from. That is not taken for an anchor.
    assert "rigid_attachment_unsupported" in codes[setup.part("buckle.blend")]
    assert setup.assemble(path) == 2
    assert "only a planned assembly" in capsys.readouterr().err
    assert [file.name for file in path.parent.iterdir()] == ["assembly-plan.json"]

    # One anchor of the two that are needed is not enough either.
    one = setup.anchors("one", {"part_id": setup.part("helmet.blend"), "bone": HEAD,
                                "space": "bone", "transform": ON_HEAD})
    assert setup.plan("one", workspaces, one)[0] == 1


@pytest.mark.parametrize("source, part_format, assembly_format", [
    ("helmet.fbx", "fbx", "fbx"), ("helmet.glb", "glb", "glb"), ("helmet.blend", "glb", "blend"),
    ("helmet.blend", "fbx", "glb"), ("buckle.blend", "fbx", "blend"),
])
def test_the_file_format_does_not_move_the_part(
    setup: Setup, source: str, part_format: str, assembly_format: str
) -> None:
    part_id = setup.part(source, part_format)
    record = read(setup.workspace(source, part_format) / "parts" / f"{part_id}.json")
    label = f"{source}-{part_format}-{assembly_format}"
    anchors = setup.anchors(label, {"part_id": part_id, "bone": HEAD, "space": "bone",
                                    "transform": ON_HEAD})
    code, path = setup.plan(label, [setup.workspace("humanoid_a"),
                                    setup.workspace(source, part_format)], anchors)
    assert code == 0
    assert setup.assemble(path, "--format", assembly_format) == 0
    assert main(["validate", str(path), "--blender", setup.blender]) == 0
    # Which coordinates are the part's own is what its record says.
    low, high = (record["geometry"]["bounds_local"][side] for side in ("min", "max"))
    assert [high[axis] - low[axis] for axis in range(3)] == pytest.approx([0.12, 0.09, 0.09],
                                                                         abs=1e-4)
    output = path.parent / read(path)["output"]["path"]
    mesh = setup.measured(output, HEAD)["meshes"][part_id]
    assert farthest(mesh["points"], placed_corners(setup, ON_HEAD, HEAD)) < 1e-4


def test_a_rig_in_centimetres_takes_the_same_anchor(setup: Setup) -> None:
    """The anchor is in scene units whatever the armature is scaled by."""
    part_id = setup.part("helmet.blend")
    anchors = setup.anchors("cm", {"part_id": part_id, "bone": HEAD, "space": "bone",
                                   "transform": ON_HEAD}, character="humanoid_a_cm")
    code, path = setup.plan("cm", [setup.workspace("humanoid_a_cm"),
                                   setup.workspace("helmet.blend")], anchors, "humanoid_a_cm")
    assert code == 0 and setup.assemble(path) == 0
    assert main(["validate", str(path), "--blender", setup.blender]) == 0
    assert main(["export", str(path), "--blender", setup.blender, "--name", "Hero"]) == 0
    mesh = setup.measured(path.parent / "export" / "SK_Hero_Accessory01.fbx",
                          HEAD)["meshes"]["SK_Hero_Accessory01"]
    assert farthest(mesh["points"], placed_corners(setup, ON_HEAD, HEAD)) < 2e-4


def test_an_edited_plan_is_refused(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    anchors = setup.anchors("edited", {"part_id": setup.part("helmet.blend"), "bone": HEAD,
                                       "space": "bone", "transform": ON_HEAD})
    code, path = setup.plan("edited", [setup.workspace("humanoid_a"),
                                       setup.workspace("helmet.blend")], anchors)
    assert code == 0
    plan = read(path)
    entry = next(e for e in plan["parts"] if e["anchor"])
    entry["local_transform"][0][3] += 0.1
    path.write_text(json.dumps(plan), encoding="utf-8")
    assert setup.assemble(path) == 2
    assert "not where its anchor puts it" in capsys.readouterr().err

    # An anchor written into the plan for a skinned part: the file itself is looked at.
    code, path = setup.plan("smuggled", [setup.workspace(name) for name in (
        "humanoid_a", "humanoid_a_outfit", "helmet.blend")], anchors)
    assert code == 0
    plan = read(path)
    outfit = setup.part("humanoid_a_outfit")
    skinned = next(e for e in plan["parts"] if e["part_id"] == outfit)
    rigid = next(e for e in plan["parts"] if e["anchor"])
    for key in ("anchor", "attachment_anchor", "compatibility_class", "local_transform"):
        skinned[key] = rigid[key]
    path.write_text(json.dumps(plan), encoding="utf-8")
    assert setup.assemble(path) == 1
    failed = read(path)
    assert failed["status"] == "failed" and failed["output"] is None
    assert f"{outfit}: an anchor was given, but an armature deforms the mesh" in failed["error"]


def test_an_anchored_part_that_cuts_into_the_body_needs_review(setup: Setup) -> None:
    into_body = [[1.0, 0.0, 0.0, 0.15], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 1.2],
                 [0.0, 0.0, 0.0, 1.0]]
    anchors = setup.anchors("inside", {"part_id": setup.part("helmet.blend"), "bone": CHEST,
                                       "space": "scene", "transform": into_body})
    code, path = setup.plan("inside", [setup.workspace("humanoid_a"),
                                       setup.workspace("helmet.blend")], anchors)
    assert code == 0 and setup.assemble(path) == 0
    assert main(["validate", str(path), "--blender", setup.blender]) == 1
    checks = read(path)["validation"]
    assert checks["intersections"] == "needs_review" and checks["attachments"] == "passed"


def test_anchor_files_that_cannot_be_used(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    workspaces = [setup.workspace("humanoid_a"), setup.workspace("helmet.blend")]

    def refused(anchors: Path) -> str:
        code, path = setup.plan("refused", workspaces, anchors)
        assert code == 2 and not path.exists()
        return capsys.readouterr().err

    assert "not found" in refused(tmp_path / "none.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    assert "cannot be used" in refused(broken)
    good = {"part_id": setup.part("helmet.blend"), "bone": HEAD, "space": "bone",
            "transform": ON_HEAD}
    assert "part-nobody" in refused(setup.anchors("stray", {**good, "part_id": "part-nobody"}))
    other = setup.anchors("other", good)
    document = read(other)
    document["target_skeleton_profile_id"] = "skeleton-of-someone-else"
    other.write_text(json.dumps(document), encoding="utf-8")
    assert "it is for skeleton skeleton-of-someone-else" in refused(other)


def test_run_takes_anchors_and_stops_without_them(
    setup: Setup, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text(RULES, encoding="utf-8")
    command = ["run", str(setup.assets["humanoid_a"]), str(setup.assets["helmet.blend"]),
               "--name", "Hero", "--output-root", str(tmp_path / "out"),
               "--blender", setup.blender, "--config", str(config)]

    def report() -> tuple[dict, Path]:
        path = max((tmp_path / "out" / "runs").glob("*/run-report.json"),
                   key=lambda found: found.stat().st_mtime)
        assert errors("run-report.schema.json", read(path)) == []
        return read(path), path.parent

    assert main(command) == 1
    bare, _ = report()
    assert bare["status"] == "failed" and bare["stopped_at"] == "plan"
    assert bare["attachment_anchors"] is None
    # What the anchor file has to name is in the step it asks for.
    helmet, skeleton = setup.part("helmet.blend"), setup.skeleton()["skeleton_profile_id"]
    [step] = bare["next_steps"]
    assert helmet in step and skeleton in step and "--anchors FILE" in step

    good = {"part_id": helmet, "bone": HEAD, "space": "bone", "transform": ON_HEAD}
    # For a part that is not there, or a bone that is not: known at the plan, not guessed around.
    stray = setup.anchors("run-stray", {**good, "part_id": "part-nobody"})
    assert main([*command, "--anchors", str(stray)]) == 1
    failed, _ = report()
    assert failed["stopped_at"] == "plan" and "part-nobody" in failed["stages"][3]["findings"][0]
    nowhere = setup.anchors("run-nowhere", {**good, "bone": "NoSuchBone"})
    assert main([*command, "--anchors", str(nowhere)]) == 1
    failed, _ = report()
    assert failed["stopped_at"] == "plan"
    assert any("anchor_bone_unknown" in step for step in failed["next_steps"])

    anchors = setup.anchors("run", good)
    assert main([*command, "--anchors", str(anchors)]) == 0
    done, folder = report()
    assert done["status"] == "completed" and done["run_id"] != bare["run_id"]
    assert done["attachment_anchors"] == {
        "file_name": "run.json", "sha256": hashlib.sha256(anchors.read_bytes()).hexdigest()}
    plan = read(tmp_path / "out" / done["plan"])
    assert plan["anchor_source"] == done["attachment_anchors"]
    exported = (tmp_path / "out" / done["plan"]).parent / "export" / "SK_Hero_Accessory01.fbx"
    mesh = setup.measured(exported, HEAD)["meshes"]["SK_Hero_Accessory01"]
    assert set(mesh["weights"]) == {HEAD}
    assert farthest(mesh["points"], placed_corners(setup, ON_HEAD, HEAD)) < 1e-4

    # Again from its report: the same anchors, the assembly kept.
    capsys.readouterr()
    assert main(["resume", str(folder)]) == 0
    again, same = report()
    assert same == folder and again["attachment_anchors"] == done["attachment_anchors"]
    assert any("not assembled again" in text for text in again["stages"][4]["findings"])
