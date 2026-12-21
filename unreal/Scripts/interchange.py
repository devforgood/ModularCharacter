"""FBX import shared by the scripts here."""
import unreal


def import_fbx(path, folder, skeleton=None, high_precision=False):
    """Import with Interchange's default pipeline; return every asset in the folder."""
    pipeline = unreal.new_object(unreal.InterchangeGenericAssetsPipeline)
    if high_precision:
        pipeline.get_editor_property("mesh_pipeline").set_editor_property(
            "use_high_precision_skin_weights", True)
    if skeleton:
        shared = pipeline.get_editor_property("common_skeletal_meshes_and_animations_properties")
        shared.set_editor_property("skeleton", skeleton)
    parameters = unreal.ImportAssetParameters()
    parameters.set_editor_property("is_automated", True)
    parameters.set_editor_property("replace_existing", True)
    parameters.set_editor_property(
        "override_pipelines", [unreal.SoftObjectPath(pipeline.get_path_name())])
    source = unreal.InterchangeManager.create_source_data(str(path))
    manager = unreal.InterchangeManager.get_interchange_manager_scripted()
    if not manager.import_asset(folder, source, parameters):
        raise RuntimeError(f"Interchange refused {path.name}")
    return [unreal.EditorAssetLibrary.load_asset(name) for name in unreal.EditorAssetLibrary.list_assets(folder, recursive=True)]


def skeletal_meshes(found):
    return [asset for asset in found if isinstance(asset, unreal.SkeletalMesh)]


def import_animation(path, folder, skeleton):
    """Import the one animation of an FBX file for a skeleton that exists."""
    pipeline = unreal.new_object(unreal.InterchangeGenericAssetsPipeline)
    shared = pipeline.get_editor_property("common_skeletal_meshes_and_animations_properties")
    shared.set_editor_property("skeleton", skeleton)
    shared.set_editor_property("import_only_animations", True)
    parameters = unreal.ImportAssetParameters()
    parameters.set_editor_property("is_automated", True)
    parameters.set_editor_property("replace_existing", True)
    parameters.set_editor_property(
        "override_pipelines", [unreal.SoftObjectPath(pipeline.get_path_name())])
    source = unreal.InterchangeManager.create_source_data(str(path))
    manager = unreal.InterchangeManager.get_interchange_manager_scripted()
    if not manager.import_asset(folder, source, parameters):
        raise RuntimeError(f"Interchange refused {path.name}")
    animation, = [asset for asset in map(
        unreal.EditorAssetLibrary.load_asset,
        unreal.EditorAssetLibrary.list_assets(folder, recursive=True))
        if isinstance(asset, unreal.AnimSequence)]
    return animation
