"""The version of this extension, and what it needs of the pipeline.

The extension is not part of the Python package `modularcharacter` and has a
version of its own. It calls the pipeline as a command and reads what that
prints; `NEEDS` names the version of each thing printed that the extension
relies on. A pipeline is new enough when it prints the same first number and
at least the second (`modularcharacter versions`, docs/RUN.md).
"""
from __future__ import annotations

VERSION = "0.1.0"

# reviews 1.5: `pairs_to_keep` of a request and `decide --keep-pairs`.
# reviews 1.4: the conversion of a garment as a subject.
# reviews 1.3: a plan or an asset workspace listed by itself, `reviews --steps`, the
#   state `clear` (1.2: the stages, the validation's checks, `held_back`, `cancelled`).
# result 1.1: the status `cancelled` of `run --json` and `resume --json`.
# step 1.0: what the single steps print with `--json`.
NEEDS = {"reviews_version": "1.5", "result_version": "1.1", "step_version": "1.0"}
# The commands of the pipeline the extension gives and reads the answer of.
COMMANDS = ("assemble", "decide", "export", "extract", "inspect", "plan", "resume", "reviews",
            "run", "stop", "validate")
