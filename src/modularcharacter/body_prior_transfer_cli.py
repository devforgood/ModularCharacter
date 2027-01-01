"""Append explicitly labelled incomplete-region faces to a source PLY."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_transfer import (
    BodyPriorTransferError,
    build_region_transfer_candidate,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter body-prior-transfer",
        description=__doc__,
    )
    parser.add_argument("--source", type=Path, required=True,
                        help="source mesh exported as ASCII PLY")
    parser.add_argument("--aligned-candidate", type=Path, required=True,
                        help="MHR candidate already aligned to source landmark space")
    parser.add_argument("--region-mask", type=Path, required=True,
                        help="hash-bound JSON with region statuses and per-face region IDs")
    parser.add_argument("--output", type=Path, required=True,
                        help="new composite candidate PLY path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = build_region_transfer_candidate(
            source_mesh_path=args.source,
            aligned_candidate_path=args.aligned_candidate,
            region_mask_path=args.region_mask,
            output_path=args.output,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Composite candidate remains unapproved; boundary stitching is not performed.")
        return 1
    except (BodyPriorTransferError, OSError, json.JSONDecodeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
