# Known Issues

Defects, inconsistencies, and open decisions. Numbers are stable identifiers; gaps indicate resolved items.

## Inspector limitations

### KI-4 — Some source metadata is not recoverable from Blender inspection alone
- The original source file's axis convention/unit is not recorded. Blender importers normalize into Blender's frame; format-specific parsing is needed to recover source conventions.
- Bounds are reported only for mesh objects.
- Actions are listed by name/frame range; animated bones/properties are not identified.
- Only image textures wired into material node trees are discovered.

### KI-14 — Automated tests use generated assets only
The tests use generated geometry and small generated rigs. Eight third-party characters were run by hand once ([Results on Real Characters](REAL_CHARACTER_RESULTS.md), KI-23); they cannot be redistributed, so nothing in the repository or in CI repeats those runs. All eight are humanoids on one family of rig at armature scale 0.01, without shape keys. Deep custom hierarchies, several UV sets, non-uniform scale, other rig families and non-humanoids are untried.

## Testing and CI gaps

### KI-7 — Only Blender 4.5.18 LTS and 5.3.0 are tested
CI runs 4.5.18. The full suite also passed on 5.3.0 on Windows by hand (2026-12-21) after two test-side fixes: Blender 5 creates shape keys at value 1, which the fixture builder assumed to be 0, and a measurement told -0.0 from 0.0. Nothing in the pipeline had to change. Other releases are untested, and CI has no version matrix.

## Schema/design status

### KI-9 — Part taxonomy inconsistency (resolved by design)
Canonical top-level categories are `head`, `hair`, `body`, `clothing`, `accessory`, and `unknown`. Labels such as face, armor, footwear, and gloves belong in `subcategory`. Existing records using the former flat enum may need migration.

### KI-10 — Part metadata contract expanded; runtime population pending
The part schema defines source hash, geometry bounds/topology, transforms, coordinate system/unit scale, UV/material/texture refs, rig profile/fingerprints, compatibility, and export status. Baseline extraction populates geometry, transform, attributes, rig status and weight coverage. It fills `rig.skeleton_profile_id` and both fingerprints for skinned parts, copies the pose profile ID, status and label of its asset (KI-18), and writes `compatibility.class: unknown` because compatibility is relative to a target skeleton and is decided in the assembly plan (KI-16).

### KI-11 — Data directories are created on demand
`config/` holds the example configuration. `data/output/` is created by the first pipeline run; `models/` does not exist until a model is adopted. Local assets and weights stay ignored by git. `.gitignore` also ignores image files everywhere, so documentation images will need an exception.

### KI-12 — No LICENSE file
The public repository has no selected license. Decide before accepting external contributions or redistributing fixtures.

## Skeleton and assembly implementation gaps

### KI-16 — The compatibility gate accepts nothing by default; assembly does no fitting
The gate ([Compatibility Gate](COMPATIBILITY.md)) writes assembly plans and the assembler ([Assembly](ASSEMBLY.md)) builds them.
- The assembler places parts where they were authored and does not fit a part to another body. [Validation](VALIDATION.md) reports parts that cut into each other, open edges and bones that tear a mesh, with uncalibrated limits; it does not repair anything, pose more than one bone at a time, or test the file in Unreal.
- Materials with the same name from different assets are kept separately, not merged.
- The default policy accepts only parts of assets whose pose profile passed, which today means fully rigged humanoids already in A-pose (KI-18). `--allow-unknown-pose` is an experimental override for development; its plans are marked and are not production results.
- Unrigged and rigidly attached parts are always rejected; anchors for them are not defined.
- The gate trusts part records; only the assembler re-opens part files and fingerprints their armatures.
- Missing or duplicate categories are not checked.
- Cross-skeleton retargeting is not available; `compatible` and `convertible` are never produced.

### KI-17 — Canonical skeleton conversion is not implemented
The hybrid policy preserves source rigs by default. Canonical conversion still needs explicit mapping, rest-transform conversion, weight transfer, unmapped-bone policy, and representative-pose deformation validation.

### KI-18 — Pose normalization covers rigged humanoids from T-pose to A-pose only
[Pose classification](POSE_CLASSIFICATION.md) labels the rest pose of a fully rigged humanoid; [pose conversion](POSE_CONVERSION.md) turns one in T-pose, or between T-pose and A-pose, into A-pose in a derived copy.
- Bent elbows, raised arms and arms along the body are recognized and left as they are. Unrigged and partly rigged assets are not classified; a character with one unskinned accessory is `partial` and needs review. No mesh deformation without a rig, auto-rig, weight generation or review UI exists.
- A converted asset needs review by default (`pose.accept_converted`). The conversion checks attributes and edge stretch, not self-intersection or deformation, and bakes whatever the rig's weights do at the shoulder.
- A converted skeleton does not get the same bind-pose fingerprint as the same rig authored in A-pose, so converted parts do not assemble with natively A-pose parts.
- Conversion drops animation, keeps custom normals as stored, and only turns the upper arms.
- The angle thresholds, the confidence rule and the edge-stretch limit are uncalibrated defaults.
- Cloth that has arm weights is dragged along when the arms turn. The distortion check catches it, and `pose.repair_stray_weights` (off by default) takes weight off parts far from the limb ([Pose Conversion](POSE_CONVERSION.md#stray-limb-weights)). Its distances are set on five rigs, it runs only when a converted copy is made, and weight near the limb is not judged.
- `pose.cape_bones` (off by default) was tried on one cape. `pose.skirt_bones` on one skirt and one coat open in front. They handle one sheet behind the character and one ring around both legs, not sleeves, coats closed by a belt over the opening or two capes. They cut the mesh where the cloth is fused to something else, and the parts no longer match the source's skeleton. In Unreal the bones swing with a generated physics asset ([Cape physics](UNREAL_VERIFICATION.md#cape-physics)), tried with a scripted motion and with walking, running and crouching clips, not in a game. The cut leaves open what was never modelled, such as the top of a trouser leg under the skirt.
- On a rig with weapon sockets and simulated cloth bones (Nova, 247 bones) the classifier took those for arms. The result was `other` and not convertible, so nothing was done with it, but the landmarks are wrong.
- A passed profile says the skeleton rests in A-pose. It does not check the mesh against the skeleton.
- The classifier assumes an upright, symmetric humanoid centred on X = 0 and facing −Y; anything else is `unknown`.

### KI-19 — Baseline extraction only separates what the asset already separates
- A single-material mesh containing several things (a body with painted-on clothes, a head joined to a torso) stays one part. `segment` can smooth face labels given for such a mesh but does not cut it (KI-25).
- GLB part and assembly files are written with every bone influence. Until this was fixed the exporter's default kept only the four strongest weights per vertex, silently changing the skinning of any vertex with more. FBX and `.blend` output never had the limit. A consumer that supports only four influences will reduce them itself.
- Boundary edges opened by a material split are counted (`geometry.cut_boundary_edge_count`) but not closed.
- A material split drops loose vertices and edges, and does not verify that custom normals match the source. Shape-key shapes are compared in tests on a generated asset only; the pipeline itself records key names and does not measure shapes.
- Every extraction compares the polygon count with the source and reads each part file again to compare its triangles and its open and non-manifold edges. Positions, weights, UVs and normals of part files are compared in the test suite, not in the pipeline.
- Categories come only from user-written name rules; unmatched parts are `unknown` and flagged for review.
- FBX part files refer to the source's texture files by path; the files are not copied into the job workspace. `.blend` and GLB parts carry their textures.
- `rig.weight_status: valid` means every vertex has a non-zero weight on a bone of its armature. It does not mean the weights are normalized or deform well.

### KI-20 — Skeleton fingerprints are only proven on a generated rig
Fingerprint algorithm v1 ([Skeleton Fingerprint](SKELETON_FINGERPRINT.md)) is tested on a two-bone rig whose bones point straight up.
- Importers choose bone orientation, so the same real rig exported to FBX and to glTF may get different bind-pose fingerprints. Unverified.
- FBX has no deform flag; Blender imports every FBX bone as a deform bone, so helper and control bones count as part of an FBX skeleton.
- Values within 0.0001 of each other can still land on different sides of a rounding boundary and produce different fingerprints. This broke assembly of the first real character: its part file came back with 4 of 780 quantized values changed. Files the pipeline wrote are now compared with the target [within a tolerance](SKELETON_FINGERPRINT.md#re-verifying-a-skeleton-read-back-from-a-file). The compatibility gate still compares fingerprints exactly, so the same rig stored in two source files may be rejected as a different skeleton. Unverified; whether the gate should use the same tolerance is undecided.
- Rotation is hashed at an absolute quantum of 0.0001, so its precision depends on the scale the rig is stored at. An armature scaled 0.01 (centimetre FBX) keeps about two significant digits of bone orientation.
- A fingerprint is only comparable with another computed from identically rounded input. The inspector rounds matrices to six decimals first; the assembler once skipped that step and rejected a T-pose rig against its own profile because one value sat on a rounding boundary. Both now read bones through one function (`adapters/blender/scene.py`).
- Bone orientation is part of the bind pose. Two skeletons whose joints coincide but whose bones are rolled differently get different fingerprints; this is what separates a converted T-pose rig from the same rig authored in A-pose (KI-18). Whether assembly should compare joint positions only is undecided.
- The bind pose is measured in world space, so an off-origin character differs from the same character at the origin until pivots are normalized (Stage 6, not implemented).

### KI-21 — Unreal import works; names, weight precision and influence count change
Checked in Unreal Engine 5.9.0 with `tools/verify_unreal.py` on the generated sample and four real characters ([results](UNREAL_VERIFICATION.md#results)). Size, axes, skeleton, shared Skeleton, triangles, morph targets and material slots arrive as exported. What Unreal changes on import:
- **Names.** `mixamorig:Head` becomes `Head`, `Material.001` becomes `Material_001`. The export manifest, including the bones of customization parameters, still has Blender's names. `unreal_name` in `core/export/naming.py` gives the Unreal one; nothing warns when two names become the same.
- **Weight precision.** The default is 8 bits. A character with clean weights moved by up to 0.064 cm when a bone turned 30 degrees, one with weights that do not add up to 1 and many tiny ones by up to 0.52 cm. With "Use High Precision Skin Weights" both are exact to 0.002 cm.
- **Influences.** Vertices keep 8 bones at most by default. The generated sample has 19 on every body vertex and deforms wrongly; no real character tried has more than 5.

Not checked: how the characters look (materials, textures, normals), animation playback, packaged builds, and Unreal's older FBX importer. The check needs an engine, so CI does not run it.

### KI-22 — Bone-driven parameters are not applied by any runtime code
`parameters --bone-parameters` writes bone translations for shoulder and hip width and measures them in Blender ([Customization Parameters](PARAMETERS.md#bone-driven-body-parameters-experimental)). The amounts are uncalibrated and the look is unjudged. Applied to a posed mesh in Unreal 5.9 as written, with Y flipped and metres turned into centimetres, they move the generated sample exactly as in Blender ([results](UNREAL_VERIFICATION.md#results)); applying them on top of an animation is untried.

### KI-23 — Real characters run, none approved; limits are uncalibrated (issue #8)
Eight real rigged characters were run through every command ([Results on Real Characters](REAL_CHARACTER_RESULTS.md)). The result is a partial pass: the commands work on them, one character's pose conversion passes its checks (and the default gate, with `pose.accept_converted` on), and every one ends `needs_review` in validation. None is an approved automatic assembly. Decisions (issue #6):
- **The limits were replaced after calibration** ([Results on Real Characters](REAL_CHARACTER_RESULTS.md#calibration-of-the-deformation-limits)): change of length against the skeleton's height and distance from the joint decide, not the worst factor. Samples A to H have not been run with the new rule. `customization.preview_max_edge_stretch` and `bone_parameters.max_edge_stretch` (2.0) are still factors and uncalibrated.
- **Until then the worst edge decided.** Conversion and validation now also record how many edges are over the limit, percentiles, where they are, which bones they belong to, and the change in surface area and volume. These are for review.
- **Open boundary edges always need review.** Validation now says whether they were in the source mesh, opened by a material split, or appeared after extraction. In the samples all were in the source mesh.
- **A single-mesh character becomes one part.** Splitting it needs segmentation (Phase 3, not implemented); nothing here verified it.
- A rest pose between T-pose and A-pose is classified `other` and is now converted. Samples C and H, which were refused for it, have not been run again.
- FBX files older than 7.1, and ASCII FBX files, are read with Blender's newer FBX importer (Blender 4.5 and later), because the standard one refuses them. The two importers agreed on the four files both can read, to within 0.000001 in bone position. That is the only evidence that results from the two are comparable, and such a difference can still change a fingerprint (KI-24). With an older Blender these files fail with the reason.
- One part of one character came back from GLB with more open and non-manifold edges than it had when extracted (6 to 10 open, 0 to 2 non-manifold). Fixed: the mesh has faces lying on part of another face, such as a triangle on three corners of a quad; as triangles they are the same triangle twice, and Blender's glTF importer removes one. The GLB file itself holds all of them. Part and assembly files are now `.blend` by default, which stores meshes as they are, and every part file is read again when it is extracted ([Extraction](EXTRACTION.md#part-file-format)). With the new default all eight samples keep their triangles, edges, positions, weights and joints through extraction, assembly and FBX export.
- The review GLB that `export` writes still holds every triangle, but a program that removes repeated triangles when reading it, as Blender does, will show such a mesh without them. The FBX files are not affected.
- Three more characters (125,336 vertices each) were refused by `export` because their open-edge count changed by 4 to 33 in the FBX. Fixed: the mesh was the same vertex by vertex, moved by at most 0.0000003; welding snaps to a grid, and on a mesh with thousands of vertices about one weld tolerance apart that rounding changes which ones meet. Export now accepts a mesh whose vertices and triangles match by index and uses the counts only otherwise.
- Extraction, assembly and export each read their files again and compare triangle counts and open and non-manifold edges. Vertex positions, weights, UVs and normals are compared across stages in tests only (`tests/test_blender_mesh_preservation.py`), not in a run.
- Conversion and validation write a coloured review file when a limit is exceeded ([Validation](VALIDATION.md#pose-deformation)). Nobody has yet gone through the samples with them to say which exceedances are damage; that is issue #8.

### KI-25 — Segmentation of a single mesh: models only outline what they are pointed at, nothing is calibrated (issue #13)
Phases 1 to 4 are implemented ([Segmentation](SEGMENTATION.md), in Korean): `modularcharacter segment` analyses a mesh, smooths `body` / `clothing` / `accessory` face labels and measures the boundary before and after. The labels come from a file, from vertex groups, or from mask pictures over renders of the asset from 4, 8 or 10 directions, which are mapped back to faces and fused. The masks are files someone drew or the output of a SAM 2 installed locally.
- SAM 2 does not know what clothing is. It outlines what a prompt points at, and the prompt (points and boxes per view, a few labelled seed faces, or words per label) carries the label and has to come from a person.
- With `--sam2-text` a local Grounding DINO turns words into boxes for SAM 2. It finds only parts that have a name. On one real character (words armor, boots, gloves, belt, pants, face, hair; 8 views) 46 of 54 boxes were used: gloves, boots, belt and hair were outlined in nearly every view, `armor` matched the whole figure in every view and was dropped, one `pants` box painted bare thighs as clothing, a hand was detected as a face and the belt as gloves in side views. 23 % of the area got a label, the run needs review with confidence 0. That was judged by eye; there are no true labels to measure against, and on the generated mesh the detector does not work at all (clothing IoU 0.62). A mask drawn in a wrong box counts like any other; only disagreement between views and review catch it. The detection threshold (0.35) and the rules that drop boxes are uncalibrated. Words, seed faces and point prompts can be given together; adding seven hand-placed prompts on two views to that run outlined the chest armour, the cape and bare skin there and raised the labelled area from 23 % to 27 %, still far from a result that passes without review.
- SAM 2 is optional and lives in its own Python environment; the checkpoint's hash is recorded, not compared with a known value. Its masks were measured on a generated mesh painted in two flat colours only (SAM 2.1 small: every label IoU 1.0 from seed faces, 18 s on a GTX 1050 Ti, 43 s on CPU; tiny: clothing 0.986 and half of a thin strap lost). On one real character, prompts placed by hand on the front view outlined the chest armour and belt, part of the boots, and failed on both gloves (scores 0.28 and 0.22); that was judged by eye, not measured. CI has no model: its tests replace the model process with a stand-in.
- `--shell-evidence` (off by default) gives faces no view decided the label of their shell, a piece of surface that shares no edge with the rest, when at least 30 % of the shell is seen, 80 % of what is seen has a label and 95 % of that is one label. It is an inference from structure, reported apart, and its three numbers are uncalibrated; whether such labels may count toward approval is undecided. On one real character (63 shells) 17 shells qualified and 3.4 % of the area was labelled this way; the verdict did not change.
- `--list-shells` writes a picture of every shell and a file to fill in, and `--shell-labels` turns a label per shell into face labels. On the one real character this is the only route that labels everything: 63 shells, all of them one thing by the look of their pictures, 15.9 % body and 84.1 % clothing, separable without a cut, sent to review only for the source's non-manifold edges. Those labels were set by eye by whoever wrote this, not confirmed by the asset's author. Measured against them, masks from Grounding DINO and SAM 2 are right on 98 % of the area they label but label 23 to 31 % of it, and refinement, filling the rest from neighbours, ends 11 to 30 % wrong (clothing IoU 0.54 to 0.78; the issue asks for 0.90). A shell that holds two things cannot be labelled this way.
- `--shell-vote` is for a mesh of which a person says that every shell is one thing: each shell takes the label most of its masked area has (at least 5 % of it labelled, 80 % of that alike) or is left unknown as a whole. With the same words and points it decided 35 of the 63 shells, none against the reference: 57 % of the area labelled and none of it wrong, where filling in from neighbours labelled 91 % with 11 % wrong. The other 28 shells are left for a person, in a shell label file to complete. The tool cannot tell when the assumption is false and masks cover only one of the two things in a shell; the two numbers are uncalibrated, and the reference was itself made shell by shell.
- Many faces are never seen. On one real character (14,566 faces) 62 % of the faces show in at least 4 pixels with 8 views at 768 pixels, 79 % with 10 views at 2048, and 18 % show in no pixel at all. Unseen faces take their neighbours' label and that much inference sends the result to review.
- The masks used in CI tests are painted from the known labels of a generated mesh. No real character has been segmented from masks on all views.
- `--separate` writes one `.blend` part per label with a part record (part schema 1.3). With `--job-workspace` the parts carry the job's pose profile and `plan` reads them from the workspace's `segmentation` folder; the gate keeps every requirement and adds `segmentation_needs_review`. That path was run to the end on a generated six-face box only. There is no recorded way for a person to approve a segmentation that was sent to review, and a real character with non-manifold edges is always sent there.
- Every part is read again and compared with the mesh it was cut from: names, transform, bones, positions, weights, shape keys, face corner order, UVs, custom normals, colour attributes and materials; any failure deletes all part files of the run. Custom attributes other than colours and edge data are not compared. Only `.blend` parts are written. Edges the separation opens are left open and the body under clothing stays; penetration between the two is not measured. On one real character with stand-in labels the parts passed every check (11,622 and 3,128 faces, 226 edges opened on each); nobody has looked at them.
- `--boundary-refine cut` splits the faces along a boundary in a copy of the asset and checks positions, weights, shape keys, UVs, custom normals and materials of the saved copy against the source, deleting the copy when a check fails. It does not check colour attributes or other custom attributes, does not measure the shape of the faces it makes, and moves a boundary by at most one edge length. A mesh with shape keys is cut only with `--cut-shape-keys`. On one real character the cut passed its checks with stand-in labels; nobody has looked at the result.
- Editing a mesh in Blender drops its custom normals; the cut writes them back from the source. Before that was added the check caught 623 face corners turned by up to 68 degrees.
- The confidence score is the product of up to nine factors (unknown area, area filled in without evidence, area the refinement changed, boundary irregularity, non-manifold edges, agreement and coverage of views, probability margin, attribute checks); below `--confidence-threshold` (0.90) a result needs review, and the score never clears another review reason. How well it tracks whether a segmentation is right has not been measured. It, the review limits and every refinement and fusion parameter were set on one generated mesh and are uncalibrated.
- Measured on that generated mesh only: irregularity down 63 to 67 %, clothing IoU 0.89 to 0.98. One real character was run to see that it runs (14,566 faces, 3.5 s) with bone groups standing in for labels, which says nothing about quality.
- A protrusion one quad wide and up to three long is taken for a tooth and removed.

### KI-24 — The compatibility gate rejects the same rig saved through GLB (issue #7)
The gate requires equal fingerprints. One real rig saved again as GLB came back with bone positions up to 0.000007 away, which changed 2 of 780 quantized values and got it rejected as `bind_pose_mismatch`; two different characters on the same bone names differ by 0.07 or more ([Results on Real Characters](REAL_CHARACTER_RESULTS.md#skeleton-identity)). Saved again as FBX, the same rig was accepted. Decision (issue #6): the exact policy stays for now. A fingerprint v2 is to be considered separately, with coordinates and scale normalized so that a rig is recognized across files and armature scales, and with rotation not hashed at an absolute quantum (KI-20).
