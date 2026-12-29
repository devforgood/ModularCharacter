# Body Template

Issue: [#38](https://github.com/devforgood/ModularCharacter/issues/38). `body-template` makes the
template that [`body-fit`](BODY_FIT.md) compares a body with: a mesh, its regions and its landmarks.
It starts from the base mesh of MakeHuman and needs no Blender.

## Why MakeHuman

Decided on 2026-12-29. Its base mesh, targets, rigs and weights are CC0 1.0, so what is made from
them can be used and passed on freely, and the mesh marks its own joints. The **program** MakeHuman and
its Blender add-on MPFB2 are GPLv3: none of their code is used here, and none may be copied in.

## Download

The files are not part of this repository; `models/` is ignored by git. They come from the tag
`v2.0.18` of MPFB2 (commit `d0a32e57a7f915cb2f2b95410e2117648c7bbb7e`), whose `LICENSE.ASSETS.md`
states the license of the data:

```powershell
$from = "https://raw.githubusercontent.com/makehumancommunity/mpfb2/v2.0.18/src/mpfb/data"
$to = "models/body-template/makehuman-v2.0.18"
New-Item -ItemType Directory -Force $to
foreach ($file in "3dobjs/base.obj", "rigs/standard/weights.mixamo.json",
    "targets/macrodetails/caucasian-female-young.target.gz",
    "targets/macrodetails/caucasian-male-young.target.gz") {
  Invoke-WebRequest "$from/$file" -OutFile "$to/$(Split-Path $file -Leaf)"
}
Get-FileHash "$to/*"
```

| File | SHA-256 |
|---|---|
| `base.obj` | `8e761e6624b8f54536409135d1636da63b32486a90d4897f84e121d144f6fb4c` |
| `weights.mixamo.json` | `4561be4d7c0093d70e3dba4fbacbbbb6d66781573779fb12a0509cefa181b8ae` |
| `caucasian-female-young.target.gz` | `e9d6212373ac5f1e2c596fa145e363385f4d169c3c6c88ede3bab93b681af041` |
| `caucasian-male-young.target.gz` | `ffe69537e53148edff2776204ba48cf3bf1f3cbc72966592c8a562ab80b07333` |

The hashes are not checked by the command. The profile records those of the files it was made from.

## Use

```powershell
python -m modularcharacter body-template models/body-template/makehuman-v2.0.18/base.obj `
  --weights models/body-template/makehuman-v2.0.18/weights.mixamo.json `
  --target models/body-template/makehuman-v2.0.18/caucasian-female-young.target.gz `
  --id female
```

`--target` may be repeated, and `FILE=0.5` applies half of it. Any target of MakeHuman works. Without
one the body is the neutral base mesh. Choose a body close to the character: `body-fit` moves a region,
it does not turn or scale it.

In `data/output/body-template/<id>/` (`--output-root` changes the folder; an older result with the
same `--id` is replaced):

| File | What it is |
|---|---|
| `template-body.obj` | The body in metres, standing on the ground, facing -Y once Blender has imported it |
| `template-profile.json` | The [profile](../schemas/body-template-profile.schema.json), for `body-fit --template`. It is bound to the hash of the mesh; another shape is another `template_version` |
| `template-landmarks.obj` | A small marker for each landmark, named after it, to look at in Blender beside the body |
| `fit-request-draft.json` | A [`body-fit` request](BODY_FIT.md) with every landmark, the neighbouring regions and empty limits |

Exit code 0 when written, 2 when an input cannot be used.

To complete the draft, enter `vertex_index` and `confidence` for the landmarks found on the character,
**delete the others**, and enter the limits. `body-fit` refuses it while a `null` is left. It also
refuses landmarks and neighbours of regions that the assessment does not name.

## Regions and landmarks

There are 14 regions: `torso`, `head`, and for each side (`_l`, `_r`) `upper_arm`, `forearm`, `hand`, `thigh`,
`shin`, `foot`. A face belongs to the region whose bones hold it most. Left is the body's own left, +X.

There are 120 landmarks. MakeHuman marks a joint inside the body, but a landmark must lie on the
surface, so it is the place where a ray from the joint leaves the body.

| Landmarks | Where |
|---|---|
| `chest_`, `waist_`, `pelvis_`, `neck_` + `front`, `back`, `left`, `right` | Around the trunk |
| `head_top`, `head_back`, `head_front`, `head_left`, `head_right`, `nose_bridge` | On the head |
| `shoulder_l_`, `hip_l_` + `front`, `back`, `outer` | Where the limb begins |
| `elbow_l_`, `wrist_l_`, `knee_l_`, `ankle_l_` + `front`, `back`, `outer`, `inner` | Around the joint, square to the limb |
| `upper_arm_l_`, `forearm_l_`, `thigh_l_`, `shin_l_`, `hand_l_` + the same four | Halfway along; on the hand, halfway to the middle knuckle |
| `hand_l_tip` | Tip of the middle finger |
| `foot_l_` + `top`, `sole`, `outer`, `inner`, `heel`, `tip` | On the foot |

`outer` and `inner` are away from and towards the body in the pose of the template, with the arms held
down and out. On the hand they are its back and its palm.

**Shared landmarks.** Those at the neck and at a joint belong to both regions that meet there. When only
one of the two is off, leave them out of the request: they hardly moved, and pull the one displacement
of the region towards zero.

## What was tried

On 2026-12-29, with the files above:

- The neutral body is 1.666 m tall, the female one 1.605 m, the male one 1.748 m. All have 13,380
  vertices. Regions and landmarks were looked at in Blender on the female and the male body.
- The left hand of the female body was moved by 25 mm in a copy, fading out along the wrist, and `body-fit` brought
  it back, with the nearest vertex for each landmark. The median distance of the hand from the
  template fell to 6 mm, and to 16 mm when the landmarks of the wrist were given too.

## Limits

- A landmark lies on the surface, not on a vertex. On a mesh as coarse as the template, the nearest
  vertex is about 6 mm away, at most 17 mm; that error goes into the fit. A denser mesh has less.
- Nobody has placed these landmarks on a real character yet. Nothing finds them there by itself.
- The template stands with its arms down and out. A character in another pose does not fit it.
- Fingers and toes, eyes, teeth and hair are not regions. The mesh is a body without clothes.
