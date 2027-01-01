"""Register an MHR candidate mesh to source-space landmarks."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_registration import (
    BodyPriorRegistrationError,
    register_body_prior_candidate,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modularcharacter body-prior-register",
        description=__doc__,
    )
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--source-landmarks", type=Path, required=True,
                        help="JSON array of trusted source-space landmark records")
    parser.add_argument("--candidate-landmarks", type=Path, required=True,
                        help="JSON array of corresponding MHR candidate-space landmarks")
    parser.add_argument("--output", type=Path, required=True,
                        help="new aligned candidate PLY path")
    parser.add_argument("--max-rms-error", type=float, required=True)
    parser.add_argument("--min-confidence", type=float, default=0.5)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        source_landmarks = json.loads(args.source_landmarks.read_text(encoding="utf-8"))
        candidate_landmarks = json.loads(args.candidate_landmarks.read_text(encoding="utf-8"))
        if not isinstance(source_landmarks, list) or not isinstance(candidate_landmarks, list):
            raise BodyPriorRegistrationError("landmark files must contain JSON arrays")
        report = register_body_prior_candidate(
            source_mesh_path=args.source,
            candidate_mesh_path=args.candidate,
            source_landmarks=source_landmarks,
            candidate_landmarks=candidate_landmarks,
            output_path=args.output,
            max_rms_error=args.max_rms_error,
            min_confidence=args.min_confidence,
        )
        print(json.dumps(report, indent=2, ensure_ascii=False))
        print("Aligned candidate remains unapproved; region transfer is not performed.")
        return 1
    except (BodyPriorRegistrationError, OSError, json.JSONDecodeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
