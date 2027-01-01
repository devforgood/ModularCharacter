"""Discover candidate boundary loops without modifying a mesh."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_boundary import (
    BodyPriorBoundaryError,
    discover_body_prior_boundary_loops,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modularcharacter body-prior-boundary")
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    try:
        report = discover_body_prior_boundary_loops(args.mesh)
        rendered = json.dumps(report, indent=2, ensure_ascii=False)
        if args.output:
            output = args.output.expanduser().resolve()
            mesh = args.mesh.expanduser().resolve()
            if output == mesh or output.exists():
                raise BodyPriorBoundaryError("output must be a new path distinct from the mesh")
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(rendered + "\n")
        print(rendered)
        print("Discovered loops are suggestions only; no approval or mesh edits were made.")
        return 0
    except (BodyPriorBoundaryError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
