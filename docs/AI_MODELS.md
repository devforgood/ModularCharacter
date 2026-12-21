# AI Models and Dependency Policy

## Principles

- Local inference is the default.
- No paid hosted inference API is required by the core pipeline.
- Keep model integrations optional and replaceable.
- Review source-code, model-weight, and training-data licenses separately.
- Do not redistribute weights or datasets unless their terms explicitly permit it.
- Record model version, checksum, license URL, and inference settings in each run manifest.

## Candidate capability groups

| Capability | Candidate direction | Notes |
|---|---|---|
| 2D semantic/instance segmentation | SAM-family models | Useful for rendered multi-view masks; not a direct solution to mesh topology |
| Object detection | Grounding DINO-family models | Text-conditioned detection on rendered views; verify current license and weight terms |
| 3D point/mesh understanding | Point-cloud or mesh segmentation models | Evaluate on actual character assets; topology and domain shift are major risks |
| Geometry processing | Blender, BMesh, Open3D | Deterministic geometry operations should remain the foundation |
| Texture/material analysis | Image segmentation and vision models | Treat as auxiliary evidence, especially for face and skin regions |

These are research candidates, not locked dependencies. Their current repositories, licenses, checkpoints, hardware needs, and commercial-use terms must be reviewed before adoption.

## Evaluation protocol

Use a small, legally usable test set covering:
- separate and joined meshes
- realistic and stylized characters
- different poses and proportions
- overlapping hair and clothing
- multi-material and single-material assets
- clean and noisy topology
- rigged and unrigged inputs

Measure:
- category precision/recall
- boundary quality
- extraction success rate
- UV/material preservation
- mesh validity
- assembly seam quality
- processing time and peak VRAM

## Human review

Low-confidence predictions, ambiguous face/hair boundaries, and destructive topology operations must produce review artifacts. Full automation is the product goal, but the system must expose uncertainty rather than hide failures.
