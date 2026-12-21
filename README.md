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

The part taxonomy is extensible and must support nested parts and multiple meshes per category.

## Technology direction

- **Blender + Python** — primary 3D inspection, mesh processing, automation, and export environment.
- **Local AI models** — candidate tools for visual recognition and segmentation; model selection is gated by accuracy, hardware requirements, and license review.
- **Python** — orchestration, schemas, testing, and pipeline services.
- **Unreal Engine 5.9** — target runtime and asset validation environment.

No specific AI model is a mandatory dependency until its license and suitability are verified.

## Repository layout

```text
config/       Pipeline configuration
docs/         Architecture, pipeline, model and roadmap documentation
schemas/      JSON schemas for character and part metadata
scripts/      Developer and pipeline entry points
src/          Core pipeline, AI adapters, Blender integration and exporters
tests/        Unit and integration tests
data/         Local input, intermediate and output assets (not committed)
models/       Locally installed model weights (not committed)
```

## Development status

This repository is at the architecture and foundation stage. The first implementation milestone is **asset inspection and a reproducible Blender batch-processing harness**, before attempting fully automatic segmentation.

See [Architecture](docs/ARCHITECTURE.md), [Pipeline](docs/PIPELINE.md), [AI model policy](docs/AI_MODELS.md), and [Roadmap](docs/ROADMAP.md).

## License

The repository license will be selected before public distribution of implementation code. Third-party models, weights, datasets, and sample assets retain their own licenses.
