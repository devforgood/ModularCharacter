"""Simulate the cape bones of exported characters in Unreal Engine and measure the result.

    python tools/try_cape.py --blender <blender> --engine <UE_5.9> <export dir>...

An export dir is what `modularcharacter export` wrote for a character converted with
pose.cape_bones. Unreal imports it into the project in unreal/, builds a physics asset
for the cape, and runs a fixed motion: stand, run, stop, bow, rise, turn about, stand,
or with --motion animation clips put on the character first. Blender compares each frame with the mesh at rest. Mesh and physics asset stay in the
project under /Game/Cape/<name>; result.json and frames to look at go to --output.
See docs/UNREAL_VERIFICATION.md.

This measures and judges nothing: exit code 0 means it ran, 1 that a step failed, 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from verify_unreal import PROJECT, REPO_ROOT, build_project, read, run_blender

BLENDER_SCRIPT = REPO_ROOT / "scripts" / "blender_cape_trial.py"
CLIP_SCRIPT = REPO_ROOT / "scripts" / "blender_clip_motion.py"
UNREAL_SCRIPT = REPO_ROOT / "unreal" / "Scripts" / "cape_trial.py"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("exports", type=Path, nargs="+", help="directories with export.json")
    parser.add_argument("--blender", type=Path, required=True, help="Blender executable")
    parser.add_argument("--engine", type=Path, required=True, help="Unreal Engine directory")
    parser.add_argument("--motion", type=Path, help="play these animation clips instead of the "
                        "scripted motion; for the file see scripts/blender_clip_motion.py")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "data" / "output" / "cape-trial")
    args = parser.parse_args()
    editor = args.engine / "Engine" / "Binaries" / "Win64" / "UnrealEditor-Cmd.exe"
    for path in (args.blender, editor, *(export / "export.json" for export in args.exports),
                 *([args.motion] if args.motion else [])):
        if not path.is_file():
            print(f"error: {path} not found", file=sys.stderr)
            return 2
    works = {args.output.resolve() / read(export / "export.json")["name"]: export.resolve()
             for export in args.exports}
    if len(works) != len(args.exports):
        print("error: two exports have the same name", file=sys.stderr)
        return 2
    for work in works:
        if work.exists() and any(work.iterdir()) and not (work / "job.json").is_file():
            print(f"error: {work} is not an earlier trial; choose another --output",
                  file=sys.stderr)
            return 2
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)

    if problem := build_project(args.engine):
        print(problem, file=sys.stderr)
        return 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        def step(mode: str):
            return list(pool.map(lambda item: run_blender(
                args.blender, BLENDER_SCRIPT, mode, "--work", str(item[0]),
                *(["--export", str(item[1])] if mode == "prepare" else [])), works.items()))

        def clips(work: Path):
            return run_blender(args.blender, CLIP_SCRIPT, "--work", str(work),
                               "--motion", str(args.motion.resolve()))

        for work, failure in zip(works, step("prepare"), strict=True):
            if failure:
                print(f"error: {work.name}:\n{failure}", file=sys.stderr)
                return 1
        for work, failure in zip(works, pool.map(clips, works) if args.motion else (),
                                 strict=bool(args.motion)):
            if failure:
                print(f"error: {work.name}:\n{failure}", file=sys.stderr)
                return 1
        log = args.output.resolve() / "unreal.log"
        with log.open("w", encoding="utf-8", errors="replace") as stream:
            subprocess.run(
                f'"{editor}" "{PROJECT}" -run=pythonscript -script="{UNREAL_SCRIPT.as_posix()}" '
                "-unattended -nosplash -AllowCommandletRendering -stdout", stdout=stream,
                stderr=subprocess.STDOUT, check=False, env={
                    **os.environ,
                    "MODULARCHARACTER_CAPE": json.dumps([work.as_posix() for work in works])})
        for work in works:
            if not (work / "unreal.json").is_file():
                print(f"error: {work.name} was not simulated; see {log}", file=sys.stderr)
                return 1
        for work, failure in zip(works, step("measure"), strict=True):
            if failure:
                print(f"error: {work.name}:\n{failure}", file=sys.stderr)
                return 1

    for work in works:
        result = read(work / "result.json")
        print(f"{work.name}: {result['physics_asset']}")
        print("  phase         longest stretch  edges over 3%  in the body  crossed  legs bare"
              + ("" if args.motion else "  tips back  tips up"))
        for phase, found in result["simulated"]["phases"].items():
            print(f"  {phase:13} {found['largest_change']:14.1%} {found['long_changes']:14}"
                  f" {found['depth_cm']:9.1f} cm {found['crossed']:8} {found['uncovered'] or 0:9.0%}"
                  + ("" if args.motion else f" {found['tips_back_m'] * 100:7.0f} cm"
                     f" {found['tips_up_m'] * 100:5.0f} cm"))
        print(f"  frames to look at: {work}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
