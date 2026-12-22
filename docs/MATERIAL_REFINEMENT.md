# Material Refinement (Phase 1)

Phase 1 provides local Blender material inventory and non-destructive, profile-driven PBR refinement. It starts with the `worn_leather` profile.

## Commands

```powershell
python -m modularcharacter material inspect "D:\Assets\character.fbx" --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
python -m modularcharacter material refine "D:\Assets\character.fbx" --mode parameters --profile worn_leather --blender "C:\Program Files\Blender Foundation\Blender 4.5\blender.exe"
```

Set `BLENDER_BIN` instead of passing `--blender` when preferred. Results are written below `data/output/materials/<asset-id>/materials/`. `inspect` writes `inventory.json`; `refine` writes a derived `refined.blend`, `refined.json`, and `material-manifest.json`. The source hash is checked before and after the operation.

By default, refinement changes only the first confidently name-classified material matching the selected profile. `--all-materials` applies that same profile to every matching material; it does not guess profiles for other material types. A material needs a Principled BSDF node. Materials with unknown names or unsupported shader graphs are not modified.

The profile currently adjusts Principled BSDF Roughness, Metallic, and IOR sockets. Existing textures and node connections remain in the copied material. This is a starting-point art-direction profile, not an automatic physical-material reconstruction.

## Scope and limitations

- `--mode parameters` is implemented. `--mode full` intentionally fails with an explicit message until Phase 2 adds the local ComfyUI adapter.
- Classification currently uses material names as a conservative fallback. Material slot and polygon assignments are inventoried, but semantic classification from mesh appearance is not implemented.
- No AI segmentation, UV masks, texture inpainting, baking, or Unreal Engine 5.9 import verification is included in Phase 1.
- The source asset is never saved by the Blender script. The derived `.blend` is the editable refinement result.
- Blender 4.5 LTS is the supported runtime, consistent with the rest of the repository.
