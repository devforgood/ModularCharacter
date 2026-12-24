"""The setup check from a terminal, before ComfyUI is ever started.

    python check.py                 the settings.json beside this file
    python check.py <settings.json> another settings file
    python check.py --json          the result as one JSON object

Any Python 3.10 or newer will do (the pipeline's, ComfyUI's, the system's): the
check uses the standard library only and starts the Python the settings name
by itself. It prints, in Korean, the same checks the panel's "설정 점검" shows,
except what only ComfyUI knows (the addresses it listens on). Exit code 0 when
no check is a problem, 1 when one is, 2 when the command line cannot be read.

It changes no setting and installs nothing. What it starts and touches is
said at the head of `setup_check.py`.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from pathlib import Path


def _package():
    """This folder as a package, whatever it is called where it was copied to.
    The folder's own files are kept from being found as modules of their own."""
    here = Path(os.path.abspath(__file__)).parent
    sys.path[:] = [entry for entry in sys.path
                   if os.path.abspath(entry or os.getcwd()) != str(here)]
    sys.path.insert(0, str(here.parent))
    return importlib.import_module(here.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check.py",
        description="Check the settings of the ModularCharacter review extension "
                    "without ComfyUI.")
    parser.add_argument("settings", nargs="?", type=Path,
                        help="a settings file; default: settings.json beside this file, or "
                             "the file MODULARCHARACTER_REVIEW_SETTINGS names")
    parser.add_argument("--json", action="store_true",
                        help="print the result as one JSON object")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # A console that cannot show a character shows a mark in its place.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    package = _package()
    setup_check = importlib.import_module(package.__name__ + ".setup_check")
    environ = dict(os.environ)
    if args.settings is not None:
        environ[setup_check.PREFIX + "SETTINGS"] = str(args.settings.expanduser().absolute())
    result = setup_check.run(environ=environ)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("\n".join(setup_check.lines(result)))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
