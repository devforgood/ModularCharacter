"""Render character files from the front, side and back, to compare stages by eye.

    python tools/render_views.py --blender <blender executable> --output DIR \\
        source=Hero.fbx assembled=assembly-1234.glb export=export/SK_Hero.fbx

Each argument is a file, optionally with a label before `=`; the label names the
pictures. For every file DIR gets `<label>_front.png`, `<label>_side.png`,
`<label>_back.png` and `<label>.png` with the three side by side, and
`views.json` lists them with the bounds that were drawn.

A review file written by `pose`, `extract` or `validate` (`review/*.blend`) is drawn
with `--color-attribute edge_change`: white where edges kept their length, yellow
towards the limit, red over it, plus `<label>_detail.png` close on the red part.

The pictures show what Blender imports from each file: shape, proportions and
whether textures are connected. They do not judge anything, and they are not
what Unreal will show. Rendering needs a display driver; on a headless server
the tool fails instead of writing empty pictures.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from modularcharacter.adapters.blender.runner import (  # noqa: E402
    BlenderRunError,
    find_blender,
    run_blender_script,
)

EXTENSIONS = {".fbx", ".glb", ".gltf", ".obj", ".blend"}


def labelled(argument: str) -> tuple[str, Path]:
    label, separator, path = argument.partition("=")
    if not separator or re.search(r"[\\/:]", label):  # no label: the = is part of the path
        label, path = "", argument
    file = Path(path).expanduser().resolve()
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", label or file.stem).strip("_") or "file"
    return stem, file


def render(blender: str, files: list[tuple[str, Path]], output: Path, *,
           width: int = 512, height: int = 768, color_attribute: str | None = None,
           timeout_seconds: int = 600) -> dict:
    """Render `files` ((label, path) pairs) into `output` and return what views.json holds."""
    stems = [stem for stem, _ in files]
    if len(set(stems)) != len(stems):
        raise ValueError("Two files would get the same picture names; give them labels.")
    for _, file in files:
        if not file.is_file():
            raise ValueError(f"File not found: {file}")
        if file.suffix.lower() not in EXTENSIONS:
            raise ValueError(f"Unsupported file type: {file.name}")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        job, result = Path(scratch) / "job.json", Path(scratch) / "result.json"
        job.write_text(json.dumps({
            "output_dir": str(output), "width": width, "height": height,
            "color_attribute": color_attribute,
            "files": [{"stem": stem, "file": str(file)} for stem, file in files],
        }), encoding="utf-8")
        run_blender_script(blender, REPO_ROOT / "scripts" / "blender_render_views.py",
                           ["--job", str(job), "--result", str(result)],
                           timeout_seconds=timeout_seconds)
        done = json.loads(result.read_text(encoding="utf-8"))
    empty = [entry["sheet"] for entry in done["files"] if not any(entry["coverage"].values())]
    if empty:
        raise BlenderRunError("Nothing was drawn in " + ", ".join(empty)
                              + "; this Blender cannot render here.")
    (output / "views.json").write_text(json.dumps(done, indent=2, ensure_ascii=False),
                                       encoding="utf-8")
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("files", nargs="+", metavar="[LABEL=]FILE")
    parser.add_argument("--blender", help="Blender executable; default: BLENDER_BIN or PATH")
    parser.add_argument("--output", type=Path, required=True, help="directory for the pictures")
    parser.add_argument("--width", type=int, default=512)
    parser.add_argument("--height", type=int, default=768)
    parser.add_argument("--color-attribute", metavar="NAME",
                        help="draw meshes that have this colour attribute with it instead of "
                             "their textures, and add a close-up of what it marks in red; "
                             "review files use edge_change, intersection or open_edges")
    args = parser.parse_args(argv)
    try:
        done = render(find_blender(args.blender), [labelled(item) for item in args.files],
                      args.output.expanduser().resolve(), width=args.width, height=args.height,
                      color_attribute=args.color_attribute)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except BlenderRunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for entry in done["files"]:
        print(f"{entry['sheet']}: {', '.join(entry['meshes'])}")
        if entry.get("detail"):
            print(f"{entry['detail']['sheet']}: close-up of the vertices marked in red")
    print(f"Pictures: {args.output.expanduser().resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
