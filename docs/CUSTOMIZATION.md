# Numeric Customization (design)

**Status: design, implemented in small part.** The direction and scope were decided by the owner in [issue #5](https://github.com/devforgood/ModularCharacter/issues/5) on 2026-12-21 and are recorded under [Decisions](#decisions). Three things are implemented: a test that shape keys survive the existing pipeline, the parameter catalog with the per-asset deformation profile that maps existing shape keys to it, and, experimentally, two parameters that move bones ([Customization Parameters](PARAMETERS.md)). Everything else here is design; record fields described here that those schemas do not have are sketches.

The goal is continuous control of face and body shape by numbers ("jaw length 0.3", "shoulder width −0.2"), in addition to swapping parts.

## What exists today

- Shape key names are reported by the inspector and recorded on every part record (`attributes.shape_keys`).
- Extraction keeps shape keys on parts, whole objects and material regions alike ([Extraction](EXTRACTION.md)).
- Pose conversion bakes the new pose into every shape key, one key at a time; keys that depend on other keys, and drivers, are not handled ([Pose Conversion](POSE_CONVERSION.md)).
- Shape-key shapes and values are **tested** to be the same in the source asset, its parts, the assembled file, every exported FBX and the review GLB, and to turn with the arm in pose conversion (`tests/test_blender_shape_keys.py`). This is on small generated assets, in Blender only. The pipeline itself records key names and does not measure shapes, and validation does not look at them.
- Part records list what each shape key does (vertices moved, longest offset, value in the source).
- `modularcharacter parameters` writes a deformation profile: every parameter of the shared catalog as supported or unsupported for the asset, with the shape keys that drive it, mapped by rules a person writes ([Customization Parameters](PARAMETERS.md)). It can also generate two bone-driven body parameters from a humanoid rig, which stay `needs_review` until accepted. `export` carries its bindings into the export manifest; nothing applies them.

## Design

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

Changing the body with a morph target leaves clothing and hair where they were. Each part worn over a changed region needs a target with the same parameter name. That target can be transferred from the body by nearest-surface correspondence in Blender, then checked for intersections with the existing [validation](VALIDATION.md) measurements at several parameter values. This is the hardest part of the feature and overlaps with garment fitting (roadmap Phase 8). Bone-driven parameters avoid it, which is why they come first. A result that includes clothing is not accepted until the transferred target or a separate fitting has been checked; a body change is never assumed to reach clothing by itself.

## Records

The catalog and the deformation profile exist (`schemas/parameter-catalog.schema.json`, `schemas/deformation-profile.schema.json`), with morph targets from source shape keys as the only kind of binding. Presets and the result of applying one in Blender exist too (`modularcharacter customize`, [Customization Parameters](PARAMETERS.md#presets-and-preview)). Bake records are a sketch.

| Record | Holds |
|---|---|
| Parameter catalog, shared | parameters with a common meaning and unit (face width, jaw length, nose height, eye spacing, height, shoulder width, build); it does not require any mesh structure or target |
| Deformation profile, per asset or part | the catalog parameters the asset supports and any of its own (name, range, default, kind); catalog parameters it cannot do are marked `unsupported`, never forced; for each: the morph target name or bone operations, its source (`source_shape_key`, `generated_from_rig`, `generated_from_landmarks`, `transferred`), algorithm version, measurements, check result |
| Customization preset, per character | assembly ID, catalog, parameter values (implemented: `schemas/customization-preset.schema.json`) |
| Bake record, per baked output | derived ID, preset, input hashes, output files and hashes |

The records are independent of the engine: a plain Skeletal Mesh with morph targets and a Mutable graph must both be able to consume the same profile.

They follow the shared conventions in [Architecture](ARCHITECTURE.md): schema versions, `sha256:` fingerprints, and the `not_run | passed | needs_review | failed | not_applicable` results. Part records would refer to a deformation profile by ID, as they do to pose profiles.

## Checks and review

For each generated or transferred target, at its extreme values: flipped faces, edge stretch (as in pose conversion), self-intersection, intersection with other parts, vertex count and order equal to the base mesh. Thresholds would be uncalibrated at first, so a generated target starts as `needs_review` and is used only after a person accepts it, the same rule as a converted pose. Existing shape keys are checked for vertex correspondence only.

## Preview and baking

- While customizing: base meshes, morph target weights and bone parameters, evaluated live. Nothing is baked.
- Saving a character: only the preset is written.
- Baking is required for: LOD generation or mesh optimization that changes topology, merging parts into one mesh, and targets that cannot ship morph targets. The bake is a derived copy and the preset stays the editable original.

## Blender and Unreal

Blender generates, transfers and checks morph targets and writes them into the exported FBX files; the deformation profile travels with the export manifest. Unreal applies the values at runtime.

Unreal Mutable is a candidate backend for combining parts and exposing parameters in Unreal ([proposal](UNREAL_MUTABLE.md)). It consumes what the factory approved; it is not expected to find landmarks or create missing morph targets. It is adopted only if a UE 5.9 prototype passes that document's acceptance criteria, and the path without it stays.

Unknown until tried in Unreal 5.9, except for what [Unreal Import Verification](UNREAL_VERIFICATION.md#results) answers:

- whether morph targets on parts that follow a leader pose are driven together or must be set on each component;
- how runtime bone scaling interacts with animation retargeting and physics;
- the cost of many morph targets across many parts.

## Decisions

Decided by the owner in issue #5. They are directions, not implemented behaviour.

1. **Common meaning, per-asset support.** A shared parameter catalog defines meaning and unit. Each asset maps the parameters it really supports, with range and implementation, in its own profile; the rest are `unsupported`. This allows one customization UI and one preset format across different characters.
2. **Editor and runtime, with in-game customization as the goal.** The editor defines, adjusts, checks, previews and bakes. Saving writes a preset and never overwrites a mesh. Baking produces a derived output only where needed (merging parts, LODs, optimization, target limits). Work starts with an editor prototype and the data contracts; the runtime scope is fixed after performance and packaging are measured.
3. **Humanoid first.** Order of scope: ordinary humanoid face and body; strongly stylized humanoids; humanoid races such as elves and orcs; animals and monsters with a different body structure. Human parameters are never forced on a non-human body: profiles may differ by race or body structure, and the catalog holds only what has a common meaning.
4. **Unchanged policies.** Source preservation, pose and skeleton compatibility, and `needs_review` stay as they are.

## Order of work

1. Shape keys preserved through extraction, assembly and export — tested (see above).
2. Parameter catalog and per-asset mapping contract — implemented ([Customization Parameters](PARAMETERS.md)).
3. Existing shape keys mapped to catalog parameters — implemented, by rules; not tried on real characters.
4. Bone-driven humanoid body parameters — started: shoulder and hip width as bone translations, measured in Blender, held for review; not applied in any engine.
5. Editor preview in Blender — implemented: `customize` applies a preset to an exported character, checks it and writes a static preview. No skinned bake.
6. Unreal runtime prototype: the same input through plain Skeletal Mesh morph targets and through Mutable, compared.
7. Face morph targets and transfer of targets to clothing.
8. Profiles for stylized and non-human characters.

Steps 4 and later need verified Unreal import (roadmap Phase 7).
