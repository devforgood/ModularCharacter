"""Give the meshes of an export, already imported, materials made from its manifest.

In the Unreal editor's Cmd console, with the content folder the FBX files went to:

    py "<repository>/unreal/Scripts/connect_materials.py" "<export dir>" /Game/Characters/Girl

Textures and materials (M_<material>) go to <folder>/Materials; run again, they are made
over. Meshes are found by the names of the export. Their materials are replaced and every
touched asset is saved. What the manifest cannot say exactly is printed, to be made by hand.
"""
import json
import sys
from pathlib import Path

import unreal

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[2] / "src")]
import materials  # noqa: E402


def connect(export, folder):
    manifest = json.loads((export / "export.json").read_text(encoding="utf-8"))
    names = {Path(manifest["combined"]["file"]).stem,
             *(part["mesh_name"] for part in manifest["parts"])}
    meshes = [asset for asset in (
        unreal.EditorAssetLibrary.load_asset(path)
        for path in unreal.EditorAssetLibrary.list_assets(folder)
        if path.rpartition(".")[2] in names) if isinstance(asset, unreal.SkeletalMesh)]
    if not meshes:
        raise RuntimeError(f"No skeletal mesh of {export} is in {folder}: import the FBX files "
                           f"first ({', '.join(sorted(names))}).")
    made, by_hand = materials.make(
        export, f"{folder}/Materials", set().union(*map(materials.slot_names, meshes)))
    for mesh in meshes:
        count = materials.assign(mesh, made)
        unreal.log(f"{mesh.get_name()}: {count} of {len(materials.slot_names(mesh))} slots")
        unreal.EditorAssetLibrary.save_loaded_asset(mesh, only_if_is_dirty=False)
    unreal.EditorAssetLibrary.save_directory(f"{folder}/Materials", only_if_is_dirty=False)
    for name, left in sorted(by_hand.items()):
        for line in left:
            unreal.log_warning(f"By hand: {name}: {line}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    connect(Path(sys.argv[1]).resolve(), sys.argv[2].rstrip("/"))
