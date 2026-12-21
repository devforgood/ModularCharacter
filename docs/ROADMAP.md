# Roadmap

Selected policy: **Hybrid Skeleton** and **Same-Skeleton First**. Preserve source rigs by default; only explicit validated conversions target a versioned project canonical skeleton. MVP assembly accepts exact structural + bind-pose matches.

Status: [x] implemented, [~] partially implemented, [ ] not started.

## Phase 0 — Foundation
- [x] Repository, package structure, documentation, CI, and initial schemas.
- [x] Blender headless inspector and generated fixture tests.
- [x] Standard-library inspection core: topology diagnostics, hashing, report-to-character conversion.
- [ ] Select repository license before accepting external contributions or redistributing fixtures.

## Phase 1 — Inspection hardening
- [x] Import FBX, OBJ, GLB/glTF, and inspect BLEND startup scenes.
- [x] Generate schema-validated inspection reports and character records.
- [x] Report world transforms/quaternion mode, materials/textures, shape keys, actions, raw and welded topology.
- [x] Run Blender 4.5.18 fixture tests in CI.
- [~] Validate real rigged character assets; current fixtures are synthetic (KI-14).
- [ ] Add format-specific source-axis/unit recovery where needed (KI-4).
- [ ] Expand Blender version matrix after selecting supported versions (KI-7).

## Phase 2 — Contracts and deterministic extraction
- [ ] Finalize character, part, skeleton-profile, and assembly-plan schemas.
- [ ] Canonicalize part taxonomy and subcategories.
- [ ] Implement object-level extraction for already-separated meshes.
- [ ] Implement material-assignment extraction for joined objects.
- [ ] Preserve UV/material/transform/shape-key/weight/provenance data.
- [ ] Add topology and attribute-preservation fixtures.

## Phase 3 — Classification and segmentation
- [ ] Deterministic object/material/vertex-group classifier.
- [ ] Multi-view renders and projection of 2D masks to mesh surfaces.
- [ ] Evaluate replaceable local AI candidates on licensed character fixtures.
- [ ] Confidence thresholds, provenance, and review artifacts.
- [ ] Test joined body/clothing, face/hair boundaries, and layered garments.

## Phase 4 — Hybrid skeleton profiling
- [ ] Specify fingerprint algorithm v1: deform hierarchy + normalized rest/bind transforms.
- [ ] Add fixtures for exact rigs, renamed/reordered bones, changed bind pose, and missing bones.
- [ ] Preserve source skeleton and weights as the default path.
- [ ] Define versioned canonical skeleton profile and explicit mapping format.
- [ ] Implement opt-in mapping, transform conversion, weight transfer, and deformation tests.
- [ ] Keep converted rigs out of MVP assembly until independently validated.

## Phase 5 — Same-skeleton assembly MVP
- [ ] Implement fail-closed compatibility report and rejection reasons.
- [ ] Accept exact fingerprint matches only.
- [ ] Define attachment anchors and deterministic assembly order.
- [ ] Assemble head/hair/body/clothing from separate source assets.
- [ ] Preserve separate meshes and shared skeleton binding.
- [ ] Validate categories, transforms, seams, intersections, materials, and pose deformation.
- [ ] Publish reproducible sample output and automated tests.

## Phase 6 — Unreal Engine 5.9
- [ ] FBX export/import presets and naming conventions.
- [ ] Validate shared Skeleton + Leader Pose first.
- [ ] Use Copy Pose only for independent animation/physics requirements.
- [ ] Evaluate Skeletal Mesh Merge as a later optimization.
- [ ] Add UE import/animation smoke-test project.

## Phase 7 — Cross-skeleton expansion
- [ ] Admit approved `compatible` profile aliases after deformation validation.
- [ ] Add `convertible` cross-skeleton retarget/weight-transfer workflows.
- [ ] Add proportion-aware deformation and garment fitting.
- [ ] Improve seam repair, occlusion, and automated review.

## Definition of done
Every phase requires reproducible inputs/configuration, automated tests or documented validation, structured diagnostics, sample outputs, known limitations, and license review. Syntax checks alone are not end-to-end validation.
