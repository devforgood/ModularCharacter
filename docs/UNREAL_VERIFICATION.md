# Unreal Import Verification (manual)

**Status: a procedure to run, with no results yet.** Nothing in this project has been opened in Unreal Engine ([KI-21](KNOWN_ISSUES.md), [KI-22](KNOWN_ISSUES.md)). This page says how to check the exported files in Unreal Engine 5.9 by hand and what to write down. It was written without access to Unreal: menu and option names may differ in 5.9, and every "expected" value below is an assumption under test, not a fact.

When it has been run, record the results in the table at the end, change the documents the table names, and close or update the known issues.

## 1. Build the sample

```powershell
python tools\build_unreal_sample.py --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

This writes `data\output\unreal-sample\`:

```text
character\export\SK_Sample_Body01.fbx       the body, on the whole skeleton
character\export\SK_Sample_Clothing01.fbx   a sleeve on the left upper arm
character\export\SK_Sample.fbx              both on one skeleton
character\export\export.json                export manifest
character\customized\preset-*\preview.glb   the shape Blender gets for each preset
expected.json                               the numbers to compare with
```

The sample is a generated test rig: a box for a body, a small box for a sleeve, 19 bones named `Bone01` to `Bone19`. It is enough to check axes, scale, the skeleton and morph targets. It says nothing about how a real character looks.

What it contains, in Blender's frame (Z up, the character faces -Y, metres):

- Body: a box from (-0.15, -0.15, 1.05) to (0.15, 0.15, 1.35). Morph target `Wide` moves the +X side out by 0.05. Morph target `Tall` raises the four top corners by different amounts: 0.04 at (-X, -Y), 0.08 at (-X, +Y), 0.12 at (+X, -Y), 0.16 at (+X, +Y).
- Sleeve: a 0.1 box on the character's left arm (+X). Morph targets `Bulge` (doubles its Y size) and `Long`.
- The feet bones point towards -Y, the direction the character faces.

`expected.json` lists file and mesh names, the bones with their parents, the morph targets of each mesh, the parameters, and for three presets the bounds of each mesh in Blender metres and in Unreal centimetres **if** import converts as assumed: 1 unit = 100 cm, X stays, Y flips, Z stays.

## 2. Import

In an empty Unreal Engine 5.9 project:

1. Import `SK_Sample_Body01.fbx` as a Skeletal Mesh with morph targets enabled, letting it create a new Skeleton. Keep the import settings at their defaults and write down any you change.
2. Import `SK_Sample_Clothing01.fbx` as a Skeletal Mesh, choosing the Skeleton created in step 1.
3. Import `SK_Sample.fbx` separately, with its own new Skeleton.

## 3. Check and record

| # | Check | Expected if the assumptions hold |
|---|---|---|
| 1 | Each file imports without errors; note every warning | no errors |
| 2 | Body mesh bounds, in cm | X -15..15, Y -15..15, Z 105..135 |
| 3 | Which way is up, and which way do the feet bones point | up is +Z; the feet point along one horizontal axis — write down which |
| 4 | Which side is the sleeve on, in Unreal's X/Y | X 22.9..32.9 if X stays; write down what it is |
| 5 | Skeleton: number of bones, and the root | 19 bones, root `Bone01`, **no** extra bone named `Armature` above it |
| 6 | Bone names and parents | as in `expected.json` → `skeleton.bones` |
| 7 | Morph targets on the body | `Wide`, `Tall` |
| 8 | Morph targets on the sleeve | `Bulge`, `Long` |
| 9 | Body with all morph targets at 0 | top at Z 135. In Blender the source had `Tall` at 0.5; whether Unreal starts at 0 is one of the questions |
| 10 | `Wide` = 1 on the body | X max goes from 15 to 20; nothing else moves |
| 11 | `Tall` = 1 on the body | the four top corners rise by 4, 8, 12 and 16 cm. **Which corner rises by 16** tells how X and Y were converted: (+X, -Y) if Y flips |
| 12 | The sleeve file is accepted against the body's Skeleton | yes, without a skeleton-mismatch prompt |
| 13 | Body as leader, sleeve following with Leader Pose; rotate the left upper arm bone | the sleeve follows the arm |
| 14 | With Leader Pose set, set `Bulge` on the sleeve component, and separately set a morph target on the leader | write down whether each component needs its own morph target values |
| 15 | Combined file: one mesh or two, and its material slots | write down what it is |
| 16 | Materials: `Skin`, `Trim`, `Cloth` | write down the names and count Unreal creates |

### Bone-driven parameters

`expected.json` → `parameters` lists `shoulder_width` with two `bone_translation` bindings (offset ±0.027 m in X) and `hip_width` (±0.015 m). In Blender, moving the head of the left upper arm bone by +0.027 m in X moves the sleeve's bounds from X 22.9..32.9 cm to 25.6..35.6 cm (`presets.wide`).

| # | Check | Expected if the assumptions hold |
|---|---|---|
| 17 | Move the left shoulder bone by 2.7 cm along the axis that corresponds to Blender's +X, in component space, with a bone-modifying node in an Animation Blueprint or a control rig | the sleeve bounds become X 25.6..35.6 |
| 18 | Do the same while an animation plays | write down whether the offset survives animation and where it must be applied |

## 4. Results

Not run. Fill in when it has been.

| Date | Unreal version | Who | Checks passed | Checks failed or different | Import settings changed |
|---|---|---|---|---|---|
| | | | | | |

What to change afterwards:

- Axis or scale differ from the assumption: [Export](EXPORT.md) (FBX settings), and the offset convention of `bone_translation` in [Customization Parameters](PARAMETERS.md).
- An extra root bone appears: [Export](EXPORT.md) (armature name), [Skeleton Fingerprint](SKELETON_FINGERPRINT.md) if bones differ from the profile.
- Morph targets are missing or renamed: [Export](EXPORT.md) and the `morph_target` names in the export manifest.
- Leader Pose does not carry morph targets: [Numeric Customization](CUSTOMIZATION.md) (Blender and Unreal) and [Unreal Mutable](UNREAL_MUTABLE.md).
