# ADR: Evaluate Unreal Engine Mutable as the Character Assembly Backend

- **Status:** Proposed — pending an Unreal Engine 5.9 prototype and feature verification
- **Date:** 2026-12-21
- **Decision scope:** Runtime/editor character assembly and customization
- **Related docs:** [Architecture](ARCHITECTURE.md), [Pipeline](PIPELINE.md), [Roadmap](ROADMAP.md), [Numeric Customization](CUSTOMIZATION.md)

## Context

ModularCharacter is a local-first factory that inspects, extracts, normalizes, validates, and exports reusable character parts. Blender/Python owns source-asset processing. Unreal Engine owns engine import, animation setup, runtime part swapping, and performance-specific assembly.

The current MVP deliberately assembles accepted same-skeleton parts as separate meshes. The project also has a numeric-customization proposal: existing shape keys can be mapped to a parameter catalog, and two bone-driven body parameters can be generated, experimentally ([Customization Parameters](PARAMETERS.md)). Morph generation and transfer are not implemented. Shape-key preservation through extraction, assembly and FBX export is covered by tests on generated assets in Blender, and morph targets arrived in Unreal 5.9 as exported ([results](UNREAL_VERIFICATION.md#results)).

Unreal Engine Mutable (the Customizable Object system) may provide an engine-native way to define combinations of meshes, materials, textures, and deformation/customization parameters. It is a promising candidate for the final assembly/customization stage, but it does not replace source-asset understanding or preparation.

## Proposal

Adopt a **hybrid pipeline**:

1. **ModularCharacter Factory (Blender/Python + optional local AI):** inspect source assets; classify and segment geometry; extract parts; normalize coordinates, pose, and rig data; validate compatibility; preserve provenance and licenses.
2. **Unreal import boundary:** import validated skeletal meshes, skeleton profiles, material/texture assets, and customization metadata.
3. **Mutable adapter (proposed):** build Customizable Objects from compatible prepared parts; expose supported part choices and numeric parameters; generate the configured character.
4. **Output:** produce either a generated character asset for editor-time/prebuilt use or a runtime-generated character, subject to measured build/runtime costs and project requirements.

Mutable is an **assembly/customization backend**, not the source-model extraction, semantic segmentation, automatic rigging, or pose-normalization backend.

## Responsibility boundary

| Capability | Owner | Notes |
|---|---|---|
| Source inspection and diagnostics | ModularCharacter | Blender/Python |
| Face/hair/body/clothing classification and segmentation | ModularCharacter + optional AI | Confidence and review required |
| Part extraction and source correspondence | ModularCharacter | Preserve UVs, materials, weights, shape keys where supported |
| A-pose normalization | ModularCharacter | Rigged and unrigged routes remain separate |
| Skeleton profiling and compatibility gate | ModularCharacter | MVP remains exact same-skeleton only |
| Engine asset import and animation validation | Unreal adapter | Must be tested in the target UE version |
| Part selection and customization graph | Mutable adapter | Candidate backend |
| Mesh/material/texture generation and optimization | Mutable, where supported | Validate actual output and platform behavior |
| Final runtime integration | Unreal project | Animation, physics, gameplay, replication |

## Candidate Mutable capabilities to validate

The prototype should verify these capabilities against the exact Unreal Engine 5.9 plugin build and target platforms. Do not treat this list as a guarantee that every feature is available or suitable in the project's configuration.

- Selecting and combining head, hair, body, clothing, and accessory inputs.
- Numeric customization through supported morph/reshape or equivalent deformation inputs.
- Material and texture variation, including any required texture generation/baking.
- Removing hidden body regions beneath clothing, if supported by the chosen graph and assets.
- Generating an output mesh/material set suitable for animation and gameplay.
- Editor-time generation, cooking, packaging, and runtime generation behavior.
- Memory, generation latency, resulting mesh sections/material slots, draw calls, and platform compatibility.

Do not assume that Mutable automatically reconciles unrelated skeletons, repairs skin weights, fits garments, creates missing morph targets, or extracts semantic parts from arbitrary source characters. Those remain Factory-side or separate-tool responsibilities unless a tested implementation proves otherwise.

## Important compatibility constraints

- Keep the current **Hybrid / preserve-first skeleton policy**.
- Keep the current **same-skeleton-only MVP assembly gate**. Mutable integration must not silently weaken it.
- Require compatible skeleton and bind-pose profiles for skinned inputs. Retargeting or canonical-skeleton conversion remains a separate, explicit, validated workflow.
- Preserve source assets; Mutable-generated outputs are derived artifacts with source IDs, hashes, graph/version metadata, parameters, and validation results.
- Verify shape-key/morph behavior through extraction, FBX export/import, Mutable generation, and animation. Do not assume shape keys survive every stage.
- Maintain a non-Mutable export/assembly path until the Mutable adapter passes acceptance tests.

## Prototype plan

### M1 — Plugin and version verification
- Enable the Mutable/Customizable Object plugin in a clean Unreal Engine 5.9 project.
- Record plugin availability, version, documentation/sample compatibility, platform restrictions, and packaging requirements.
- Confirm the exact graph nodes and APIs needed by the prototype.

### M2 — Same-skeleton modular assembly
- Import one validated body, head, hair, and clothing set from the existing Factory output.
- Build a Customizable Object that switches parts.
- Verify skeleton binding, reference pose, animation playback, material assignments, and output mesh correctness.

### M3 — Numeric customization
- Test one facial and one body proportion parameter.
- Determine whether existing shape keys/morph targets can be used directly or require conversion.
- Verify deformation quality and animation behavior at parameter extremes.

### M4 — Clothing occlusion and materials
- Test hidden-body removal/mesh clipping only if supported by the verified plugin workflow.
- Test material/texture variation and any baking path.
- Inspect seams, normals, UVs, material slots, and visual artifacts.

### M5 — Performance and deployment
- Compare separate Skeletal Mesh components, Unreal Skeletal Mesh Merge, and Mutable output.
- Measure generation time, memory, asset size, draw calls/material sections, animation cost, and packaged-build behavior.
- Decide which combinations are prebuilt/editor-generated and which must be generated at runtime.

## Acceptance criteria

Mutable becomes the default Unreal assembly backend only after all of the following pass:

1. Reproducible UE 5.9 import and generation from Factory-produced assets.
2. Same-skeleton compatibility is enforced and invalid inputs fail closed.
3. Part switching produces correct geometry, skinning, materials, and animation.
4. At least one numeric customization parameter works without unacceptable deformation.
5. Output is validated in a packaged build on the intended target platform.
6. Performance is measured against the current separate-mesh path and Skeletal Mesh Merge.
7. The workflow is documented and automated sufficiently for repeatable asset production.

Until then, Mutable remains a **proposed integration**, not an implemented dependency. The existing FBX export and separate-mesh assembly path remains the baseline.

## Risks and open questions

- Exact Mutable feature/API availability and stability in the project's UE 5.9 build.
- Whether generated outputs preserve the required skeleton, morph, animation, and material behavior.
- Whether texture generation/baking and hidden-body removal meet visual and runtime requirements.
- Editor-time versus runtime generation trade-offs, including cooking and platform support.
- Performance gains may vary by character, material count, and platform; fewer components do not automatically mean fewer draw calls or lower total cost.
- Licensing and redistribution terms for sample assets and any third-party content remain separate review items.

## Decision

**Proposed: prototype Mutable as an optional Unreal assembly/customization backend.** Do not replace the current Factory pipeline or mark Mutable integration complete until the acceptance criteria pass.
