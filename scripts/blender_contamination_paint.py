"""Pictures for an image model to paint contaminated regions in, and what came back.

Run inside Blender (src/modularcharacter/contamination_inpaint_run.py does that). Action
"prepare": finds the regions of an inspection again and writes, for each asked for, a
close-up without its stain and the mask to paint in. Action "weigh": how paintings of a
region fit what lies around it. The asset's file is only read; nothing is put into it here.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from blender_contamination_repair import (  # noqa: E402
    FromPainting, closeup_of, place_of, prepared, weigh_painting,
)
from blender_face_apply import Refused  # noqa: E402
from blender_face_patch import read, write  # noqa: E402

from modularcharacter.adapters.blender.face_patch import grained  # noqa: E402
from modularcharacter.adapters.blender.keep import CannotCheck  # noqa: E402


def prepare(job: dict) -> dict:
    work, out, made = prepared(job), Path(job["output_dir"]), []
    for number in job["regions"]:
        entry = {"id": number, "refused": None, "center": None, "direction": None,
                 "width": None, "painted_share": None}
        made.append(entry)
        try:
            closeup, drawn = closeup_of(work, place_of(work, number), job["size"])
        except Refused as error:
            entry["refused"] = str(error)
            continue
        camera, mask = closeup.camera, drawn["mask"].astype(float)
        write(str(out / f"region_{number:03d}_input.png"),
              grained(drawn["picture"], mask, job["grain"]))
        write(str(out / f"region_{number:03d}_mask.png"), mask)
        entry.update(center=camera.center.tolist(), direction=camera.toward.tolist(),
                     width=camera.width, painted_share=float(mask.mean()))
    return {"status": "completed", "regions": made}


def weigh(job: dict) -> dict:
    work, found = prepared(job), []
    for item in job["paintings"]:
        entry = {"id": item["id"], "file": item["file"], "refused": None, "fit": None}
        found.append(entry)
        painted = read(item["file"])
        if painted.shape != (job["size"], job["size"], 3):
            entry["refused"] = (f"It is {painted.shape[1]} x {painted.shape[0]} pixels, not "
                                f"{job['size']} x {job['size']}.")
            continue
        try:
            place = place_of(work, item["id"])
            closeup, _ = closeup_of(work, place, job["size"])
            entry["fit"] = weigh_painting(work, place, FromPainting(closeup, painted))
        except Refused as error:
            entry["refused"] = str(error)
    return {"status": "completed", "paintings": found}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, help="not read: the job names the files")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--job", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    job = json.loads(args.job.read_text(encoding="utf-8"))
    try:
        result = {"prepare": prepare, "weigh": weigh}[job["action"]](job)
    except (Refused, CannotCheck) as error:
        result = {"status": "refused", "reason": str(error)}
    args.output.write_text(json.dumps(result), encoding="utf-8")


if __name__ == "__main__":
    main()
