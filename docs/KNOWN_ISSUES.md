# Known Issues

Defects, inconsistencies, and open decisions. Numbers are stable identifiers; gaps indicate resolved items.

## Inspector limitations

### KI-4 — Some source metadata is not recoverable from Blender inspection alone
- The original source file's axis convention/unit is not recorded. Blender importers normalize into Blender's frame; format-specific parsing is needed to recover source conventions.
- Bounds are reported only for mesh objects.
- Actions are listed by name/frame range; animated bones/properties are not identified.
- Only image textures wired into material node trees are discovered.

### KI-14 — Not validated on real character assets
Current tests use generated geometry and a two-bone armature. Real exports may contain deep hierarchies, multiple UV sets, many materials, namespaces, non-uniform scale, and importer quirks. Run the documented first validation checklist against redistributable real characters.

## Testing and CI gaps

### KI-7 — Only Blender 4.5.18 LTS is tested
Other Blender 4.x releases and Blender 5.x are untested. Select a supported range and add a CI matrix.

## Schema/design status

### KI-9 — Part taxonomy inconsistency (resolved by design)
Canonical top-level categories are `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`. Labels such as face, armor, footwear, and gloves belong in `subcategory`. Existing records using the former flat enum may need migration.

### KI-10 — Part metadata contract expanded; runtime population pending
The part schema defines source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. Baseline extraction populates geometry, transform, attributes, rig status and weight coverage. It fills `rig.skeleton_profile_id` and both fingerprints for skinned parts, copies the pose profile ID, status and label of its asset (KI-18), and writes `compatibility.class: unknown` because compatibility is relative to a target skeleton and is decided in the assembly plan (KI-16).

### KI-11 — Data directories are created on demand
`config/` holds the example configuration. `data/output/` is created by the first pipeline run; `models/` does not exist until a model is adopted. Local assets and weights stay ignored by git. `.gitignore` also ignores image files everywhere, so documentation images will need an exception.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting external contributions or redistributing fixtures.

## Skeleton and assembly implementation gaps

### KI-16 — The compatibility gate accepts nothing by default; assembly does no fitting
The gate ([Compatibility Gate](COMPATIBILITY.md)) writes assembly plans and the assembler ([Assembly](ASSEMBLY.md)) builds them.
- The assembler places parts where they were authored and does not fit a part to another body. [Validation](VALIDATION.md) reports parts that cut into each other, open edges and bones that tear a mesh, with uncalibrated limits; it does not repair anything, pose more than one bone at a time, or test the file in Unreal.
- Materials with the same name from different assets are kept separately, not merged.
- The default policy accepts only parts of assets whose pose profile passed, which today means fully rigged humanoids already in A-pose (KI-18). `--allow-unknown-pose` is an experimental override for development; its plans are marked and are not production results.
- Unrigged and rigidly attached parts are always rejected; anchors for them are not defined.
- The gate trusts part records; only the assembler re-opens part files and fingerprints their armatures.
- Missing or duplicate categories are not checked.
- Cross-skeleton retargeting is not available; `compatible` and `convertible` are never produced.

### KI-17 — Canonical skeleton conversion is not implemented
The hybrid policy preserves source rigs by default. Canonical conversion still needs explicit mapping, rest-transform conversion, weight transfer, unmapped-bone policy, and representative-pose deformation validation.

### KI-18 — Pose normalization covers rigged A-pose and T-pose humanoids only
[Pose classification](POSE_CLASSIFICATION.md) labels the rest pose of a fully rigged humanoid; [pose conversion](POSE_CONVERSION.md) turns a T-pose one into A-pose in a derived copy.
- Poses other than A and T are recognized and left as they are. Unrigged and partly rigged assets are not classified; a character with one unskinned accessory is `partial` and needs review. No mesh deformation without a rig, auto-rig, weight generation or review UI exists.
- A converted asset needs review by default (`pose.accept_converted`). The conversion checks attributes and edge stretch, not self-intersection or deformation, and bakes whatever the rig's weights do at the shoulder.
- A converted skeleton does not get the same bind-pose fingerprint as the same rig authored in A-pose, so converted parts do not assemble with natively A-pose parts.
- Conversion drops animation, keeps custom normals as stored, and only turns the upper arms.
- The angle thresholds, the confidence rule and the edge-stretch limit are uncalibrated defaults. No real character has been classified or converted.
- A passed profile says the skeleton rests in A-pose. It does not check the mesh against the skeleton.
- The classifier assumes an upright, symmetric humanoid centred on X = 0 and facing −Y; anything else is `unknown`.

### KI-19 — Baseline extraction only separates what the asset already separates
- A single-material mesh containing several things (a body with painted-on clothes, a head joined to a torso) stays one part until Phase 3 segmentation.
- GLB part and assembly files are written with every bone influence. Until this was fixed the exporter's default kept only the four strongest weights per vertex, silently changing the skinning of any vertex with more. FBX and `.blend` output never had the limit. A consumer that supports only four influences will reduce them itself.
- Boundary edges opened by a material split are counted (`geometry.cut_boundary_edge_count`) but not closed.
- A material split drops loose vertices and edges, and does not verify that custom normals match the source. Shape-key shapes are compared in tests on a generated asset only; the pipeline itself records key names and does not measure shapes.
- The only loss check that runs on every extraction is the polygon count. Part files are re-imported and compared in the test suite, not in the pipeline.
- Categories come only from user-written name rules; unmatched parts are `unknown` and flagged for review.
- FBX and BLEND part files refer to the source's texture files by path; the files are not copied into the job workspace. GLB parts embed their textures.
- `rig.weight_status: valid` means every vertex has a non-zero weight on a bone of its armature. It does not mean the weights are normalized or deform well.

### KI-20 — Skeleton fingerprints are only proven on a generated rig
Fingerprint algorithm v1 ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)) is tested on a two-bone rig whose bones point straight up.
- Importers choose bone orientation, so the same real rig exported to FBX and to glTF may get different bind-pose fingerprints. Unverified.
- FBX has no deform flag; Blender imports every FBX bone as a deform bone, so helper and control bones count as part of an FBX skeleton.
- Values within 0.0001 of each other can still land on different sides of a rounding boundary and produce different fingerprints. This broke assembly of the first real character: its part file came back with 4 of 780 quantized values changed. Files the pipeline wrote are now compared with the target [within a tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file). The compatibility gate still compares fingerprints exactly, so the same rig stored in two source files may be rejected as a different skeleton. Unverified; whether the gate should use the same tolerance is undecided.
- Rotation is hashed at an absolute quantum of 0.0001, so its precision depends on the scale the rig is stored at. An armature scaled 0.01 (centimetre FBX) keeps about two significant digits of bone orientation.
- A fingerprint is only comparable with another computed from identically rounded input. The inspector rounds matrices to six decimals first; the assembler once skipped that step and rejected a T-pose rig against its own profile because one value sat on a rounding boundary. Both now read bones through one function (`adapters/blender/scene.py`).
- Bone orientation is part of the bind pose. Two skeletons whose joints coincide but whose bones are rolled differently get different fingerprints; this is what separates a converted T-pose rig from the same rig authored in A-pose (KI-18). Whether assembly should compare joint positions only is undecided.
- The bind pose is measured in world space, so an off-origin character differs from the same character at the origin until pivots are normalized (Stage 6, not implemented).

### KI-21 — Exported files have not been imported into Unreal Engine
[Export](EXPORT.md) writes FBX files with Blender's default axis and scale settings and reads them back in Blender. Whether they import into Unreal 5.9 at the right size and orientation, without an extra root bone, and whether part files are accepted against a shared Skeleton, is unverified. There is no Unreal project, import preset or automated smoke test in the repository. A manual procedure with a sample and expected numbers is in [Unreal Import Verification](UNREAL_VERIFICATION.md); it has not been run.

### KI-22 — Bone-driven parameters are defined but never applied in an engine
`parameters --bone-parameters` writes bone translations for shoulder and hip width and measures them in Blender ([Customization Parameters](PARAMETERS.md#bone-driven-body-parameters-experimental)). The amounts are uncalibrated, the look is unjudged, and nothing has shown that Unreal can apply the definition as written.

### KI-23 — One real character has been run; several limits look wrong for it
A rigged single-mesh humanoid (65 bones, 8,094 vertices, T-pose, armature scale 0.01) was run through every command once. Inspection, pose classification, extraction, assembly, export and the customization preview completed. Observed:
- T-pose to A-pose conversion is `needs_review`: 55 of 22,604 edges change length by more than the limit of 1.5, all in the armpits, the largest by 4.62. This is ordinary skinning collapse, so the limit is probably too strict for real characters. Not changed; the limit needs calibrating on more than one character.
- Because the conversion is not accepted, the default gate rejects the part (`pose_not_validated`), as intended. Everything after `plan` was reached only with the diagnostic `--allow-unknown-pose`.
- `validate` is `needs_review`: turning a shoulder by 30 degrees changes one edge by a factor of 17.91, and the body has 1,302 open boundary edges. Whether these are defects of the asset or of the checks is unjudged.
- Generated shoulder and hip width parameters exceed the stretch limit of 2.0 (2.21 and 2.56).
- The character is one mesh with one material, so it becomes one part. Splitting it needs segmentation (Phase 3, not implemented).
- Not checked: textures in the exported FBX files, and what any output looks like.
