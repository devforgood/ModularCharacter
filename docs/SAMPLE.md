# The Sample Character

A small character that anybody can build again, from generated files to an Unreal-ready export, with one command and without an approval. It is there to show what the pipeline makes and to notice when that changes.

<p align="center">
  <img src="images/sample-character.png" alt="The sample character from the front, the side and the back: a plain figure with hair, a striped tunic, trousers and boots" width="100%">
</p>

**It is not evidence about real characters.** The figure is computed, its clothes are pieces of its own surface moved outwards, and both files share one rig. No real character has gone through without a person ([results](REAL_CHARACTER_RESULTS.md)). The FBX files of this sample have not been imported into Unreal; [the check that was](UNREAL_VERIFICATION.md) used another generated rig and real characters.

## Build it

Needs Python and Blender 4.5 LTS as in the [quick start](../README.md#quick-start), and nothing else: no model is downloaded and no asset is included.

```powershell
python tools\build_sample.py --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe" --check
```

It writes `data\output\sample\` (or `--output DIR`; a folder that is not empty and not an earlier sample is refused):

| Path | What it is |
|---|---|
| `source\mannequin.glb`, `source\outfit.glb` | The two assets, computed by `tools/sample_scene.py`: a body and hair; a tunic with a picture on it, trousers and boots |
| `pipeline.yaml` | The settings: which object is which part |
| `export\` | What comes out: an FBX file per part, `SK_Sample.fbx` with all five on one skeleton, `Sample_review.glb` to look at, the texture and `export.json` ([Export](EXPORT.md)) |
| `runs\<id>\review.html` | The page of the run, stage by stage ([Run](RUN.md#the-review-page)) |
| `sample.json` | The record described below |

The builder calls `modularcharacter run` on the two files, as you would on your own. Every stage has to pass by itself: a run that stops for a review ends the build.

CI builds it on every push and keeps the folder as the artifact `sample-character` of the run, for those who have no Blender (GitHub asks for a login and deletes it after some time).

## What is published

[`sample/sample.json`](sample/sample.json) is the record of a build: how each stage and each check ended, the skeleton profile, and for every part its file, category, counts, materials, influences and open edges. `--check` compares a new build with it, names every difference and ends with exit code `1` when there is one.

- **The same on every system** is all of that. `tests/test_blender_sample.py` requires it, on Windows and in CI on Linux.
- **The same bytes** have the two assets and the review GLB when they are built again by the same Blender on the same system. Their hashes are in `bytes`, with the system and the Blender version, and are compared only where both match.
- **Never the same** are the FBX files, which contain the time they were written, and the times in the records.

When a change to the pipeline is meant to change the sample, look at the difference and publish the new record with `--publish`, in the same commit. The picture is made by hand: `python tools\render_views.py --blender <blender> --output <dir> data\output\sample\export\Sample_review.glb`.

The generator and what it makes are under the [license](../LICENSE) of this repository.
