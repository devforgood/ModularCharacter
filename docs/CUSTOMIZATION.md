# Numeric Customization (design proposal)

**Status: proposal. Nothing in this document is implemented.** There is no code, schema or test for it. It answers [issue #5](https://github.com/devforgood/ModularCharacter/issues/5) and records the recommended direction so that the decisions can be reviewed before any work starts. Schema names and fields below are sketches, not contracts.

The goal is continuous control of face and body shape by numbers ("jaw length 0.3", "shoulder width −0.2"), in addition to swapping parts.

## What exists today

- Shape key names are reported by the inspector and recorded on every part record (`attributes.shape_keys`).
- Extraction keeps shape keys on parts. The shapes after a material split are not compared with the source ([Extraction](EXTRACTION.md)).
- Pose conversion bakes the new pose into every shape key, one key at a time; keys that depend on other keys, and drivers, are not handled ([Pose Conversion](POSE_CONVERSION.md)).
- Whether shape keys survive assembly and FBX export is **not tested**. Validation does not look at them.
- No record describes what a shape key means, its range, or which parts it applies to.

## Recommended decisions

1. **One delivery format: morph targets.** Every shape parameter that moves vertices reaches the engine as a morph target (a per-vertex offset from the base mesh), whether it came from the source asset or was generated. Procedural deformation is an authoring method in Blender that produces morph targets; it is not a second runtime system.
2. **Bone-driven parameters for body proportions.** Parameters such as shoulder width or limb length are expressed as bone scale or translation applied at runtime on top of the unchanged rest pose. Every part skinned to the shared skeleton follows without any per-part data, and the skeleton's fingerprints do not change.
3. **Source data is preserved; parameters are data.** A customized character is the unmodified parts plus a set of parameter values. It can always be edited again.
4. **Baking is a derived copy, made only when needed.** A baked mesh gets its own ID and records the parts and parameter values it came from, as pose conversion does.
5. **A later stage, separate from extraction and normalization.** It consumes extracted parts and a validated assembly. It does not change the pose, skeleton or source-preservation rules.
6. **No claim of full automation.** Generated targets are measured and anything doubtful goes to review, as elsewhere in the pipeline.

## Two kinds of parameter

| Kind | Changes | Good for | Clothing and hair follow |
|---|---|---|---|
| Bone-driven | bone scale/translation at runtime | height, limb length, shoulder and hip width, head size | automatically, through skinning |
| Morph target | vertex positions | face detail, muscle, body fat, anything a bone cannot express | only if each part has a matching target |

A parameter may drive both (a "muscle" slider that scales bones slightly and applies a morph target).

## Sources of morph targets

In order of reliability:

1. **Existing shape keys.** Kept as they are. A person or a naming rule maps them to standard parameters; an unmapped key stays available under its own name.
2. **Generated from the rig.** For a rigged asset, bone weights already mark semantic regions (jaw, head, upper arm). A target is made by moving or scaling a region with weight-based falloff. This is the realistic automatic route.
3. **Generated from landmarks.** For regions with no bones (nose, cheekbones, eye spacing on a face with no facial rig), landmarks are needed. Automatic landmark detection on arbitrary stylized meshes is unreliable; the first version should take landmarks from a person and treat detection as an optional proposal that always needs review.

Assets with neither shape keys, facial bones nor landmarks get body parameters only.

## Following parts

Changing the body with a morph target leaves clothing and hair where they were. Each part worn over a changed region needs a target with the same parameter name. That target can be transferred from the body by nearest-surface correspondence in Blender, then checked for intersections with the existing [validation](VALIDATION.md) measurements at several parameter values. This is the hardest part of the feature and overlaps with garment fitting (roadmap Phase 8). Bone-driven parameters avoid it, which is why they come first.

## Records (sketch)

| Record | Holds |
|---|---|
| Deformation profile, per asset or part | parameters (name, range, default, kind), for each: the morph target name or bone operations, its source (`source_shape_key`, `generated_from_rig`, `generated_from_landmarks`, `transferred`), algorithm version, measurements, check result |
| Customization preset, per character | assembly ID, parameter values |
| Bake record, per baked output | derived ID, preset, input hashes, output files and hashes |

They follow the shared conventions in [Architecture](ARCHITECTURE.md): schema versions, `sha256:` fingerprints, and the `not_run | passed | needs_review | failed | not_applicable` results. Part records would refer to a deformation profile by ID, as they do to pose profiles.

## Checks and review

For each generated or transferred target, at its extreme values: flipped faces, edge stretch (as in pose conversion), self-intersection, intersection with other parts, vertex count and order equal to the base mesh. Thresholds would be uncalibrated at first, so a generated target starts as `needs_review` and is used only after a person accepts it, the same rule as a converted pose. Existing shape keys are checked for vertex correspondence only.

## Preview and baking

- While customizing: base meshes, morph target weights and bone parameters, evaluated live. Nothing is baked.
- Saving a character: only the preset is written.
- Baking is required for: LOD generation or mesh optimization that changes topology, merging parts into one mesh, and targets that cannot ship morph targets. The bake is a derived copy and the preset stays the editable original.

## Blender and Unreal

Blender generates, transfers and checks morph targets and writes them into the exported FBX files; the deformation profile travels with the export manifest. Unreal applies the values at runtime.

Unknown until tried in Unreal 5.9, which has not been used with this project at all ([KI-21](KNOWN_ISSUES.md)):

- whether morph targets on parts that follow a leader pose are driven together or must be set on each component;
- how runtime bone scaling interacts with animation retargeting and physics;
- the cost of many morph targets across many parts.

## Proposed order of work

1. Make shape keys a tested part of the existing pipeline: compare shapes after extraction, and verify they survive assembly and export.
2. Deformation profile schema; map existing shape keys to parameters.
3. Bone-driven body parameters.
4. Rig-based generated targets with checks and review.
5. Transfer of targets to worn parts.
6. Landmark-based face targets.
7. Baking as a derived copy.

Unreal import must be verified (roadmap Phase 7) before step 3 is useful.

## Open questions for the owner

- Is a standard parameter set wanted (the same slider names for every character), or per-asset parameters only?
- Is runtime customization in a shipped game required, or is customization in an editor followed by a bake enough? The second is much smaller.
- Are stylized, non-human proportions in scope for the face parameters?
