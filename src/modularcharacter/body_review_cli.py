"""CLI for body-region review requests and hash-bound decisions.

    modularcharacter body-review list <workspace> <report> --source-mesh ... --candidate-mesh ... --topology ...
    modularcharacter body-review decide <workspace> <report> <region> --decision ... --reviewer ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from modularcharacter import __version__
from modularcharacter.core.approval.body_reconstruction_store import (
    decide_body_region_review, list_body_region_reviews,
)
from modularcharacter.core.approval.records import ApprovalError


def _paths(args: argparse.Namespace) -> dict[str, Path]:
    return {
        "report": args.report.expanduser().resolve(),
        "source_mesh": args.source_mesh.expanduser().resolve(),
        "candidate_mesh": args.candidate_mesh.expanduser().resolve(),
        "topology": args.topology.expanduser().resolve(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="modularcharacter body-review", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("list", "decide"):
        command = commands.add_parser(action)
        command.add_argument("workspace", type=Path)
        command.add_argument("report", type=Path)
        command.add_argument("--source-mesh", type=Path, required=True)
        command.add_argument("--candidate-mesh", type=Path, required=True)
        command.add_argument("--topology", type=Path, required=True)
        if action == "decide":
            command.add_argument("region_id")
            command.add_argument("--request-id", required=True)
            command.add_argument("--decision", choices=("approve", "reject", "request-changes"),
                                 required=True)
            command.add_argument("--reviewer", required=True)
            command.add_argument("--comment")
            command.add_argument("--kind", choices=("human", "delegated", "development"),
                                 default="human")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = json.loads(args.report.expanduser().read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise ApprovalError("The body reconstruction report must be a JSON object.")
        paths = _paths(args)
        if args.action == "list":
            requests = list_body_region_reviews(args.workspace, report, paths)
            print(json.dumps({"status": "listed", "requests": requests}, indent=2,
                             ensure_ascii=False))
            return 0 if all(item["state"] in {"approved", "failed"} for item in requests) else 1
        result = decide_body_region_review(
            args.workspace, report, args.region_id, paths, args.request_id, args.decision,
            args.reviewer, __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc).isoformat(),
            __version__, comment=args.comment, kind=args.kind)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (ApprovalError, OSError, json.JSONDecodeError) as error:
        print(json.dumps({"status": "error", "reason": "bad_input", "message": str(error)},
                         indent=2, ensure_ascii=False))
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
