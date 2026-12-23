# AI Models and Dependency Policy

## Principles

- Local inference is the default.
- No paid hosted inference API is required by the core pipeline.
- Keep model integrations optional and replaceable.
- Review source-code, model-weight, and training-data licenses separately.
- Do not redistribute weights or datasets unless their terms explicitly permit it.
- Record model version, checksum, license URL, and inference settings in each run manifest.

## ComfyUI

`material refine --mode full` ([Material Refinement](MATERIAL_REFINEMENT.md#full-mode)) talks to a ComfyUI server the user runs. ComfyUI's source, its custom nodes and every model a workflow loads are not part of this repository and are not distributed with it; each has its own license, which the user must check for their use. The run manifest records the workflow file's hash and the model file names the workflow gives. It cannot record model checksums or license URLs, which the policy above asks for: add them by hand where a result is to be published.

## Models used in recorded runs

Weights are never in this repository. Licenses are as the model pages state them on 2026-12-22; check them again before publishing anything made with them.

| Model | File and SHA-256 | License | Used by |
|---|---|---|---|
| SAM 2.1 small | `sam2.1_hiera_small.pt`, `6d1aa6f3…5dc4d38` | Apache 2.0 | `segment --sam2-*` |
| Grounding DINO tiny | `model.safetensors`, `1a2412ef99bd…042f3` | Apache 2.0 | `segment --sam2-text` |
| CLIPSeg rd64 refined | `model.safetensors`, `d00ca85d…9307f55` | Apache 2.0 (model page, 2026-12-24); the terms of its training data were not reviewed | `segment --hair` |
| MediaPipe Face Landmarker | `face_landmarker.task`, `64184e22…0bc9ff` | not checked: MediaPipe's code is Apache 2.0, read the model card before use beyond development | `face regions` |
| Stable Diffusion XL base 1.0 | `sd_xl_base_1.0.safetensors`, `31e35c80…3f7e5b` | CreativeML Open RAIL++-M | `material refine --mode full` with `config/comfyui/refine_base_color.sdxl_base.json`, and `face repair`, where the registry has it as `approved` by the owner on 2026-12-23 (`config/comfyui/models.json`) |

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
