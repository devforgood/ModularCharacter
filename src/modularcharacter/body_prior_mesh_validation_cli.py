"""Audit topology of a body-prior composite candidate."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_mesh_validation import (
    BodyPriorMeshValidationError,
    validate_body_prior_mesh_topology,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter body-prior-validate",
        description=__doc__,
    )
    parser.add_argument("--mesh", type=Path, required=True,
                        help="candidate mesh exported as ASCII PLY")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = validate_body_prior_mesh_topology(args.mesh)
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Topology audit is diagnostic only; candidate remains unapproved.")
        return 0 if report["topology"]["topology_valid"] else 1
    except (BodyPriorMeshValidationError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
