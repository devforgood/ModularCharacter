# Body Prior Phase 0 Audit

Date: 2027-01-01
Related issue: [#89 Implement anatomy-aware human mesh recovery using body priors](https://github.com/devforgood/ModularCharacter/issues/89)

## Audit scope

Reviewed the current `main` tree, the body reconstruction and fitting documentation, the body-fit CLI, its fixture definitions, project dependencies, and the current AI-model policy.

## Findings

### Existing functionality to reuse

- `core/body_reconstruction.py` provides anatomical-region assessment and conservative status classification. The report contract is `schemas/body-reconstruction-report.schema.json`.
- `core/body_template.py` and `schemas/body-template-profile.schema.json` define immutable, hash-bound template profiles, regions, and landmarks.
- `core/body_registration.py` performs weighted rigid landmark registration and reports residuals/RMS.
- `core/body_region_fitting.py`, `body_region_blending.py`, `body_region_falloff.py`, `body_region_displacement.py`, `body_region_solve.py`, and `body_region_deformation.py` already implement successive region-aware fitting/deformation steps.
- `core/body_fit.py`, `body_fit_cli.py`, and the Blender body-fit adapter produce a derived candidate, preserve the source, and run geometry/preservation checks.
- Body-region review/approval schemas and workflow integration already exist. Reuse these rather than adding a parallel approval state model.
- `schemas/body-fit-request.schema.json`, `body-fit-report.schema.json`, `body-reconstruction-report.schema.json`, and related body-region schemas are already present.

### Important capability boundary

The current body-fit path is **landmark-driven deformation of existing vertices**. Its documentation explicitly states that it adds no surface: missing geometry remains missing. The current body-fit input is a single mesh and the current documented limitations include manually placed landmarks/regions, generated-mesh-only validation, and no real-character validation.

Therefore the existing implementation is a foundation for registration, fitting, preservation, and review, but it is not a body-prior model provider and it does not yet perform missing-limb/surface synthesis from a learned anatomical prior.

### Dependency and licensing state

- Core runtime dependencies remain lightweight (`pydantic`, `PyYAML`). NumPy is in the development extra; Blender, Open3D, Trimesh, and learned body models are not declared as mandatory core dependencies.
- `docs/AI_MODELS.md` requires separate review of source, weights, and training-data terms and says model weights are not bundled.
- The current AI-model inventory does not establish commercial-use clearance for SOMA-X, SMPL-X, STAR, or VPoser weights/data. No candidate should be selected or downloaded as a required dependency until its exact artifact and terms are verified.
- No verified GTX 1060 6 GB inference result for these body-prior candidates is present in the reviewed documentation. CPU-first and optional GPU execution remain the correct policy.

## Phase 0 conclusion

Do not create a second assessment, landmark, registration, deformation, or approval stack. Build the new recovery capability as a narrow extension around the existing body reconstruction pipeline.

The missing architectural seam is a **Body Prior Provider** contract that can:
1. expose model identity/version, artifact hash, license metadata, coordinate convention, and supported runtime/device requirements;
2. load/fit a reference prior without importing optional model packages into Core;
3. return fitted body parameters, joints/landmarks, correspondence or generated geometry, residuals, and explicit uncertainty;
4. distinguish unavailable/unsupported model, fitting failure, and a valid but low-confidence fit;
5. support CPU execution first and optional GPU acceleration without changing core dependencies.

The recovery planner should consume this result alongside existing assessment, registration, region masks, preservation, and approval contracts. It must not automatically replace trustworthy source geometry.

## Recommended next implementation slice

1. Define and test the provider protocol plus serializable model/fit result contracts, without adding a concrete learned model dependency.
2. Add a deterministic/mock provider and tests for success, unavailable model, invalid artifact metadata, fitting failure, and low-confidence review routing.
3. Connect provider output to existing region assessment and review contracts; do not yet generate or merge reconstructed surfaces.
4. In parallel, verify exact license/weight/data terms and runtime requirements for each candidate before implementing any model adapter.
5. Keep real-model inference and real-character recovery explicitly unverified until run with a legally usable checkpoint and representative assets.

## Verification boundary

This is a repository/documentation audit. No Blender process, learned-model inference, real character asset, or GTX 1060 hardware test was run as part of this audit.
