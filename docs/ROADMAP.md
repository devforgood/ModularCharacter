# Roadmap

Status legend: `[x]` done, `[~]` partially done (see the note on the item), `[ ]` not started.

Defects and documentation gaps found in review are tracked in [Known Issues](KNOWN_ISSUES.md); the items that block a phase are repeated here.

## Phase 0 — Repository foundation
- [x] Create repository and initial documentation.
- [x] Define module boundaries and data-flow.
- [x] Add CI for Python linting and unit tests (`.github/workflows/python-ci.yml`).
- [x] Add schemas and schema validation. `character`, `part` and `inspection-report` schemas are checked by `tests/test_schemas.py`. Configuration validation moves to Phase 2, where the first configuration is introduced.
- [~] Add Blender headless smoke-test workflow. `tests/test_blender_inspector.py` passes locally on Blender 4.5.18; the `blender` CI job that runs it has not had its first run on GitHub yet.
- [x] Choose a single source of truth for dependencies: `pyproject.toml`; `requirements.txt` only installs from it.

## Phase 1 — Asset inspection
- [~] Define supported Blender version and runtime matrix. Blender 4.5.18 LTS is the tested version; other 4.x releases and 5.x are untested.
- [x] Build headless import harness for FBX, OBJ, and GLB. `scripts/blender_inspect.py` imports all three into an empty scene, covered by the Blender tests.
- [~] Generate JSON inspection reports. Reports are written and validated against `schemas/inspection-report.schema.json`; converting a report into a character record is not defined yet (KI-2).
- [~] Detect mesh islands, materials, UVs, armatures, vertex groups, and transforms. Implemented; rotation is unreliable for glTF imports (KI-3), island and boundary counts are misleading for glTF (KI-13), and several fields listed in [Pipeline Stage 1](PIPELINE.md#stage-1--inspection) are not collected yet (KI-4).
- [~] Add representative test fixtures with clear redistribution rights. A generated cube-and-two-bone asset (`tests/blender/make_fixture.py`) covers the mechanics; no realistic character asset is available yet.
- [ ] Validate the Phase 2 configuration format once it exists (moved from Phase 0).
- [ ] Move reusable inspection logic into `src/modularcharacter/core/inspection` and cover it with unit tests. The package is currently an empty namespace.
- [ ] Run the [first validation checklist](ASSET_INSPECTOR.md#first-validation-checklist) against a real rigged character asset and record the result. Only the generated fixture has been inspected so far.

## Phase 2 — Baseline extraction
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

By this definition Phase 1 is **not** complete: the inspector has automated tests, but no validation run against a real character asset and no sample output.
