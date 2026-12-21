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
The part schema defines source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. Baseline extraction populates geometry, transform, attributes, rig status and weight coverage. It leaves `rig.skeleton_profile_id`, both fingerprints, and `pose` null, and writes `compatibility.class: unknown`, because skeleton profiling and pose classification are not implemented (KI-15, KI-18).

### KI-11 — Data directories are created on demand
`config/` holds the example configuration. `data/output/` is created by the first pipeline run; `models/` does not exist until a model is adopted. Local assets and weights stay ignored by git. `.gitignore` also ignores image files everywhere, so documentation images will need an exception.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting external contributions or redistributing fixtures.

## Skeleton and assembly implementation gaps

### KI-15 — Skeleton fingerprint algorithm is specified but not implemented
The fingerprint's format (`sha256:` plus 64 hex digits), the matrix layout and the coordinate system are fixed by the schemas. Still to do: implement deterministic versioned serialization and float quantization. Add fixtures for exact rigs, renamed/reordered bones, changed bind pose, missing bones, and algorithm-version mismatch before relying on the fingerprints.

### KI-16 — Compatibility and assembly are contracts only
Skeleton-profile and assembly-plan schemas are data contracts, not working rig profiling or assembly code. The MVP must fail closed and accept exact matches only after implementation; cross-skeleton retargeting is not available yet.

### KI-17 — Canonical skeleton conversion is not implemented
The hybrid policy preserves source rigs by default. Canonical conversion still needs explicit mapping, rest-transform conversion, weight transfer, unmapped-bone policy, and representative-pose deformation validation.

### KI-18 — Pose normalization is a design contract only
Pose normalization is defined as an asset-level stage before extraction, but it does not exist, so extraction runs on the source asset as imported and parts have no pose profile and no pose label.

Rigged and unrigged A-pose normalization are planned, not implemented. No pose classifier, landmark estimator, mesh deformer, auto-rig/weight-generation adapter, pose validator, or manual-review UI is currently available. Validate the rigged and unrigged routes on licensed real character assets before claiming production support.

## Extraction limitations

### KI-19 — Baseline extraction only separates what the asset already separates
- A single-material mesh containing several things (a body with painted-on clothes, a head joined to a torso) stays one part until Phase 3 segmentation.
- Boundary edges opened by a material split are counted (`geometry.cut_boundary_edge_count`) but not closed.
- Categories come only from user-written name rules; unmatched parts are `unknown` and flagged for review.
- FBX and BLEND part files refer to the source's texture files by path; the files are not copied into the job workspace. GLB parts embed their textures.
- `rig.weight_status: valid` means every vertex has a non-zero weight on a bone of its armature. It does not mean the weights are normalized or deform well.
