"""Reconstruct a seam from a hash-bound boundary edge split manifest."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_reconstruction import (
    BodyPriorReconstructionError,
    reconstruct_body_prior_seam,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modularcharacter body-prior-reconstruct")
    parser.add_argument("--split-mesh", type=Path, required=True)
    parser.add_argument("--split-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-gap", type=float, required=True)
    args = parser.parse_args(argv)
    try:
        report = reconstruct_body_prior_seam(
            split_mesh_path=args.split_mesh,
            split_manifest_path=args.split_manifest,
            output_path=args.output,
            max_gap=args.max_gap,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Candidate remains unapproved; run body-prior-validate and Blender review.")
        return 0
    except (BodyPriorReconstructionError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
