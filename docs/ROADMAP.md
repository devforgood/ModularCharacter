# Roadmap

Selected policy: **Hybrid Skeleton**, **Same-Skeleton First**, and **Rigged + Unrigged A-pose normalization**. Preserve source rigs by default; only explicit validated conversions target a versioned project canonical skeleton. MVP assembly accepts exact structural + bind-pose matches.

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
- [ ] Finalize character, part, skeleton-profile, pose-profile, and assembly-plan schemas.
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

## Phase 4 — Pose normalization
- [ ] Implement rig-status classifier: rigged, unrigged, partial, invalid, unknown.
- [ ] Rigged route: semantic joint mapping, current-pose estimation, non-destructive A-pose transform.
- [ ] Define derived-copy bake policy for reference/rest-pose changes and bind-data updates.
- [ ] Unrigged route: landmark/region estimation adapter with per-joint confidence and provenance.
- [ ] Implement joint-aware mesh deformation and attribute-preservation tests.
- [ ] Evaluate local auto-rig and weight-generation backends separately; verify code/model/dataset licenses.
- [ ] Add symmetry, distortion, self-intersection, weight, and representative-deformation validation.
- [ ] Emit pose-profile records and manual-review artifacts for low-confidence/unsupported cases.
- [ ] Validate both routes on licensed real character fixtures.

## Phase 5 — Hybrid skeleton profiling
- [ ] Specify fingerprint algorithm v1: deform hierarchy + normalized rest/bind transforms.
- [ ] Add fixtures for exact rigs, renamed/reordered bones, changed bind pose, and missing bones.
- [ ] Preserve source skeleton and weights as the default path.
- [ ] Define versioned canonical skeleton profile and explicit mapping format.
- [ ] Implement opt-in mapping, transform conversion, weight transfer, and deformation tests.
- [ ] Keep converted rigs out of MVP assembly until independently validated.

## Phase 6 — Same-skeleton assembly MVP
- [ ] Implement fail-closed compatibility report and rejection reasons.
- [ ] Accept exact fingerprint matches only.
- [ ] Define attachment anchors and deterministic assembly order.
- [ ] Assemble head/hair/body/clothing from separate source assets.
- [ ] Preserve separate meshes and shared skeleton binding.
- [ ] Validate categories, transforms, seams, intersections, materials, and pose deformation.
- [ ] Publish reproducible sample output and automated tests.

## Phase 7 — Unreal Engine 5.9
- [ ] FBX export/import presets and naming conventions.
- [ ] Validate shared Skeleton + Leader Pose first.
- [ ] Use Copy Pose only for independent animation/physics requirements.
- [ ] Evaluate Skeletal Mesh Merge as a later optimization.
- [ ] Add UE import/animation smoke-test project.

## Phase 8 — Cross-skeleton expansion
- [ ] Admit approved `compatible` profile aliases after deformation validation.
- [ ] Add `convertible` cross-skeleton retarget/weight-transfer workflows.
- [ ] Add proportion-aware deformation and garment fitting.
- [ ] Improve seam repair, occlusion, and automated review.

## Definition of done
Every phase requires reproducible inputs/configuration, automated tests or documented validation, structured diagnostics, sample outputs, known limitations, and license review. Syntax checks alone are not end-to-end validation.
