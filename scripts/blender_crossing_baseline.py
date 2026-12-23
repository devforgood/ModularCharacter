"""Blender background-mode measurement of where an asset's own parts cut into each other.

Run by `extract` and by `segment --separate` after the part files are written:

    blender --background --python scripts/blender_crossing_baseline.py -- \
        --job job.json --result result.json

The part files are read as `assemble` reads them and measured as `validate` measures
an assembly, so that the two can be compared: what the parts of one asset do to each
other before anything is assembled is the baseline of that asset.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

# Blender's bundled Python does not have this repository installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.crossing import (  # noqa: E402
    Solid,
    measure_crossings,
)
from modularcharacter.adapters.blender.scene import (  # noqa: E402
    load_part_file,
    reset_to_empty_scene,
)


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def main():
    args = arguments()
    job = json.loads(args.job.read_text(encoding="utf-8"))
    reset_to_empty_scene()
    solids = []
    for part in job["parts"]:
        meshes = [obj for obj in load_part_file(Path(part["file"]))
                  if obj.type == "MESH" and obj.data.polygons]
        if len(meshes) != 1:
            raise RuntimeError(f"{part['part_id']}: expected one mesh in the part file, "
                               f"found {len(meshes)}.")
        meshes[0].name = part["part_id"]
        solids.append(Solid(meshes[0]))
    found, _ = measure_crossings(solids)
    args.result.write_text(json.dumps({
        "blender": {"version": bpy.app.version_string},
        "pair_count": len(found),
        "pairs": [pair for pair in found if pair["face_pairs"]],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Measured {len(found)} pairs of {len(solids)} parts.")


if __name__ == "__main__":
    main()
