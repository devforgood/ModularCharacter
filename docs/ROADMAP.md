# Roadmap

Status: Phase 1 inspection foundation exists. All later stages below are planned unless explicitly marked complete. The design decisions are **Hybrid Skeleton** and **Same-Skeleton First**.

## Phase 0 — Repository foundation
- [x] Repository, package skeleton, documentation, CI and initial schemas.
- [x] Blender headless inspector and generated fixture tests.
- [ ] Decide and add repository license before accepting external contributions or redistributing fixtures.

## Phase 1 — Asset inspection hardening
- [x] Import FBX, OBJ, GLB/glTF and BLEND through the inspector/test harness.
- [x] Generate schema-validated inspection reports.
- [~] Validate against representative real rigged character assets; current automated fixture is synthetic.
- [ ] Fix/report quaternion and world transforms consistently.
- [ ] Add texture/image, shape-key, animation-action, and axis-convention inspection.
- [ ] Add topology counts that distinguish raw imported vertices from position-welded surface connectivity.
- [ ] Remove absolute paths from portable reports.
- [ ] Extract Blender-independent inspection logic into core unit-testable modules.

## Phase 2 — Data contracts and deterministic extraction
- [ ] Finalize character, part, skeleton-profile, and assembly-plan schemas.
- [ ] Implement inspection-report → character-record conversion with stable asset IDs.
- [ ] Establish canonical top-level part taxonomy and subcategories.
- [ ] Extract already-separated objects without changing source assets.
- [ ] Extract material-assigned regions.
- [ ] Preserve UVs, materials, transforms, weights, and source correspondence.
- [ ] Add topology/attribute preservation tests and extraction fixtures.

## Phase 3 — Semantic classification and segmentation
- [ ] Implement object-level deterministic classification.
- [ ] Generate multi-view renders and map 2D masks back to mesh surfaces.
- [ ] Evaluate local segmentation candidates on a licensed character test set.
- [ ] Implement replaceable AI adapters; do not hard-code a model dependency.
- [ ] Add confidence scoring, ambiguity thresholds, and review artifacts.
- [ ] Test joined body/clothing, face/hair boundaries, and layered garments.

## Phase 4 — Hybrid skeleton profiling
- [ ] Define fingerprint algorithm v1 (deform-bone hierarchy + normalized rest/bind transforms).
- [ ] Add fixtures for exact same rig, renamed bones, reordered bones, altered bind pose, and missing bones.
- [ ] Implement source skeleton preservation as the default.
- [ ] Create versioned canonical skeleton profile and explicit source-to-canonical mapping format.
- [ ] Implement conversion only as opt-in: mapping, transform conversion, weight transfer, deformation tests.
- [ ] Keep converted rigs out of the first same-skeleton assembler until validated.

## Phase 5 — Same-skeleton assembly MVP
- [ ] Implement compatibility report and fail-closed policy.
- [ ] Accept exact structural + bind-pose matches only.
- [ ] Define attachment anchors and category ordering.
- [ ] Assemble head, hair, body, and clothing parts from separate source assets.
- [ ] Preserve separate meshes and shared skeleton binding.
- [ ] Validate missing/duplicate parts, transforms, seams, intersections, materials, and representative-pose deformation.
- [ ] Produce repeatable sample output and automated tests.

## Phase 6 — Unreal Engine 5.9 integration
- [ ] Define UE 5.9 FBX export/import presets and naming conventions.
- [ ] Validate shared Skeleton assignment and Leader Pose assembly first.
- [ ] Add Copy Pose path only for parts requiring independent animation or physics.
- [ ] Evaluate Skeletal Mesh Merge as a later optimization.
- [ ] Add UE import/animation smoke-test project and document manual checks.

## Phase 7 — Cross-skeleton conversion and advanced automation
- [ ] Add approved `compatible` profile aliases after evidence-based validation.
- [ ] Add `convertible` cross-skeleton mapping and weight-transfer workflows.
- [ ] Add proportion-aware deformation and garment fitting.
- [ ] Improve seam repair and occlusion handling.
- [ ] Expand AI segmentation only where it improves measured extraction quality.

## Definition of done

A phase is complete only when it has reproducible inputs/configuration, automated tests or a documented validation procedure, structured diagnostics, sample outputs, known limitations, and license review for new dependencies. A successful syntax check alone is not an end-to-end validation.
