"""Make a single-mesh segmentation case with reference labels from a character's own objects.

    python tools/segmentation_truth.py data/ground_truth/segmentation/black_maria.json \
        --input path/to/BlackMaria.fbx --output-root data/processed/segmentation-truth

The rule file names the source file and its SHA-256, which label each mesh
object (or object and material) is, which objects are left out and why, and
who decided the labels. The source must match the hash. Written to
<output-root>/<case>/: joined.blend (the derived mesh, source untouched),
truth.json (reference labels, given to `segment-score` only) and join.json.
See docs/SEGMENTATION.md ("정답 라벨과 채점").
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from modularcharacter.adapters.blender.runner import find_blender  # noqa: E402
from modularcharacter.core.inspection.files import sha256_file  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("rules", type=Path)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-root", type=Path,
                        default=ROOT / "data" / "processed" / "segmentation-truth")
    parser.add_argument("--blender", type=Path)
    args = parser.parse_args(argv)
    spec = json.loads(args.rules.read_text(encoding="utf-8"))
    expected = spec["source"]["sha256"]
    found = sha256_file(args.input)
    if found != expected:
        print(f"error: {args.input} has SHA-256 {found}; the rule file is for {expected}.",
              file=sys.stderr)
        return 2
    folder = args.output_root / args.rules.stem
    folder.mkdir(parents=True, exist_ok=True)
    blender = find_blender(args.blender)
    command = [str(blender), "-b", "--factory-startup", "-noaudio", "-P",
               str(ROOT / "scripts" / "blender_join_truth.py"), "--",
               "--input", str(args.input), "--rules", str(args.rules),
               "--blend", str(folder / "joined.blend"), "--truth", str(folder / "truth.json"),
               "--result", str(folder / "join.json")]
    completed = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                               errors="replace")
    result_path = folder / "join.json"
    if completed.returncode != 0 or not result_path.is_file():
        print(completed.stdout[-3000:], completed.stderr[-3000:], sep="\n", file=sys.stderr)
        return 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
