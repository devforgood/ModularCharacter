# Roadmap

Status legend: `[x]` done, `[~]` partially done (see the note on the item), `[ ]` not started.

Defects and documentation gaps found in review are tracked in [Known Issues](KNOWN_ISSUES.md); the items that block a phase are repeated here.

## Phase 0 — Repository foundation
- [x] Create repository and initial documentation.
- [x] Define module boundaries and data-flow.
- [x] Add CI for Python linting and unit tests (`.github/workflows/python-ci.yml`).
- [x] Add schemas and schema validation. `character`, `part` and `inspection-report` schemas are checked by `tests/test_schemas.py`. Configuration validation moves to Phase 2, where the first configuration is introduced.
- [x] Add Blender headless smoke-test workflow. The `blender` CI job runs `tests/test_blender_inspector.py` on a pinned Blender download.
- [x] Choose a single source of truth for dependencies: `pyproject.toml`; `requirements.txt` only installs from it.

## Phase 1 — Asset inspection
- [~] Define supported Blender version and runtime matrix. Blender 4.5.18 LTS is tested on Windows and Linux; other 4.x releases and 5.x are untested (KI-7).
- [x] Build headless import harness for FBX, OBJ, and GLB. `scripts/blender_inspect.py` imports all three into an empty scene.
- [x] Generate JSON inspection reports, validated against `schemas/inspection-report.schema.json`, and convert them into character records (`modularcharacter.core.inspection.record`).
- [x] Detect mesh islands, materials, textures, UVs, armatures, vertex groups, shape keys, actions, and transforms. Remaining gaps are listed in KI-4.
- [x] Move inspection logic that does not need Blender into `src/modularcharacter/core/inspection`, with unit tests.
- [~] Add representative test fixtures with clear redistribution rights. A generated asset (`tests/blender/make_fixture.py`) covers the mechanics; no realistic character asset is available yet (KI-14).
- [ ] Run the [first validation checklist](ASSET_INSPECTOR.md#first-validation-checklist) against a real rigged character asset and record the result (KI-14).

## Phase 2 — Baseline extraction
- [ ] Introduce the pipeline configuration format and validate it (moved from Phase 0).
- [ ] Reconcile the part taxonomy and add nesting to the part schema before writing part records (KI-9, KI-10).
- [ ] Extract already-separated objects.
- [ ] Extract by material assignment.
- [ ] Preserve UVs, material slots, transforms, and provenance.
- [ ] Validate topology and report boundary defects.

## Phase 3 — AI-assisted semantic segmentation
- [ ] Implement multi-view render generation.
- [ ] Evaluate detection and segmentation candidates.
- [ ] Implement model adapter interfaces.
- [ ] Map 2D masks back to mesh surfaces.
- [ ] Add confidence scoring and review outputs.

## Phase 4 — Normalization and rigging
- [ ] Define canonical axes, scale, naming, and A-pose.
- [ ] Inspect and classify source skeletons.
- [ ] Define canonical skeleton mapping.
- [ ] Implement weight transfer and deformation tests.

## Phase 5 — Modular assembly
- [ ] Define part compatibility profiles and attachment anchors.
- [ ] Assemble compatible parts from separate source characters.
- [ ] Detect and repair seam gaps and intersections.
- [ ] Generate assembly validation reports.

## Phase 6 — Unreal Engine integration
- [ ] Define UE 5.9 export presets.
- [ ] Validate skeletal mesh and material imports.
- [ ] Add automated import smoke tests where practical.

## Definition of done

A milestone is complete only when it has:
- reproducible inputs and configuration
- automated tests or a documented validation procedure
- structured logs and output metadata
- license review for new third-party dependencies
- a sample output and known limitations

By this definition Phase 1 is **not** complete: the inspector is implemented and tested, but it has not been run against a real character asset, so there is no sample output and its limitations on real data are unknown.
