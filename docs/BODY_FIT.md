# Body Fit

Issue: [#38](https://github.com/devforgood/ModularCharacter/issues/38). The method is in
[Body Reconstruction](BODY_RECONSTRUCTION.md#phase-4g--displacements-from-landmarks), the rules it
follows in the [fitting contract](BODY_TEMPLATE_FITTING_CONTRACT.md).

`body-fit` moves the incomplete regions of a body mesh towards a template, by landmarks a person
placed on the mesh. It writes a copy. **It adds no surface**: what is missing stays missing. The
result is a candidate that nothing here approves.

```powershell
python -m modularcharacter body-fit body.obj `
  --request fit-request.json --template template-profile.json `
  --assessment body-reconstruction-report.json --output-root data/output/body-fit
```

| Input | What it is |
|---|---|
| `body.obj` | OBJ, FBX, GLB or `.blend` with exactly one mesh, without shape keys |
| `--template` | A [template profile](../schemas/body-template-profile.schema.json), such as [`body-template`](BODY_TEMPLATE.md) writes: landmarks with positions, and the regions they belong to. Positions times `unit_scale` are in Blender units |
| `--assessment` | The [assessment report](../schemas/body-reconstruction-report.schema.json) of this very mesh file against this template; the hashes are compared |
| `--request` | The [request](../schemas/body-fit-request.schema.json), written by a person; `body-template` writes a draft |

```json
{
  "schema_version": "1.0",
  "landmarks": {
    "shoulder_l": {"vertex_index": 1042, "confidence": 0.9},
    "elbow_l": {"vertex_index": 2210, "confidence": 0.8}
  },
  "region_adjacency": [["torso", "arm_l"]],
  "protected_vertex_indices": [],
  "limits": {
    "falloff_radius": 0.25,
    "max_displacement": 0.05,
    "max_residual_spread": 0.02,
    "max_rms_error": 0.02
  }
}
```

The numbers only show the form; no limit is calibrated.

- **Landmarks** are named as in the template. `vertex_index` is the index Blender shows for the
  file as it imports it. Each region to be fitted needs three; so do the `complete` regions together,
  not in one line, because they decide how mesh and template are laid over each other.
- **Limits** are in world units. A region that is further off than `max_displacement`, or whose
  landmarks disagree by more than `max_residual_spread`, stays in place and goes to review. So does
  everything when the complete regions are more than `max_rms_error` off.
  `max_edge_displacement_delta` is optional: the most by which the two ends of an edge may move
  differently.
- **Protected vertices** do not move, and no influence passes through them.
- Vertices that lie in one place, as a format splits them at a seam, move as one.

## Result

In `<output-root>/<asset_id>/body-fit/`, where `asset_id` is the assessment's:

| File | What it is |
|---|---|
| `body-fit-report.json` | The [report](../schemas/body-fit-report.schema.json): per region the displacement, the distance of its landmarks before and after, and the area; the geometry checks; every input's hash |
| `candidate.obj` | The moved copy, in world space, same vertices and faces. Only when something moved and no check failed |
| `review.blend` | Source (hidden) and candidate with their materials, to compare by eye |
| `topology.json` | Edges and faces of the mesh; its hash is the topology hash |
| `logs/fit.log` | What Blender printed |

| `status` | Meaning | Exit code |
|---|---|---|
| `candidate` | Moved, no check objects. Still to be judged by a person | 0 |
| `no_change` | No region asked for fitting | 0 |
| `needs_review` | `review_reasons` says why. Vertices further than `falloff_radius` from every landmark are held and count here | 1 |
| `failed` | A check failed (inverted or degenerate face, new self-intersection, lost attribute); no candidate is left | 1 |

Inputs that cannot be used end with exit code 2, before Blender starts and without a report.

## Not done

- It was tried on generated meshes only, on no real character.
- One displacement for a region: an arm at another angle or of another length is not fitted.
- Between landmarks the displacement is a little short ([method](BODY_RECONSTRUCTION.md#phase-4g--displacements-from-landmarks)).
- Nothing finds landmarks or regions on the character. Those of the template come from [`body-template`](BODY_TEMPLATE.md).
- A landmark shared by two regions counts in both, also when only one of them is off ([why to leave it out](BODY_TEMPLATE.md#regions-and-landmarks)).
- The candidate cannot go to `run --body-reconstruction` by itself. That needs a schema 1.1 report with a
  `candidate_assessment` of every region, whose areas somebody has to measure on the candidate.
