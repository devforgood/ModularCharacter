# Body Prior Model Evaluation

Issue: https://github.com/devforgood/ModularCharacter/issues/89
Contract: https://github.com/devforgood/ModularCharacter/pull/100

## Decision

Use **Meta MHR as the first integration candidate** and keep **Google GNM Body as the comparison/fallback candidate**. Do not integrate SMPL-X or STAR model assets into the commercial pipeline unless a suitable commercial license is obtained.

This is a candidate selection for a local prototype, not a legal opinion or a claim that the models have been validated on our hardware.

## Candidate comparison

| Candidate | Model capability | Runtime / footprint evidence | License finding | Decision |
|---|---|---|---|---|
| Meta MHR | Parametric full-body model; 45 identity parameters (20 body, 20 head, 5 hands), 204 pose parameters, 72 expression parameters; 7 LODs; differentiable PyTorch forward pass | Python >= 3.12 and PyTorch. Pure-PyTorch LOD 1 assets are documented as about 25 MB. CPU is supported; PyMomentum offers a fast CPU solver. | Repository declares Apache-2.0. Its LICENSE includes a separately attributed MIT tongue-animation component. Preserve notices and verify the exact downloaded release archive and assets before redistribution. | First integration candidate |
| Google GNM Body | Preview parametric body/head/hands model; 37,105 vertices; 352 identity dimensions; 64 control joints and 88-joint deformation rig | Python >= 3.12; NumPy/JAX/PyTorch/TensorFlow backends. No GTX 1060 benchmark found. Initial body release has no trained pose-corrective layers. | Repository and body guide declare Apache-2.0. The guide says raw scans and per-subject data are not distributed. | Secondary candidate; evaluate after MHR |
| SMPL-X | Full body, hands and face; 10,475 vertices and 54 joints | Python/PyTorch ecosystem; exact local runtime not benchmarked here | The commonly distributed SMPL-X model/software license is for non-commercial research. A separate SMPL-X Body subset has a CC BY 4.0 license, but that subset excludes shape blendshapes and the tools for creating bodies from the full model. Do not assume this grants commercial use of the full fitting model. | Exclude pending commercial license/legal review |
| STAR | Parametric articulated human body model | Runtime not benchmarked | Official license page states academic research terms and points commercial users to a separate licensing route. | Exclude pending commercial license |

## Why MHR first

1. Its parameterized identity and pose representation is a natural body prior for fitting an incomplete mesh.
2. The documented pure-PyTorch API can run on CPU without requiring the PyMomentum extension.
3. LOD 1 assets are documented at approximately 25 MB, making a low-cost prototype practical to investigate.
4. The repository declares Apache-2.0, subject to preserving the license and third-party notices.
5. The model is differentiable, allowing an optimization loop to fit shape/pose parameters to observed source geometry.

MHR is not itself a mesh-completion algorithm. The proposed adapter must implement robust fitting against surviving source regions and landmarks, then evaluate the generated complete body as a candidate for downstream region blending and review.

## Proposed reconstruction flow

1. Keep the source mesh immutable and compute its SHA-256.
2. Run existing body-region assessment and identify reliable observed regions.
3. Generate stable landmarks and sampled surface points from reliable regions only.
4. Fit MHR identity parameters (body first; head/hands only when evidence supports them) with robust point-to-surface and landmark losses.
5. Add anatomical and symmetry priors with conservative weights; do not force symmetry where the source provides credible asymmetry.
6. Generate a complete body candidate from the fitted parameters.
7. Compare candidate against observed regions using per-region residuals, normal consistency, bounds and intersection checks.
8. Preserve reliable source geometry; use the candidate only to fill missing/low-confidence regions.
9. Route large residuals, unsupported body proportions, or low confidence to manual review.
10. Record model ID, version, exact artifact SHA-256, code/weights license references, parameters, residuals and source/template hashes in the existing approval workflow.

## Hardware and environment constraints

- Existing local ComfyUI environment is Python 3.11.9. MHR and GNM document Python >= 3.12, so test them in a separate Python 3.12 environment; do not upgrade or contaminate the existing ComfyUI environment.
- Start with CPU execution. The GTX 1060 6 GB is not a requirement for the first adapter.
- MHR model vertices are documented in centimeters (the official MHR-to-SMPL conversion explicitly converts centimeters to meters). Convert units explicitly; do not infer axes from unit conventions. The MHR-to-Blender axis transform must be established with a known-pose fixture and validated landmark directions before fitting.
- MHR's documented 25 MB LOD 1 asset size is not a measure of total runtime memory. PyTorch, optimizer state, mesh buffers and Blender may consume substantially more RAM.
- No MHR/GNM run has yet been performed on the user's GTX 1060 or local Blender environment. GPU compatibility, latency and peak RAM remain unverified.
- Do not bundle downloaded model assets in the repository until the exact release archive, license and redistribution terms are checked.

## Implementation sequence

### MHR adapter prototype
- Add an optional dependency group isolated from Core.
- Implement MHRBodyPriorProvider behind BodyPriorProvider.
- Keep import lazy so the base package works without PyTorch/MHR installed.
- Expose CPU as default; permit CUDA only after a runtime capability check.
- Fit a deterministic synthetic damaged-body fixture first.
- Emit fit parameters, generated vertices, landmark positions, residual metrics and review reasons; do not mutate input geometry.

### Validation gates
- Contract tests pass without optional model dependencies.
- Optional adapter tests skip cleanly when MHR assets/dependencies are absent.
- CPU benchmark records wall time and peak process memory.
- Blender integration validates coordinate conversion, scale, topology, normals and source preservation.
- Real character validation checks missing limb/torso regions, body proportions, skin-clothing overlap and seam artifacts.
- Commercial asset use remains blocked until the exact model/asset licensing and notices are approved.

## Sources

- MHR repository and installation/runtime documentation: https://github.com/facebookresearch/MHR
- MHR Apache-2.0 license and third-party notices: https://github.com/facebookresearch/MHR/blob/main/LICENSE
- GNM Body model guide and limitations: https://github.com/google/GNM/blob/main/gnm/shape/README_BODY.md
- GNM Apache-2.0 license: https://github.com/google/GNM/blob/main/LICENSE
- SMPL-X software/model license: https://github.com/vchoutas/smplx/blob/main/LICENSE
- SMPL-X Body subset license: https://smpl-x.is.tuebingen.mpg.de/bodylicense.html
- STAR license: https://star.is.tue.mpg.de/license.html

## Evidence status

- Public repository documentation and license files inspected: yes.
- Exact model asset archives and their checksums inspected: no.
- Local Python 3.12 installation: no.
- MHR/GNM inference or parameter fitting executed: no.
- GTX 1060 6 GB benchmark: no.
- Blender real-character validation: no.


## First adapter implementation status

An optional CPU-first MHR adapter has been added in `src/modularcharacter/providers/mhr_body_prior.py`.
It uses the pure-PyTorch LOD1 API (`from mhr import MHR`) and optimizes only the 20 body identity coefficients against reliable surface samples. The pose, head, hands and facial expression remain neutral. A robust symmetric nearest-vertex loss is used as an initial fitting baseline, not as a final production-quality surface registration method.

The adapter requires a caller-supplied proper-rotation transform from MHR coordinates to the project's Blender frame. The transform translation is interpreted in centimetres; generated vertices and observed samples are converted to metres. This transform is intentionally not guessed: MHR axis/origin mapping must be established with a known-pose fixture before a real fit can be trusted.

Candidate geometry is written to a separate ASCII PLY file. The adapter refuses to overwrite an existing candidate, hashes both file and topology, and always marks the result `needs_review`. It does not blend the candidate into the source mesh, recover clothing, optimize pose, or approve geometry.

The optional dependency group is `body-prior-mhr`; use a separate Python 3.12+ environment. Existing Python 3.11/ComfyUI installations should not be modified. The implementation has not yet been run against downloaded MHR assets, a real character, Blender or GTX 1060 hardware.


## Candidate handoff and validation gate

A successful MHR fit writes two separate files in the configured output directory:
- the PLY candidate mesh;
- a hash-bound `*-fit-result.json` sidecar containing source/profile hashes, model provenance, fit metrics and mesh artifact metadata.

Before any manual geometry review, run:

```bash
modularcharacter body-prior-candidate \
  --fit-result <fit-result.json> \
  --source <original-source-mesh> \
  --template <template-profile.json> \
  --artifact-root <mhr-output-directory> \
  --output <body-prior-review-report.json>
```

This gate verifies source and template bindings, candidate file hash, ASCII PLY structure, vertex/triangle counts and topology hash. Its report is always `needs_review` and `approval_ready: false`. It does not create an approval record and cannot be passed directly to the existing `body-review` command: that workflow requires per-region candidate coverage assessments and Blender geometry validation against the actual source/candidate pair.

The MHR mesh still has a different topology from the source. The next integration stage must register the candidate to the source, transfer only approved missing-region surfaces, preserve reliable source regions, and then produce the existing schema 1.1 per-region report plus topology and geometry-validation artifacts. Only that downstream report can enter the existing hash-bound body-region approval workflow.
