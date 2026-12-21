# Roadmap

## Phase 0 — Repository foundation
- [x] Create repository and initial documentation.
- [x] Define module boundaries and data-flow.
- [ ] Add schemas and configuration validation.
- [ ] Add CI for Python linting and unit tests.
- [ ] Add Blender headless smoke-test workflow.

## Phase 1 — Asset inspection
- [ ] Define supported Blender version and runtime matrix.
- [ ] Build headless import harness for FBX, OBJ, and GLB.
- [ ] Generate JSON inspection reports.
- [ ] Detect mesh islands, materials, UVs, armatures, vertex groups, and transforms.
- [ ] Add representative test fixtures with clear redistribution rights.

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
