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
The part schema defines source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. Baseline extraction populates geometry, transform, attributes, rig status and weight coverage. It fills `rig.skeleton_profile_id` and both fingerprints for skinned parts, leaves `pose` and `pose_profile_id` null because there is no pose classifier (KI-18), and writes `compatibility.class: unknown` because compatibility is relative to a target skeleton and is decided in the assembly plan (KI-16).

### KI-11 — Data directories are created on demand
`config/` holds the example configuration. `data/output/` is created by the first pipeline run; `models/` does not exist until a model is adopted. Local assets and weights stay ignored by git. `.gitignore` also ignores image files everywhere, so documentation images will need an exception.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting external contributions or redistributing fixtures.

## Skeleton and assembly implementation gaps

### KI-16 — The compatibility gate accepts nothing by default; assembly does no fitting
The gate ([Compatibility Gate](COMPATIBILITY.md)) writes assembly plans and the assembler ([Assembly](ASSEMBLY.md)) builds them.
- The assembler places parts where they were authored. It does not fit a part to another body and does not check seams, intersections or deformation, so `assembled` does not mean the result looks right.
- Materials with the same name from different assets are kept separately, not merged.
- Every part lacks a pose profile (KI-18), so the default policy rejects every part. `--allow-unknown-pose` accepts skinned parts on equal bind-pose fingerprints alone and marks the plan as such.
- Unrigged and rigidly attached parts are always rejected; anchors for them are not defined.
- The gate trusts part records. It does not re-open part files to confirm they contain what the record says.
- Missing or duplicate categories are not checked.
- Cross-skeleton retargeting is not available; `compatible` and `convertible` are never produced.

### KI-17 — Canonical skeleton conversion is not implemented
The hybrid policy preserves source rigs by default. Canonical conversion still needs explicit mapping, rest-transform conversion, weight transfer, unmapped-bone policy, and representative-pose deformation validation.

### KI-18 — Pose normalization is a design contract only
Pose normalization is defined as an asset-level stage before extraction, but it does not exist, so extraction runs on the source asset as imported and parts have no pose profile and no pose label.

Rigged and unrigged A-pose normalization are planned, not implemented. No pose classifier, landmark estimator, mesh deformer, auto-rig/weight-generation adapter, pose validator, or manual-review UI is currently available. Validate the rigged and unrigged routes on licensed real character assets before claiming production support.

## Extraction limitations

### KI-19 — Baseline extraction only separates what the asset already separates
- A single-material mesh containing several things (a body with painted-on clothes, a head joined to a torso) stays one part until Phase 3 segmentation.
- Boundary edges opened by a material split are counted (`geometry.cut_boundary_edge_count`) but not closed.
- A material split drops loose vertices and edges, and does not verify that custom normals and shape-key shapes match the source.
- The only loss check that runs on every extraction is the polygon count. Part files are re-imported and compared in the test suite, not in the pipeline.
- Categories come only from user-written name rules; unmatched parts are `unknown` and flagged for review.
- FBX and BLEND part files refer to the source's texture files by path; the files are not copied into the job workspace. GLB parts embed their textures.
- `rig.weight_status: valid` means every vertex has a non-zero weight on a bone of its armature. It does not mean the weights are normalized or deform well.

### KI-20 — Skeleton fingerprints are only proven on a generated rig
Fingerprint algorithm v1 ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)) is tested on a two-bone rig whose bones point straight up.
- Importers choose bone orientation, so the same real rig exported to FBX and to glTF may get different bind-pose fingerprints. Unverified.
- FBX has no deform flag; Blender imports every FBX bone as a deform bone, so helper and control bones count as part of an FBX skeleton.
- Values within 0.0001 of each other can still land on different sides of a rounding boundary and produce different fingerprints.
- The bind pose is measured in world space, so an off-origin character differs from the same character at the origin until pivots are normalized (Stage 6, not implemented).
