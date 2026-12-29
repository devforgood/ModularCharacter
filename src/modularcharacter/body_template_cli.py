"""`python -m modularcharacter body-template`: a body template for `body-fit` from the
MakeHuman base mesh.

Writes the body as a mesh, its profile with regions and landmarks, the landmarks as a mesh to
look at, and the draft of a `body-fit` request. Runs without Blender. The MakeHuman files are
downloaded by hand and are not part of this repository. See docs/BODY_TEMPLATE.md.
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

from modularcharacter import __version__
from modularcharacter.core.body_template import (
    apply_target, body_obj, build_template, landmarks_obj, profile_of, read_base_mesh,
    region_weights, request_draft,
)
from modularcharacter.core.inspection.files import sha256_file
from modularcharacter.core.jsonfile import write_json

BODY, PROFILE = "template-body.obj", "template-profile.json"
LANDMARKS, DRAFT = "template-landmarks.obj", "fit-request-draft.json"


def target(text: str) -> tuple[Path, float]:
    name, separator, weight = text.rpartition("=")
    try:
        value = float(weight) if separator else 1.0
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text}: FILE or FILE=WEIGHT") from error
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError(f"{text}: the weight must be finite")
    return Path(name if separator else text), value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter body-template", description=__doc__)
    parser.add_argument("base", type=Path, help="MakeHuman's base.obj")
    parser.add_argument("--weights", type=Path, required=True,
                        help="MakeHuman's weights.mixamo.json; the regions come from it")
    parser.add_argument("--target", type=target, action="append", default=[],
                        metavar="FILE[=WEIGHT]",
                        help="a MakeHuman target that shapes the body; may be repeated")
    parser.add_argument("--id", default="makehuman", help="the template's name")
    parser.add_argument("--output-root", type=Path, default=Path("data/output/body-template"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    folder = args.output_root.expanduser().resolve() / args.id
    try:
        if not re.fullmatch(r"\w[\w.-]*", args.id):
            raise ValueError("--id cannot name a folder")
        base, weights = args.base.expanduser().resolve(), args.weights.expanduser().resolve()
        mesh = read_base_mesh(base)
        points, sources = mesh.points, [base, weights]
        used = [f"{path.name} sha256 {sha256_file(path)}" for path in sources]
        for path, weight in args.target:
            path = path.expanduser().resolve()
            points = apply_target(points, path, weight)
            sources.append(path)
            used.append(f"{path.name} x {weight:g} sha256 {sha256_file(path)}")
        if any(path.parent == folder for path in sources):
            raise ValueError("an input lies in the folder the results are written to")
        count = len({index for face in mesh.faces for index in face})
        template = build_template(mesh, points, region_weights(weights, count))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / BODY).write_text(body_obj(template), encoding="utf-8", newline="\n")
        (folder / LANDMARKS).write_text(landmarks_obj(template["landmarks"]), encoding="utf-8",
                                        newline="\n")
        digest = sha256_file(folder / BODY)
        write_json(folder / PROFILE, profile_of(
            template, template_id=args.id, asset_id="asset-" + digest[:16], asset_sha256=digest,
            created_by=f"modularcharacter body-template {__version__}",
            source_reference="MakeHuman (CC0 1.0): " + "; ".join(used)))
        write_json(folder / DRAFT, request_draft(template))
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    height = max(point[2] for point in template["points"])
    print(f"Body template: {args.id}, {height:.3f} m, {len(template['points'])} vertices, "
          f"{len(template['regions'])} regions, {len(template['landmarks'])} landmarks")
    print(f"Profile: {folder / PROFILE}")
    return 0
