# Roadmap

Selected policy: **Hybrid Skeleton** and **Same-Skeleton First**. Preserve source rigs by default; only explicit validated conversions target the project canonical skeleton. MVP assembly accepts exact structural + bind-pose matches.

## Phase 0 — Foundation
- [x] Repository, package skeleton, documentation, CI, initial schemas.
- [x] Blender headless inspector and generated fixture tests.
- [ ] Select repository license before accepting external contributions or redistributing fixtures.

## Phase 1 — Inspection hardening
- [x] Import FBX, OBJ, GLB/glTF and BLEND in inspector/test harness.
- [x] Generate schema-validated inspection reports.
- [~] Validate real rigged character assets; current fixture is synthetic.
- [ ] Correct quaternion/world transform reporting.
- [ ] Add texture/image, shape-key, action, and axis-convention inspection.
- [ ] Distinguish raw topology counts from position-welded surface connectivity.
- [ ] Make portable reports workspace-relative; absolute paths opt-in.
- [ ] Move Blender-independent logic into unit-testable core modules.

## Phase 2 — Contracts and deterministic extraction
- [ ] Finalize character, part, skeleton-profile, and assembly-plan schemas.
- [ ] Implement inspection-report to character-record conversion and stable asset IDs.
- [ ] Canonicalize part taxonomy and subcategories.
- [ ] Extract separate objects and material-assigned regions.
- [ ] Preserve UV/material/transform/weight/provenance data.
- [ ] Add topology and attribute-preservation fixtures.

## Phase 3 — Classification and segmentation
- [ ] Object-level deterministic classifier.
- [ ] Multi-view renders and projection of 2D masks to mesh surfaces.
- [ ] Evaluate local AI candidates on licensed realistic/stylized character fixtures.
- [ ] Replaceable AI adapters, confidence thresholds, and review artifacts.
- [ ] Test joined body/clothing, face/hair boundaries, and layered garments.

## Phase 4 — Hybrid skeleton profiling
- [ ] Specify fingerprint algorithm v1: deform hierarchy + normalized rest/bind transforms.
- [ ] Add fixtures for exact rig, renamed/reordered bones, changed bind pose, and missing bones.
- [ ] Preserve source skeleton as default.
- [ ] Create versioned canonical skeleton profile and explicit mapping format.
- [ ] Implement opt-in mapping, transform conversion, weight transfer, and deformation tests.
- [ ] Keep converted rigs out of MVP assembly until validated.

## Phase 5 — Same-skeleton assembly MVP
- [ ] Compatibility report with fail-closed policy.
- [ ] Accept exact matches only.
- [ ] Define anchors and assembly ordering.
- [ ] Assemble head/hair/body/clothing from separate source assets.
- [ ] Preserve separate meshes and shared skeleton binding.
- [ ] Validate categories, transforms, seams, intersections, materials, and pose deformation.
- [ ] Publish repeatable sample output and automated tests.

## Phase 6 — Unreal Engine 5.9
- [ ] FBX export/import presets and naming conventions.
- [ ] Shared Skeleton + Leader Pose validation first.
- [ ] Copy Pose only for independent animation/physics needs.
- [ ] Evaluate Skeletal Mesh Merge as a later optimization.
- [ ] UE import/animation smoke-test project.

## Phase 7 — Cross-skeleton expansion
- [ ] Admit approved `compatible` profile aliases after validation.
- [ ] Add `convertible` cross-skeleton retarget/weight-transfer workflows.
- [ ] Add proportion-aware deformation and garment fitting.
- [ ] Improve seam repair, occlusion, and automated review.

## Definition of done
Every phase needs reproducible inputs/configuration, automated tests or documented validation, structured diagnostics, sample outputs, known limitations, and license review for new dependencies. Syntax checks alone do not constitute end-to-end validation.
