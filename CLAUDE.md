# Project rules

## Testing

Full rules: [docs/TESTING.md](docs/TESTING.md).

- Per step: run `ruff check .`, the suite without Blender, and the affected Blender test files. Commit locally; do not push.
- Before a push: run the full Blender suite once, in parallel (`pytest -n 4 --dist loadfile`). Push only if it passes, then check CI.
- Do not edit code, tests, schemas or config while the full suite runs.
- Do not use CI in place of the local full suite.
- Report what was run and what was not.
