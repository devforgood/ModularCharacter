# Known Issues

Items below reflect the repository state and remaining implementation gaps. Resolved design/schema inconsistencies are retained as notes where useful.

## Inspector defects

### KI-2 — No defined path from inspection report to character record
The report has its own schema, but conversion into `character.schema.json` is not implemented. No stable `asset_id` derivation or mapping from report `scene/objects` into character `inspection` is defined. Implement and test this in core inspection.

### KI-3 — Rotation is wrong for objects not in Euler mode
The inspector writes `rotation_euler` regardless of `rotation_mode`. glTF may import quaternion-rotated objects. Record rotation mode and world matrix/decomposed world transform; reproduce before and after the fix.

### KI-4 — Stage 1 fields are not all collected
Texture references/image dimensions, shape keys, animation actions, and axis conventions are not yet fully reported. Bounds are currently limited to mesh objects.

### KI-5 — Reports contain absolute local paths
Portable reports should store workspace-relative paths; absolute paths should be opt-in diagnostics.

### KI-6 — Minor inspector inefficiencies
- Unrigged mesh warnings can be repetitive.
- `_edge_polygon_counts` is calculated more than once per mesh.

### KI-7 — Inspection logic is coupled to Blender
Move Blender-independent hashing, report assembly, and plain-data topology logic into `src/modularcharacter/core/inspection` for fast unit tests. Current Blender tests use one pinned Blender version.

### KI-8 — Declared runtime dependencies are not used
Review `pydantic` and `PyYAML`; remove until first use or add actual validated models/configuration.

### KI-13 — Imported topology counts can be misleading for glTF
glTF vertex splits at UV/normal seams can inflate raw polygon-island and boundary counts. Add position-welded surface connectivity alongside raw imported topology; never use raw counts alone for segmentation heuristics.

## Design/schema status

### KI-9 — Part taxonomy inconsistency (design resolved)
The canonical top-level taxonomy is now `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`; finer labels such as face, armor, and footwear belong in `subcategory`. README, pipeline, and part schema now follow this contract. Existing data migration may still be needed if records using the old flat enum already exist.

### KI-10 — Part schema metadata gaps (schema expanded; runtime population pending)
The part schema now types source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. The pipeline does not populate all these fields yet; add them as the corresponding stages are implemented.

### KI-11 — Data directories are planned
Create data/config/model directories when their first implementation uses them. Ensure local assets and weights remain ignored by git.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting outside contributions or distributing implementation code and fixtures.

## New skeleton/assembly implementation gaps

### KI-14 — Skeleton fingerprint algorithm is specified but not implemented
The design requires versioned structural and bind-pose fingerprints with deterministic serialization and float quantization. Implement a versioned algorithm and fixtures for exact rigs, renamed/reordered bones, changed bind pose, and missing bones before relying on fingerprints for production assembly.

### KI-15 — Compatibility and assembly are contracts only
The new skeleton-profile and assembly-plan schemas define data contracts, not working rig profiling or assembly code. The MVP must fail closed and accept exact matches only once implemented; no cross-skeleton retargeting is currently available.
