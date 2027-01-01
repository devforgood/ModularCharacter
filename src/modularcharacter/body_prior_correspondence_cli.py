"""Resample and pair two explicit boundary polylines."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modularcharacter.core.body_prior_correspondence import (
    BodyPriorLoopCorrespondenceError,
    resample_and_correspond_body_prior_loops,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="modularcharacter body-prior-correspond")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sample-count", type=int)
    args = parser.parse_args(argv)
    try:
        input_path = args.input.expanduser().resolve()
        output_path = args.output.expanduser().resolve()
        if not input_path.is_file():
            raise BodyPriorLoopCorrespondenceError("input JSON must exist")
        if output_path == input_path or output_path.exists():
            raise BodyPriorLoopCorrespondenceError("output must be a new path distinct from input")
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise BodyPriorLoopCorrespondenceError("input must be a JSON object")
        report = resample_and_correspond_body_prior_loops(
            payload.get("loop_a", []),
            payload.get("loop_b", []),
            sample_count=args.sample_count,
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(report, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    except (OSError, UnicodeError, json.JSONDecodeError, BodyPriorLoopCorrespondenceError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
