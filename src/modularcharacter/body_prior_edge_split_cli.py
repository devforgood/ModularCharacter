"""Split boundary edges at explicit correspondence sample locations."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_edge_split import (
    BodyPriorEdgeSplitError,
    split_body_prior_boundary_edges,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modularcharacter body-prior-edge-split")
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--split-spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = split_body_prior_boundary_edges(
            mesh_path=args.mesh,
            split_spec_path=args.split_spec,
            output_path=args.output,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Split candidate remains unapproved; continue with body-prior-reconstruct.")
        return 0
    except (BodyPriorEdgeSplitError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
