"""Validate an MHR candidate bundle and emit a non-approval review report."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_candidate import (
    BodyPriorCandidateError,
    validate_body_prior_candidate,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter body-prior-candidate",
        description=__doc__,
    )
    parser.add_argument("--fit-result", type=Path, required=True,
                        help="the MHR fit-result sidecar JSON")
    parser.add_argument("--source", type=Path, required=True,
                        help="the original source mesh")
    parser.add_argument("--template", type=Path, required=True,
                        help="the body template profile used for fitting")
    parser.add_argument("--artifact-root", type=Path, required=True,
                        help="directory containing the candidate mesh URI")
    parser.add_argument("--output", type=Path, required=True,
                        help="path for the generated review report JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = validate_body_prior_candidate(
            args.fit_result, args.source, args.template, args.artifact_root
        )
        output = args.output.expanduser().resolve()
        protected_paths = {
            args.fit_result.expanduser().resolve(),
            args.source.expanduser().resolve(),
            args.template.expanduser().resolve(),
            (args.artifact_root.expanduser().resolve()
             / Path(*report["candidate"]["file"].split("/"))).resolve(),
        }
        if output in protected_paths:
            raise BodyPriorCandidateError(
                "review report output must not overwrite an input or candidate artifact"
            )
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print("Body prior candidate: needs_review (not approval-ready)")
        print(f"Validated candidate: {report['candidate']['file']}")
        print(f"Review report: {output}")
        return 1
    except (BodyPriorCandidateError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
