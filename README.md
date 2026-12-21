# ModularCharacter

**An automated 3D character part extraction, normalization, and recombination pipeline.**

ModularCharacter is a local-first toolchain for turning existing 3D character assets into reusable modular parts and assembling new characters from compatible parts.

The initial target is an automated pipeline that accepts character assets with unknown mesh topology, object organization, materials, and rigging state.

## Goals

- Inspect imported character assets and infer their structure.
- Segment and extract reusable parts: head/face, hair, body, and clothing.
- Preserve or reconstruct geometry, materials, UVs, and useful metadata.
- Normalize coordinate systems, proportions, pose, and skeleton compatibility.
- Assemble parts from different source characters into a coherent character.
- Export game-ready assets for Unreal Engine 5.9.
- Run locally without requiring paid cloud APIs.

## Design principles

1. **Inspect before modifying** — never assume an input asset has a known hierarchy or rig.
2. **Geometry-first, AI-assisted** — use deterministic mesh processing wherever possible; use AI for ambiguous recognition and segmentation.
3. **Non-destructive processing** — preserve source assets and write derived artifacts to separate output directories.
4. **Human-reviewable automation** — record confidence, decisions, warnings, and provenance for every generated part.
5. **Replaceable components** — keep segmentation models, reconstruction methods, and exporters behind clear interfaces.
6. **License-aware dependencies** — verify code, model-weight, and dataset licenses independently before bundling or distributing them.

## Planned pipeline

`Import → Inspect → Classify → Segment → Extract → Normalize → Rig → Assemble → Validate → Export`

## Initial part categories

| Category | Description |
|---|---|
| Head / Face | Head geometry and facial region |
| Hair | Scalp hair, facial hair, and hair accessories |
| Body | Base body mesh and exposed skin regions |
| Clothing | Garments, armor, shoes, gloves, and wearable accessories |

The part taxonomy is extensible and must support nested parts and multiple meshes per category. These four are top-level groups; `schemas/part.schema.json` currently uses a finer flat list, and the two are not reconciled yet (see [Known Issues](docs/KNOWN_ISSUES.md), KI-9).

## Technology direction

- **Blender + Python** — primary 3D inspection, mesh processing, automation, and export environment.
- **Local AI models** — candidate tools for visual recognition and segmentation; model selection is gated by accuracy, hardware requirements, and license review.
- **Python** — orchestration, schemas, testing, and pipeline services.
- **Unreal Engine 5.9** — target runtime and asset validation environment.

No specific AI model is a mandatory dependency until its license and suitability are verified.

## Repository layout

Present today:

```text
docs/         Architecture, pipeline, model, roadmap and development documentation
schemas/      JSON schemas for inspection reports, and drafts for character and part metadata
scripts/      Blender entry points (currently the asset inspector)
src/          Python package; `core.inspection` holds the inspection logic that does not need Blender
tests/        Unit tests, schema tests and Blender end-to-end tests
```

Planned, not created yet:

```text
config/       Pipeline configuration
data/         Local input, processed and output assets (not committed)
models/       Locally installed model weights (not committed)
```

AI adapters, Blender integration modules and exporters described in the architecture will live under `src/` once implemented.

## Development status

Phase 1 (asset inspection) is implemented. A Blender background-mode inspector imports FBX/OBJ/GLB/glTF assets and writes a JSON report on meshes, topology, materials, textures, rig, shape keys and animation without modifying the source; a report can be converted into a character record. It is tested end to end against Blender 4.5 LTS with a generated asset and has not been validated on real character assets yet. Every later pipeline stage is design only.

## Getting started

```powershell
python -m pip install -e ".[dev]"
ruff check .
pytest
```

To inspect an asset with Blender, follow the [Asset Inspector Quickstart](docs/ASSET_INSPECTOR.md).

## Documentation

| Document | Contents |
|---|---|
| [Asset Inspector Quickstart](docs/ASSET_INSPECTOR.md) | Running the inspector, report contents, limitations |
| [Development Guide](docs/DEVELOPMENT.md) | Setup, checks, the two Python runtimes, local data rules |
| [Architecture](docs/ARCHITECTURE.md) | Components, module responsibilities, processing contract |
| [Pipeline](docs/PIPELINE.md) | Stage-by-stage design |
| [AI model policy](docs/AI_MODELS.md) | Model selection, licensing, evaluation protocol |
| [Roadmap](docs/ROADMAP.md) | Phases and current status |
| [Known Issues](docs/KNOWN_ISSUES.md) | Defects, inconsistencies and open decisions |

## License

The repository license will be selected before public distribution of implementation code. Third-party models, weights, datasets, and sample assets retain their own licenses.
