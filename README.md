# ModularCharacter

**A local-first factory for extracting, normalizing, and recombining 3D character parts.**

ModularCharacter turns existing character assets into reusable parts and assembles new characters from compatible parts. It is designed for unknown input organization, topology, materials, poses, and rigging states.

## Product decisions

- **Skeleton policy: Hybrid.** Preserve the source skeleton by default. Convert to a versioned project canonical skeleton only through an explicit, validated mapping and weight/deformation pipeline.
- **First automated assembly: Same-skeleton only.** The MVP accepts parts with verified matching skeleton structure and bind pose. It does not implicitly retarget unrelated rigs.
- **Automation: Full as a goal.** Confidence, provenance, diagnostics, and review artifacts remain visible.
- **Runtime target: Unreal Engine 5.9.** Blender/Python owns the asset factory; Unreal owns engine import and runtime assembly.

## Goals

- Inspect unknown FBX/OBJ/GLB/glTF/BLEND assets.
- Classify and extract head/face, hair, body, clothing, and accessories.
- Preserve geometry, UVs, materials, transforms, and skin weights.
- Profile skeletons independently of display names.
- Assemble only verified compatible parts in the first milestone.
- Export game-ready assets and metadata for Unreal Engine 5.9.
- Run locally without paid hosted inference APIs.

## Pipeline

`Ingest → Inspect → Classify → Segment → Extract → Normalize → Skeleton Profile → Compatibility Gate → Assemble → Validate → Export`

## Part taxonomy

Top-level groups are `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`. Use `subcategory` for details such as face, armor, footwear, gloves, and facial hair. The schema is the canonical contract.

## Design principles

1. Inspect before modifying.
2. Deterministic geometry first; AI-assisted inference for ambiguous regions.
3. Preserve original assets and source skeletons.
4. Fail closed when skeleton compatibility is unknown.
5. Record confidence, provenance, decisions, and warnings.
6. Keep AI models replaceable and review code, weights, and dataset licenses independently.

## Technology

- Blender + Python for inspection and mesh processing.
- Optional local AI adapters for semantic classification and segmentation.
- JSON Schema for interchange contracts.
- Unreal Engine 5.9 for final import and runtime modular-character behavior.

No specific AI model is a mandatory dependency until its license, hardware requirements, and measured quality are verified.

## Status

The repository currently contains a Blender background inspector, schema validation, and generated fixture tests. Semantic classification, segmentation, extraction, skeleton profiling, compatibility, assembly, and Unreal integration are planned, not yet implemented. See [Roadmap](docs/ROADMAP.md), [Architecture](docs/ARCHITECTURE.md), and [Pipeline](docs/PIPELINE.md).

## Development

```powershell
python -m pip install -e ".[dev]"
ruff check .
pytest
```

For Blender inspection, see [Asset Inspector Quickstart](docs/ASSET_INSPECTOR.md). Blender tests require a supported Blender installation.

## License

The repository license must be selected before public distribution of implementation code or acceptance of external contributions. Third-party assets, models, weights, and datasets retain their own licenses.
