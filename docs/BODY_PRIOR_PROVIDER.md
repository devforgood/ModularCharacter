# Body Prior Provider Contract

Issue: [#89](https://github.com/devforgood/ModularCharacter/issues/89)

## Purpose

Define a model-agnostic boundary for learned human-body priors without importing a model framework into Core. A provider fits an optional prior to hash-bound observations and returns parameters, joints, landmarks, residuals and uncertainty. It does not modify the source mesh, generate an approved asset, or bypass human review.

## Core API

- `BodyPriorModelInfo`: provider/model identity, exact artifact SHA-256, license status and references, runtime requirements, and supported devices.
- `BodyPriorFitRequest`: source and template-profile hashes, coordinate convention, unit scale, observed landmarks, device and serializable options.
- `BodyPriorFitResult`: model identity, matching input hashes, fit status, confidence, parameters, joints/landmarks, residual RMS and review reasons.
- `BodyPriorProvider`: a protocol exposing `model_info` and `fit(request)`.

Core uses only the Python standard library for this contract. Concrete adapters may add optional dependencies outside Core.

## Status semantics

| Status | Meaning |
|---|---|
| `fitted` | A fit was produced with an explicit confidence value. Still requires downstream geometric validation and review. |
| `needs_review` | A result exists but uncertainty or fit diagnostics require review; at least one reason is mandatory. |
| `unavailable` | The provider or model artifact cannot be used in the current environment; a message is mandatory. |
| `failed` | The fit operation failed; a message is mandatory. |

A missing model must not be silently substituted with another artifact. An artifact hash identifies the exact weights; license status defaults to `unknown` and is not inferred from the repository's code license. Training-data terms are tracked separately.

## Safety and integration rules

1. Keep source mesh and source workspace immutable.
2. Verify request hashes and coordinate conventions before inference.
3. Record exact model artifact hash and all available code, weight and training-data license references.
4. CPU is the default; CUDA is an explicit request and must be supported by the provider.
5. Never treat model confidence as geometric validity or approval.
6. Route low confidence, missing provenance, poor residuals and unsupported anatomy to review.
7. Convert provider output into existing body-template/region assessment contracts; do not create a parallel approval state.
8. Surface generation and mesh integration are later stages and require independent topology, intersection, seam and attribute-preservation checks.

## Current scope

The contract and deterministic mock tests are implemented. No learned model adapter, model weights, inference framework, geometry synthesis or real-character validation is included in this slice.
