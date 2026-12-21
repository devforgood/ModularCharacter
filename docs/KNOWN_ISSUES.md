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

### KI-8 — Declared runtime dependencies are not used
Review `pydantic` and `PyYAML`; remove until configuration/model code uses them or introduce them with Phase 2.

## Schema/design status

### KI-9 — Part taxonomy inconsistency (resolved by design)
Canonical top-level categories are `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`. Labels such as face, armor, footwear, and gloves belong in `subcategory`. Existing records using the former flat enum may need migration.

### KI-10 — Part metadata contract expanded; runtime population pending
The part schema now defines source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. Extraction stages must populate these fields; optional fields are not proof that runtime data exists.

### KI-11 — Data directories are planned
Create config/data/model directories when their first implementation uses them. Keep local assets and weights ignored by git.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting external contributions or redistributing fixtures.

## Skeleton and assembly implementation gaps

### KI-15 — Skeleton fingerprint algorithm is specified but not implemented
Implement deterministic versioned serialization and float quantization. Add fixtures for exact rigs, renamed/reordered bones, changed bind pose, missing bones, and algorithm-version mismatch before relying on the fingerprints.

### KI-16 — Compatibility and assembly are contracts only
Skeleton-profile and assembly-plan schemas are data contracts, not working rig profiling or assembly code. The MVP must fail closed and accept exact matches only after implementation; cross-skeleton retargeting is not available yet.

### KI-17 — Canonical skeleton conversion is not implemented
The hybrid policy preserves source rigs by default. Canonical conversion still needs explicit mapping, rest-transform conversion, weight transfer, unmapped-bone policy, and representative-pose deformation validation.

### KI-18 — Pose normalization is a design contract only
Rigged and unrigged A-pose normalization are planned, not implemented. No pose classifier, landmark estimator, mesh deformer, auto-rig/weight-generation adapter, pose validator, or manual-review UI is currently available. Validate the rigged and unrigged routes on licensed real character assets before claiming production support.
