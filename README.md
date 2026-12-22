# ModularCharacter

**A local-first factory for extracting, normalizing, and recombining 3D character parts.**

ModularCharacter turns existing FBX/OBJ/GLB/glTF character assets into reusable parts and assembles new characters for Unreal Engine 5.9. The workflow targets unknown topology, object organization, materials, and rigging states.

## Product decisions
- **Skeleton policy: Hybrid / preserve-first.** Keep each source skeleton and weights by default. Convert to a versioned project canonical skeleton only through explicit bone mapping, rest/bind transform conversion, weight transfer, and deformation validation.
- **First automated assembly: Same-skeleton only.** The MVP accepts parts with matching, versioned structural and bind-pose fingerprints. It does not silently retarget unrelated rigs.
- **Pose normalization: Rigged + Unrigged.** Normalize both skinned and static character meshes toward A-pose. Preserve rigged sources; estimate landmarks and deform unrigged meshes, with optional downstream auto-rigging. Low-confidence cases require review. This is a planned capability, not implemented yet.
- **Automation: Full as a goal.** Confidence, provenance, diagnostics, and review artifacts remain visible; uncertain results fail closed.
- **Runtime target: Unreal Engine 5.9.** Blender/Python owns asset preparation. Unreal owns engine import, animation setup, runtime part swapping, and performance-specific assembly. Unreal Mutable is proposed as an optional assembly/customization backend; it is not yet integrated or validated. See [Unreal Mutable Integration Proposal](docs/UNREAL_MUTABLE.md).

## Pipeline
`Ingest → Inspect → Classify → Pose Normalize → Segment → Extract → Normalize → Skeleton Profile → Compatibility Gate → Assemble → Validate → Export`

Pose normalization works on the whole character before it is cut into parts. Until it is implemented, extraction runs directly on the source asset.

## Part taxonomy
Canonical top-level categories are `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`. Use `subcategory` for face, armor, footwear, gloves, facial hair, and similar refinements. See [schemas/part.schema.json](schemas/part.schema.json).

## Design principles
1. Inspect before modifying; preserve source assets.
2. Deterministic geometry first; AI-assisted inference for ambiguous regions.
3. Preserve source skeletons unless explicit validated conversion is requested.
4. Fail closed when skeleton or extraction compatibility is unknown.
5. Record confidence, provenance, decisions, warnings, and validation.
6. Keep AI models replaceable; review code, weights, and dataset licenses independently.

## Technology
Blender + Python for inspection and mesh processing; optional local AI adapters; JSON Schema contracts; Unreal Engine 5.9 for final import/runtime modular-character behavior. Unreal Mutable is under evaluation as a possible downstream customization/assembly backend. No AI model is mandatory until license, hardware, and measured quality are verified.

## Repository status
Phase 1 inspection is implemented: Blender background inspection, topology diagnostics, file hashing, report-to-character conversion, unit tests, and Blender end-to-end fixtures. Material refinement Phase 1 adds material inventory and a non-destructive `worn_leather` PBR profile (`python -m modularcharacter material inspect|refine`); local ComfyUI texture refinement remains planned for Phase 2. See [Material Refinement](docs/MATERIAL_REFINEMENT.md).

Phase 2 deterministic extraction is implemented: `python -m modularcharacter extract` writes each mesh object, or each material region of a mesh, as a separate part file with a schema-validated part record, topology and weight diagnostics, and a job manifest. Skeleton profiling is implemented for source rigs: every armature gets a profile with versioned structural and bind-pose fingerprints ([Skeleton Fingerprint](docs/SKELETON_FINGERPRINT.md)), and skinned parts record the fingerprints of their skeleton. The compatibility gate is implemented: `python -m modularcharacter plan` compares extracted parts with a target skeleton and writes an assembly plan that accepts exact matches only and gives a reason code for every rejection ([Compatibility Gate](docs/COMPATIBILITY.md)). Parts need a passed pose profile: `python -m modularcharacter pose` (also run by `extract`) labels the rest pose of a fully rigged humanoid and passes assets that are already in A-pose ([Pose Classification](docs/POSE_CLASSIFICATION.md)). A rigged asset in T-pose, or with its arms between T-pose and A-pose, is converted to A-pose in a derived copy, which then needs review before its parts are accepted ([Pose Conversion](docs/POSE_CONVERSION.md)). Assets in any other pose (bent elbows, arms along the body), and unrigged assets, are rejected. `python -m modularcharacter assemble` puts the parts of an accepted plan, from one or several source assets, on one shared skeleton as separate meshes ([Assembly](docs/ASSEMBLY.md)); it places parts where they were authored and does no fitting. `python -m modularcharacter validate` then checks the assembled file's structure, weights and materials, poses it, and looks for parts that cut into each other ([Validation](docs/VALIDATION.md)). `python -m modularcharacter export` writes a validated assembly as FBX files and a review GLB with an export manifest ([Export](docs/EXPORT.md)); `python tools/verify_unreal.py` imports them into Unreal Engine 5.9 and compares the result with Blender ([Unreal Import Verification](docs/UNREAL_VERIFICATION.md)). `python -m modularcharacter parameters` maps an asset's existing shape keys to a shared catalog of customization parameters and writes a deformation profile ([Customization Parameters](docs/PARAMETERS.md)); `export` lists them in its manifest by exported mesh and morph target, and `python -m modularcharacter customize` applies a preset of values to an exported character in Blender and writes a checked preview. No engine applies them yet.

`python -m modularcharacter segment` analyses a mesh that holds body and clothing in one object and smooths face labels given for it, measuring how ragged their boundary is before and after ([Segmentation](docs/SEGMENTATION.md), in Korean). It can render the asset from several directions and turn masks drawn over those renders into face labels. On request it cuts the faces along the boundary, in a copy, so that the boundary runs smoother. With `--separate` it writes one part file per label, checks each against the source on reading it again, and writes part records. Run inside a job workspace (`--job-workspace`), the parts carry the asset's pose profile and `plan` reads them from the workspace's `segmentation` folder; the gate rejects a part whose segmentation needs review. The masks can be drawn by a SAM 2 model installed locally (optional; neither the model nor PyTorch is a dependency), prompted with points, boxes or a few labelled faces, or with words per label that a local Grounding DINO (also optional) turns into boxes; the three can be given together. Nothing decides by itself what is clothing.

None of this has been validated on a real production character. Classification, segmentation of joined meshes, conversion of other poses and the unrigged route, canonical skeleton conversion, part fitting, and animation in Unreal Engine remain planned.

See [Architecture](docs/ARCHITECTURE.md), [Pipeline](docs/PIPELINE.md), [Pose Normalization](docs/POSE_NORMALIZATION.md), [Pose Classification](docs/POSE_CLASSIFICATION.md), [Pose Conversion](docs/POSE_CONVERSION.md), [Skeleton Fingerprint](docs/SKELETON_FINGERPRINT.md), [Compatibility Gate](docs/COMPATIBILITY.md), [Assembly](docs/ASSEMBLY.md), [Validation](docs/VALIDATION.md), [Export](docs/EXPORT.md), [Numeric Customization](docs/CUSTOMIZATION.md) (design, mostly not implemented), [Customization Parameters](docs/PARAMETERS.md), [Unreal Import Verification](docs/UNREAL_VERIFICATION.md) (run on 5.9.0), [Unreal Mutable Integration Proposal](docs/UNREAL_MUTABLE.md) (proposed, not implemented), [Results on Real Characters](docs/REAL_CHARACTER_RESULTS.md) (partial pass, nothing approved), [Roadmap](docs/ROADMAP.md), [Known Issues](docs/KNOWN_ISSUES.md), [Extraction](docs/EXTRACTION.md), [Asset Inspector](docs/ASSET_INSPECTOR.md), and [Development Guide](docs/DEVELOPMENT.md).

## Development
```powershell
python -m pip install -e ".[dev]"
ruff check .
pytest
```
To run the pipeline on an asset (needs Blender 4.5 LTS; set `BLENDER_BIN` or put `blender` on `PATH`):
```powershell
python -m modularcharacter extract "D:\Assets\character.fbx" --mode materials
python -m modularcharacter plan data\output\asset-<id> --target data\output\asset-<id>
```
Output goes to `data/output/asset-<id>/`. See [Extraction](docs/EXTRACTION.md) for options and [Asset Inspector Quickstart](docs/ASSET_INSPECTOR.md) for the report.

## License
The repository license must be selected before public distribution of implementation code or acceptance of external contributions. Third-party assets, models, weights, and datasets retain their own licenses.
