"""Create a bridge between two explicit boundary loops."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_seam import (
    BodyPriorSeamError,
    stitch_body_prior_boundary_loops,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modularcharacter body-prior-seam")
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--seam-spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        report = stitch_body_prior_boundary_loops(
            mesh_path=args.mesh,
            seam_spec_path=args.seam_spec,
            output_path=args.output,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Candidate remains unapproved; run topology and geometric review.")
        return 0
    except (BodyPriorSeamError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
