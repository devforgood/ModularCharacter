# Roadmap

Status legend: `[x]` done, `[~]` partially done (see the note on the item), `[ ]` not started.

Defects and documentation gaps found in review are tracked in [Known Issues](KNOWN_ISSUES.md); the items that block a phase are repeated here.

## Phase 0 — Repository foundation
- [x] Create repository and initial documentation.
- [x] Define module boundaries and data-flow.
- [x] Add CI for Python linting and unit tests (`.github/workflows/python-ci.yml`).
- [~] Add schemas and configuration validation. Draft `character` and `part` schemas exist; nothing validates against them yet, and there is no `config/` directory or configuration format.
- [ ] Add Blender headless smoke-test workflow. CI only byte-compiles `scripts/blender_inspect.py`; the script has never been executed in CI.
- [ ] Choose a single source of truth for dependencies (`pyproject.toml` vs `requirements.txt`).

## Phase 1 — Asset inspection
- [~] Define supported Blender version and runtime matrix. The quickstart states Blender 4.x, but no version has been pinned or tested in CI.
- [~] Build headless import harness for FBX, OBJ, and GLB. `scripts/blender_inspect.py` imports all three into an empty scene; this has not been verified in Blender or covered by a test yet (KI-1, KI-7).
- [~] Generate JSON inspection reports. Reports are written, but their structure does not match `schemas/character.schema.json` and has no schema of its own (KI-2).
- [~] Detect mesh islands, materials, UVs, armatures, vertex groups, and transforms. Implemented; rotation is unreliable for glTF imports (KI-3), and several fields listed in [Pipeline Stage 1](PIPELINE.md#stage-1--inspection) are not collected yet (KI-4).
- [ ] Add representative test fixtures with clear redistribution rights.
- [ ] Move reusable inspection logic into `src/modularcharacter/core/inspection` and cover it with unit tests. The package is currently an empty namespace.
- [ ] Run the [first validation checklist](ASSET_INSPECTOR.md#first-validation-checklist) against a real rigged asset and record the result.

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

By this definition Phase 1 is **not** complete: the inspector has no automated test, no recorded validation run, and no sample output.
