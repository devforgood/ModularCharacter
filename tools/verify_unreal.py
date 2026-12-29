"""Import exported characters into Unreal Engine and compare them with Blender.

    python tools/verify_unreal.py --blender <blender> --engine <UE_5.9> <export dir>...

An export dir is what `modularcharacter export` wrote (it holds export.json).
Blender measures the assembled file each export was made from; Unreal imports the
FBX files into the project in unreal/ and skins them in the same poses; the two are
compared vertex by vertex. Nothing is changed in the export directories. Writes
result.json for each character under --output. See docs/UNREAL_VERIFICATION.md.

Exit codes: 0 every check passed, 1 a check failed or a step did not run, 2 bad input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from modularcharacter.core.export.naming import unreal_name  # noqa: E402
from modularcharacter.core.export.unreal_materials import material_plans  # noqa: E402

PROJECT = REPO_ROOT / "unreal" / "ModularCharVerify.uproject"
BLENDER_SCRIPT = REPO_ROOT / "scripts" / "blender_unreal_check.py"
MOTION_SCRIPT = REPO_ROOT / "scripts" / "blender_motion_check.py"
CLIP_SCRIPT = REPO_ROOT / "scripts" / "blender_clip_motion.py"
UNREAL_SCRIPT = REPO_ROOT / "unreal" / "Scripts" / "import_and_measure.py"
DISTANCE_CM = 0.01
# Unreal stores skin weights in 8 bits by default, which alone moved the posed
# vertices of a character with clean weights by up to 0.064 cm. More than this limit
# means weights the default cannot hold; the manifest's `unreal_import` says so beforehand.
POSED_DISTANCE_CM = 0.1


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def high_precision(manifest: dict, forced: bool | None) -> bool:
    """Whether to import with 16-bit weights: as the export says, unless told otherwise.
    An export that does not say gets Unreal's default."""
    if forced is not None:
        return forced
    return bool((manifest.get("unreal_import") or {}).get("high_precision_skin_weights"))


def eight_bit_prediction(expected: dict, compared: dict) -> dict | None:
    """The largest distance 8-bit weights were calculated to cause, and how far any such
    calculation is from what Unreal did. Only for a character imported with 8 bits."""
    pairs = [(calculated, compared[name][pose["name"]]["largest_distance_cm"])
             for pose in expected["poses"] + expected.get("motion", [])
             for name, calculated in pose.get("eight_bit_distance_cm", {}).items()
             if pose["name"] in compared.get(name, {})]
    return {"calculated_cm": max(calculated for calculated, _ in pairs),
            "largest_difference_cm": round(max(abs(a - b) for a, b in pairs), 5)
            } if pairs else None


def renamed(expected: dict) -> dict[str, dict[str, str]]:
    """Exported names that are different in Unreal, by kind."""
    names = {"bones": set(expected["bones"]),
             "materials": {name for mesh in expected["meshes"].values()
                           for name in mesh["materials"]},
             "morph_targets": {name for mesh in expected["meshes"].values()
                               for name in mesh["morph_targets"]}}
    changed = {}
    for kind, found in names.items():
        given = {name: unreal_name(name, bone=kind == "bones") for name in sorted(found)}
        changed[kind] = {name: new for name, new in given.items() if new != name}
    return changed


def triangle_problem(found: int, meshes: Iterable[dict]) -> str | None:
    """Unreal may have fewer triangles only by those that have no area and collapse."""
    meshes = list(meshes)
    wanted = sum(mesh["triangles"] for mesh in meshes)
    collapsible = sum(mesh["collapsible_triangles"] for mesh in meshes)
    if wanted - collapsible <= found <= wanted:
        return None
    return f"{found} instead of {wanted}, of which Unreal may drop {collapsible} without area"


def judge(expected: dict, unreal: dict, compared: dict, limit: float = DISTANCE_CM,
          posed_limit: float = POSED_DISTANCE_CM, warnings: Sequence[str] = (),
          plans: dict | None = None) -> dict:
    """Every check with the problems it found; an empty list is a pass.

    Names are compared as Unreal writes them; see `renamed` for the difference. `plans`:
    the materials were made from the manifest, and are held to that instead of to what
    the import takes from the FBX file.
    """
    checks: dict[str, list[str]] = {name: [] for name in (
        "bones", "bone_positions", "shared_skeleton", "triangles", "faces",
        "bone_influences", "materials", "material_assigned", "textures", "texture_colour_space",
        "morph_targets", "rest", "poses", "morph_shapes", "combined")}
    checks["import_warnings"] = list(warnings)
    if plans is not None:
        checks["material_inputs"] = []
    if "motion" in expected:
        checks["motion"] = []

    def wanted_textures(name: str) -> list[dict]:
        if plans is None or plans[name]["inputs"] is None:
            return [texture for texture in expected.get("textures", {}).get(name, [])
                    if texture["in_fbx"] and texture["read_by_unreal"]]
        return [{"file": file, "srgb": kind == "colour", "inputs": sorted(
                    key for key, entry in plans[name]["inputs"].items()
                    if entry.get("file") == file)}
                for file, kind in plans[name]["files"].items()]

    def made(label: str, name: str, entry: dict) -> None:
        """A material made from the manifest has every input of its plan and compiles."""
        inputs = set(plans[name]["inputs"]) - {"Emission Strength"}  # one with its colour
        if missing := sorted(inputs - set(entry.get("connected", []))):
            checks["material_inputs"].append(
                f"{label}: nothing is on {', '.join(missing)} of {name}")
        if not entry.get("pixel_shader_instructions"):
            checks["material_inputs"].append(f"{label}: the material for {name} does not compile")

    def materials(label: str, wanted: list[str], found: dict) -> None:
        """Each slot has a material of its own that samples the textures FBX carried."""
        if "material_assets" not in found:  # not measured is not passed
            why = found.get("materials_error", "the import script did not report them")
            for check in ("material_assigned", "textures",
                          *(["material_inputs"] if plans is not None else [])):
                checks[check].append(f"{label}: materials were not measured: {why}")
            return
        slots = {entry["slot"]: entry for entry in found["material_assets"]}
        for name in wanted:
            entry = slots.get(unreal_name(name))
            if entry is None or entry["default"]:
                checks["material_assigned"].append(
                    f"{label}: {name} has " + ("no slot" if entry is None else
                                               f"the engine's {entry['material']}"))
                continue
            if plans is not None and plans[name]["inputs"] is not None:
                made(label, name, entry)
            sampled = {key: texture for texture in entry["textures"]
                       for key in (texture["name"], texture.get("source_file"))}
            for texture in wanted_textures(name):
                file = Path(texture["file"])
                used = sampled.get(file.name) or sampled.get(unreal_name(file.stem))
                if used is None:
                    checks["textures"].append(
                        f"{label}: the material for {name} does not use {texture['file']}")
                elif texture["srgb"] is not None and used["srgb"] != texture["srgb"]:
                    checks["texture_colour_space"].append(
                        f"{label}: {texture['file']} ({', '.join(texture['inputs'])}) is read "
                        + ("as data, not as colour" if texture["srgb"] else
                           "as colour, not as data"))

    def bones(label: str, found: dict) -> None:
        wanted = {unreal_name(name, bone=True): {
            "head": bone["head"],
            "parent": bone["parent"] and unreal_name(bone["parent"], bone=True)}
            for name, bone in expected["bones"].items()}
        if extra := sorted(set(found) - set(wanted)):
            checks["bones"].append(f"{label}: extra bones {', '.join(extra)}")
        if missing := sorted(set(wanted) - set(found)):
            checks["bones"].append(f"{label}: missing bones {', '.join(missing)}")
        for name in sorted(set(wanted) & set(found)):
            if found[name]["parent"] != wanted[name]["parent"]:
                checks["bones"].append(f"{label}: {name} is under {found[name]['parent']}, "
                                       f"not {wanted[name]['parent']}")
            x, y, z = wanted[name]["head"]
            away = max(abs(a - b) for a, b in
                       zip(found[name]["head"], (x * 100, -y * 100, z * 100), strict=True))
            if away > limit:
                checks["bone_positions"].append(f"{label}: {name} is {away:.4f} cm away")

    skeletons = {part["skeleton"] for part in unreal["parts"].values()}
    if len(skeletons) != 1:
        checks["shared_skeleton"].append(f"the parts use {len(skeletons)} skeletons")
    for name, wanted in expected["meshes"].items():
        found = unreal["parts"][name]
        bones(name, found["bones"])
        if problem := triangle_problem(found["triangles"], [wanted]):
            checks["triangles"].append(f"{name}: {problem}")
        # Y flips between the two programs, and the sign of a volume with it. Positions
        # alone do not tell: a mesh turned inside out has every vertex in its place.
        if not found["signed_volume_cm3"] * wanted["signed_volume_cm3"] < 0:
            checks["faces"].append(f"{name}: the faces are inside out")
        if found["bone_influences"] != wanted["bone_influences"]:
            checks["bone_influences"].append(
                f"{name}: {found['bone_influences']} instead of {wanted['bone_influences']}")
        for key in ("materials", "morph_targets"):
            if sorted(found[key]) != sorted(map(unreal_name, wanted[key])):
                checks[key].append(f"{name}: {found[key]} instead of {wanted[key]}")
        materials(name, wanted["materials"], found)
        for pose in expected["poses"] + expected.get("motion", []):
            if name not in pose["meshes"]:
                continue
            kind = ("motion" if "clip" in pose else "morph_shapes" if pose["morphs"]
                    else "poses" if pose["moves"] else "rest")
            measured = compared.get(name, {}).get(pose["name"])
            if measured is None:
                checks[kind].append(f"{name}: {pose['name']} was not measured")
            elif measured["largest_distance_cm"] > (
                    posed_limit if kind in ("poses", "motion") else limit):
                checks[kind].append(
                    f"{name}: {pose['name']}: a vertex is {measured['largest_distance_cm']} cm "
                    f"away, {measured['vertices_over_0.01_cm']} over 0.01 cm")
    if len(unreal["combined"]) != 1:
        checks["combined"].append(f"{len(unreal['combined'])} skeletal meshes instead of 1")
    else:
        combined = unreal["combined"][0]
        bones("combined", combined["bones"])
        if problem := triangle_problem(combined["triangles"], expected["meshes"].values()):
            checks["combined"].append(f"triangles: {problem}")
        volumes = [mesh["signed_volume_cm3"] for mesh in expected["meshes"].values()]
        if not abs(combined["signed_volume_cm3"] + sum(volumes)) <= 0.01 * sum(map(abs, volumes)):
            checks["combined"].append("the faces of a part are inside out")
        morphs = sorted({unreal_name(key) for mesh in expected["meshes"].values()
                         for key in mesh["morph_targets"]})
        if combined["morph_targets"] != morphs:
            checks["combined"].append(f"morph targets {combined['morph_targets']}")
    return checks


def texture_links_not_in_fbx(expected: dict) -> list[str]:
    """Links the export manifest says FBX did not carry; no check looks for them in Unreal."""
    return sorted(f"{material}: {texture['file']} ({', '.join(texture['inputs'])})"
                  for material, textures in expected.get("textures", {}).items()
                  for texture in textures if not texture["in_fbx"])


def texture_links_unreal_ignores(expected: dict) -> list[str]:
    """Links in the FBX file that Unreal's import does not read; to be connected by hand."""
    return sorted(f"{material}: {texture['file']} ({', '.join(texture['inputs'])})"
                  for material, textures in expected.get("textures", {}).items()
                  for texture in textures
                  if texture["in_fbx"] and not texture["read_by_unreal"])


def dropped_triangles(expected: dict, unreal: dict) -> dict[str, int]:
    """Triangles without area that Unreal left out, for each part that lost any."""
    lost = {name: mesh["triangles"] - unreal["parts"][name]["triangles"]
            for name, mesh in expected["meshes"].items()}
    return {name: count for name, count in lost.items() if count}


def changed_files(export: Path, recorded: dict) -> list[str]:
    """Files of the export that are no longer the ones measured, after everything ran."""
    def digest(path: Path) -> str | None:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None

    names = {"export.json": recorded["manifest_sha256"], **recorded["files"]}
    return sorted(f"{name} changed while it was checked" for name, wanted in names.items()
                  if digest(export / name) != wanted)


def import_warnings(log: str, export: Path) -> list[str]:
    """What Interchange warned about the files of one export, such as a discarded bind pose."""
    start = "LogInterchangeEngine: Warning: "
    found = {line.partition(start)[2].strip() for line in log.splitlines() if start in line}
    return sorted(line for line in found if export.as_posix() + "/" in line)


def compression(compared: dict) -> float | None:
    """How far Unreal's default compression of an animation carried a vertex from where the
    keys put it. It is a setting of the animation, not of the character: told, not judged."""
    return max((pose["moved_by_compression_cm"] for mesh in compared.values()
                for pose in mesh.values() if "moved_by_compression_cm" in pose), default=None)


def picture_problems(work: Path, unreal: dict) -> list[str]:
    """Whether the pictures were drawn. What they show is for a person to judge."""
    if "pictures" not in unreal:
        return ["nothing was drawn: "
                + unreal.get("pictures_error", "the import script did not report any")]
    return ([f"{name}: only background from the {view}"
             for name, views in unreal["pictures"].items()
             for view, covered in views.items() if not covered]
            + [f"{name} was not written" for name in unreal["pictures"]
               if not (work / name).is_file()])


def run_blender(blender: Path, script: Path, *arguments: str) -> str | None:
    """Run one Blender step; return the end of its output when it failed."""
    done = subprocess.run(
        [str(blender), "--background", "--factory-startup", "--python-exit-code", "1",
         "--python", str(script), "--", *arguments],
        capture_output=True, text=True, errors="replace", check=False)
    return None if done.returncode == 0 else (done.stdout + done.stderr)[-2000:]


def expect_poses(blender: Path, export: Path, work: Path, motion: Path | None) -> str | None:
    """Have Blender say where every vertex should be; return what went wrong, if anything."""
    places = "--export", str(export), "--work", str(work)
    steps = [(BLENDER_SCRIPT, "measure", *places)]
    if motion:
        steps += [(MOTION_SCRIPT, "prepare", *places),
                  (CLIP_SCRIPT, "--work", str(work), "--motion", str(motion.resolve())),
                  (MOTION_SCRIPT, "expect", *places)]
    return next(filter(None, (run_blender(blender, *step) for step in steps)), None)


def build_project(engine: Path) -> str | None:
    """Build the project's C++ module; return what went wrong, if anything."""
    built = subprocess.run(
        [str(engine / "Engine" / "Build" / "BatchFiles" / "Build.bat"),
         "ModularCharVerifyEditor", "Win64", "Development", f"-Project={PROJECT}",
         "-WaitMutex"], capture_output=True, text=True, errors="replace", check=False)
    return None if built.returncode == 0 else (
        "error: the Unreal project does not build:\n" + built.stdout[-3000:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("exports", type=Path, nargs="+", help="directories with export.json")
    parser.add_argument("--blender", type=Path, required=True, help="Blender executable")
    parser.add_argument("--engine", type=Path, required=True, help="Unreal Engine directory")
    parser.add_argument("--output", type=Path,
                        default=REPO_ROOT / "data" / "output" / "unreal-check")
    precision = parser.add_mutually_exclusive_group()
    precision.add_argument("--high-precision-weights", dest="precise", action="store_true",
                           default=None, help="import with 16-bit skin weights, whatever the "
                           "export's manifest says (unreal_import)")
    precision.add_argument("--default-weights", dest="precise", action="store_false",
                           help="import with Unreal's default 8-bit skin weights, whatever the "
                           "manifest says")
    parser.add_argument("--connect-materials", action="store_true",
                        help="replace the imported materials by ones made from the export's "
                             "manifest (unreal/Scripts/materials.py) and check those")
    parser.add_argument("--pictures", action="store_true",
                        help="also draw the imported parts from the front, side and back, lit "
                             "and as bare base colour, for a person to look at")
    parser.add_argument("--motion", type=Path,
                        help="also put animation clips on the character and compare it while it "
                             "moves; for the file see scripts/blender_clip_motion.py")
    parser.add_argument("--animation-asset", action="append", default=[],
                        help="Unreal asset path of an AnimSequence already imported in the project; repeatable")
    args = parser.parse_args()
    editor = args.engine / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    works: dict[Path, Path] = {}
    plans: dict[Path, dict] = {}
    precise: set[Path] = set()
    for export in args.exports:
        if not (export / "export.json").is_file():
            print(f"error: {export} has no export.json", file=sys.stderr)
            return 2
        work = args.output.resolve() / read(export / "export.json")["name"]
        if work in works:
            print(f"error: two exports are named {work.name}", file=sys.stderr)
            return 2
        works[work] = export.resolve()
        if high_precision(read(export / "export.json"), args.precise):
            precise.add(work)
        if args.connect_materials:
            try:
                plans[work] = material_plans(read(export / "export.json"))
            except ValueError as error:
                print(f"error: {export}: {error}", file=sys.stderr)
                return 2
    for path in (args.blender, editor, *([args.motion] if args.motion else [])):
        if not path.is_file():
            print(f"error: {path} not found", file=sys.stderr)
            return 2
    for work in works:
        if work.exists() and any(work.iterdir()) and not (work / "expected.json").is_file():
            print(f"error: {work} is not an earlier check; choose another --output",
                  file=sys.stderr)
            return 2
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)

    if problem := build_project(args.engine):
        print(problem, file=sys.stderr)
        return 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        failures = list(pool.map(lambda item: expect_poses(
            args.blender, item[1], item[0], args.motion), works.items()))
        for work, failure in zip(works, failures, strict=True):
            if failure:
                print(f"error: Blender could not measure {work.name}:\n{failure}",
                      file=sys.stderr)
                return 1
        # The editor's command line loses quotes inside -script, so paths go this way.
        environment = {**os.environ,
                       "MODULARCHARACTER_CHECK": json.dumps([work.as_posix() for work in works]),
                       "MODULARCHARACTER_HIGH_PRECISION": json.dumps(
                           [work.as_posix() for work in works if work in precise]),
                       "MODULARCHARACTER_CONNECT_MATERIALS": str(int(args.connect_materials)),
                       "MODULARCHARACTER_PICTURES": str(int(args.pictures)),
                       "MODULARCHARACTER_ANIMATIONS": json.dumps(args.animation_asset)}
        log = args.output.resolve() / "unreal.log"
        with log.open("w", encoding="utf-8", errors="replace") as stream:
            subprocess.run(
                f'"{editor}" "{PROJECT}" -run=pythonscript -script="{UNREAL_SCRIPT.as_posix()}" '
                "-unattended -nosplash -stdout "
                # Materials are compiled only where something could be drawn.
                + ("-AllowCommandletRendering -NoTextureStreaming"  # or pictures show small mips
                   if args.connect_materials or args.pictures else "-nullrhi"),
                stdout=stream,
                stderr=subprocess.STDOUT, env=environment, check=False)
        list(pool.map(lambda work: run_blender(
            args.blender, BLENDER_SCRIPT, "compare", "--work", str(work)), works))

    passed = True
    for work in works:
        if not (work / "unreal.json").is_file() or not (work / "compared.json").is_file():
            passed = False
            error = work / "unreal_error.txt"
            print(f"{work.name}: NOT CHECKED; see {error if error.is_file() else log}")
            continue
        unreal, compared = read(work / "unreal.json"), read(work / "compared.json")
        expected = read(work / "expected.json")
        checks = judge(expected, unreal, compared, warnings=import_warnings(
            log.read_text(encoding="utf-8", errors="replace"), works[work]),
            plans=plans.get(work))
        if args.pictures:
            checks["pictures"] = picture_problems(work, unreal)
        checks["export_files"] = changed_files(works[work], expected["export"])
        by_hand = (texture_links_not_in_fbx(expected) + texture_links_unreal_ignores(expected)
                   if work not in plans else sorted(
                       f"{name}: {line}" for name, plan in plans[work].items()
                       for line in plan["by_hand"]))
        result = {"name": work.name, "engine": unreal["engine"],
                  "export_directory": str(works[work]),
                  "export": expected["export"],
                  "texture_links_not_in_fbx": texture_links_not_in_fbx(expected),
                  "texture_links_unreal_ignores": texture_links_unreal_ignores(expected),
                  "materials_from_manifest": args.connect_materials,
                  "connect_by_hand": by_hand,
                  "moved_by_animation_compression_cm": compression(compared),
                  "pictures": unreal.get("pictures", {}),
                  "dropped_triangles": dropped_triangles(expected, unreal),
                  "high_precision_weights": work in precise,
                  "eight_bit_weights": (None if work in precise
                                        else eight_bit_prediction(expected, compared)),
                  "result": "failed" if any(checks.values()) else "passed", "checks": checks,
                  "renamed": renamed(expected),
                  "morph_weight_from_leader": unreal["morph_weight_from_leader"],
                  "distances": compared}
        (work / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        passed &= result["result"] == "passed"
        largest = max(pose["largest_distance_cm"] for mesh in compared.values()
                      for pose in mesh.values())
        print(f"{work.name}: {result['result']}, largest vertex distance {largest} cm, "
              f"{16 if work in precise else 8}-bit weights")
        for name, problems in checks.items():
            print(f"  {name}: {'ok' if not problems else f'{len(problems)} problems'}")
            for problem in problems[:5]:
                print(f"    {problem}")
        if result["pictures"]:
            print(f"  look at {len(result['pictures'])} pictures in {work}")
        if args.motion:
            print("  Unreal's compression of the animation moved a vertex by up to "
                  f"{compression(compared)} cm")
        for link in by_hand:
            print(f"  connect by hand: {link}")
        for name, count in result["dropped_triangles"].items():
            print(f"  {name}: {count} triangles fewer in Unreal")
        for animation in unreal.get("animations", []):
            print(
                f"  animation {animation['asset']}: "
                f"{animation['matched_bone_count']}/{animation['skeleton_bone_count']} bones "
                f"covered ({animation['coverage_ratio']})"
            )
            if animation["missing_bones"]:
                print(f"    missing: {', '.join(animation['missing_bones'])}")
            if animation["unmatched_tracks"]:
                print(f"    unmatched tracks: {', '.join(animation['unmatched_tracks'])}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
