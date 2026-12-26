# Remote Branch Audit

Last audited: 2026-12-26
Repository: `devforgood/ModularCharacter`
Base branch: `main` (`952d2502315d90401eae3e3dd8ab8891c04fc668`)

This file records branch disposition separately from branch deletion. A merged branch may remain on GitHub until explicitly deleted. Commit-ahead counts are not sufficient to determine whether work is missing because squash merges create new commit IDs.

## Merged branches — cleanup candidates

The following branches are associated with PRs whose `merged_at` is set. Their changes are recorded as integrated; they do not need to be merged again.

| PR | Branch | Merge commit |
|---:|---|---|
| #53 | `feat/body-template-rigid-registration` | `952d2502315d90401eae3e3dd8ab8891c04fc668` |
| #60 | `fix/phase4c-adapter-input-validation` | `f568b35d4e3139a3e681ec892b32ad08d3df9ae0` |
| #59 | `feat/body-mesh-region-adapter` | `2fbe5088bb1afa598c76aadba1c17ee538d5c5dd` |
| #58 | `feat/region-blend-weight-contract-v2` | `3942c50ceefa708b7d2d449d01948a9370efa324` |
| #56 | `feat/body-region-deformation-confidence` | `3f22e3b1e176b78effe94eea47258ea1d3336349` |
| #55 | `feature/body-template-registration-v1` | `193676ea4ba27efc3e65769496a3462c9e30c510` |
| #54 | `test/comfyui-cross-process-resume` | `bbb3bc8c29109a36189d0fd4c57af6d50f50ce38` |
| #52 | `feat/body-template-profile-phase2-clean` | `0c1dfeb12b3f06fe8761d24ec3302afaf9eca68b` |
| #50 | `feat/body-reconstruction-phase1-refresh` | `0fa52530d9129c22886ef8036ebc7472edb9bf5a` |
| #49 | `feat/deformation-edge-length-distribution` | `4a96dec14f5563acabbf7501d5883ee5cfad273e` |
| #48 | `feat/repaint-diagonal-line-detection-main` | `3090a5b5ff62af5f4eea11507de9bc5c651a78b5` |
| #47 | `fix/blender-repaint-case-count` | `0d4928321b662307dc71378e3ba959159989524e` |
| #44 | `feat/explicit-fbx-manifest-contract` | `b5580f8e04642334d15ad5ad8aed2d5015a369b0` |
| #43 | `docs/update-remote-first-roadmap` | `4539a12940073cfb90792e148a720228661e3a2d` |
| #42 | `feat/animation-track-coverage` | `c9feaf5abf5c20da5ba5511e12ce874a55032e4e` |
| #41 | `docs/remote-first-roadmap` | `fdb30cbf5f3c172aa66647da250a9816e011611e` |
| #40 | `fix/blender-fixture-regressions` | `daffc1a7f75c70e4e7dfefd2947739afd6dcd846` |

Status: 17 merged branches recorded. Branch deletion has not been performed.

## Unmerged branches — review disposition

No open PRs were found at the time of this audit. These branches remain on the remote, but their associated work appears superseded or intentionally discarded. Do not merge them as-is.

| Branch | Related PR / evidence | Assessment |
|---|---|---|
| `feat/body-template-profile-phase2` | PR #51 closed without merge; PR #52 merged the clean replacement | Superseded by `feat/body-template-profile-phase2-clean`; no merge needed |
| `feat/region-blend-weight-contract` | PR #57 closed without merge; PR #58 merged the v2 replacement | Superseded by v2; main already contains the normalization contract and expanded tests |
| `feat/repaint-diagonal-line-detection` | PRs #45/#46 closed without merge; PR #48 merged the `-main` replacement | Superseded by `feat/repaint-diagonal-line-detection-main`; no merge needed |
| `feature/body-reconstruction-phase1` | PR #39 closed without merge; PR #50 merged the refreshed implementation | Superseded by `feat/body-reconstruction-phase1-refresh`; no merge needed |
| `feat/texture-contamination-evidence` | No associated PR found; latest branch commit deletes `tests/test_texture_contamination_evidence.py` as a duplicate draft | No remaining test file to port; existing contamination pipeline is already in main. Do not merge |

## Audit conclusion

- Open PRs: 0.
- Merged remote branches recorded: 17.
- Unmerged remote branches reviewed: 5.
- Unmerged branches that currently require a merge: 0 based on the reviewed PR history and file-level checks.
- Remote branches deleted: 0.

Re-run this audit before cleanup. Never delete a branch solely because its ahead/behind counts are non-zero; verify its PR merge state and whether its changes are represented in the current main tree.
