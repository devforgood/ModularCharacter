# Development Guide

## Prerequisites

- Python 3.10 or newer for the package, tests, and lint. CI runs Python 3.11.
- Blender 4.x for running `scripts/blender_inspect.py`. Blender is not needed for the unit tests. The exact supported versions are not pinned yet (see [Roadmap](ROADMAP.md), Phase 1).

## Setup

From the repository root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

`pyproject.toml` is what CI installs from. `requirements.txt` lists the same packages and is kept only for convenience; if the two disagree, `pyproject.toml` wins.

## Checks

Run the same checks as CI before pushing:

```powershell
python -m py_compile scripts/blender_inspect.py
ruff check .
pytest
```

CI (`.github/workflows/python-ci.yml`) runs these three steps on every push and pull request to `main`.

What the checks do not cover: nothing runs the Blender script. A change to `scripts/blender_inspect.py` must be verified by hand with the commands in the [Asset Inspector Quickstart](ASSET_INSPECTOR.md) until a Blender smoke test exists.

## Two Python runtimes

The repository has code for two different interpreters:

| Location | Runs in | May import |
|---|---|---|
| `src/modularcharacter/` | Your virtual environment | Declared dependencies only; never `bpy` |
| `scripts/blender_*.py` | Blender's bundled Python | `bpy`, `mathutils`, and the standard library only |

Blender's Python does not see the virtual environment, so Blender scripts cannot rely on `pydantic`, `PyYAML`, or the installed `modularcharacter` package unless the script adds `src/` to `sys.path` itself. Keep logic that does not need `bpy` in `src/` so it can be unit-tested without Blender.

## Local data

Source assets, reports, and model weights stay out of git:

- `data/input/`, `data/processed/`, `data/output/` and `models/` are ignored. Create them locally as needed.
- 3D and image file types (`*.fbx`, `*.glb`, `*.png`, ...) are ignored everywhere in the repository.
- Any other path under `data/` is **not** ignored. Write inspection reports under `data/output/`.

Do not commit an asset, texture, or model weight unless its license clearly allows redistribution; see [AI model policy](AI_MODELS.md).

## Documentation

When behavior changes, update in the same change:

- [Asset Inspector Quickstart](ASSET_INSPECTOR.md) if the command line or report contents changed.
- [Roadmap](ROADMAP.md) checkboxes, using `[~]` with a note for partial work.
- [Known Issues](KNOWN_ISSUES.md): remove fixed entries, add newly found ones.
