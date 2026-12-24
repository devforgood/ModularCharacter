"""The version of this extension, and what it needs of the pipeline.

The extension is not part of the Python package `modularcharacter` and has a
version of its own. It calls the pipeline as a command and reads what that
prints; `NEEDS` names the version of each thing printed that the extension
relies on. A pipeline is new enough when it prints the same first number and
at least the second (`modularcharacter versions`, docs/RUN.md).
"""
from __future__ import annotations

VERSION = "0.1.0"

# reviews 1.2: the stages, the validation's checks, `held_back`, the state `cancelled`.
# result 1.1: the status `cancelled` of `run --json` and `resume --json`.
NEEDS = {"reviews_version": "1.2", "result_version": "1.1"}
# The commands of the pipeline the extension gives.
COMMANDS = ("decide", "inspect", "resume", "reviews", "run", "stop")
