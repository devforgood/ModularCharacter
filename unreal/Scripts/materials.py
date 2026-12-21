"""Materials from an export's manifest, with the links FBX does not carry."""
import json

import unreal

library = unreal.MaterialEditingLibrary
# Shader inputs as export.json names them, the sampler each needs, and what it feeds.
BASE, NORMAL, PACKED = "Base Color", "Normal", ("Metallic", "Roughness")
ALPHA = "Alpha"
CLIP = 0.25  # what is more transparent than this is not drawn; higher thins out hair


def roles(manifest):
    """For each material, which exported texture plays which part. `cutout` is the base
    colour again where its alpha channel cuts out the shape, as on cards of hair."""
    found = {}
    for texture in manifest["textures"]:
        for use in texture["used_by"]:
            parts = found.setdefault(use["material"], {})
            if BASE in use["inputs"]:
                parts["base"] = texture["file"]
                if ALPHA in use["inputs"]:
                    parts["cutout"] = texture["file"]
            elif NORMAL in use["inputs"]:
                parts["normal"] = texture["file"]
            elif set(PACKED) <= set(use["inputs"]):
                parts["packed"] = texture["file"]
    return found


def import_texture(path, folder, colour, normal=False, cutout=False):
    task = unreal.AssetImportTask()
    for key, value in {"filename": str(path), "destination_path": folder, "automated": True,
                       "replace_existing": True, "save": False}.items():
        task.set_editor_property(key, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = unreal.EditorAssetLibrary.load_asset(f"{folder}/{path.stem}")
    if texture is None:
        raise RuntimeError(f"{path.name} was not imported")
    texture.set_editor_property("srgb", colour)
    # Blender and glTF have green pointing up in a normal map, Unreal down.
    texture.set_editor_property("flip_green_channel", normal)
    if cutout:  # or thin strands vanish in the smaller mips
        texture.set_editor_property("do_scale_mips_for_alpha_coverage", True)
        texture.set_editor_property("alpha_coverage_thresholds",
                                    unreal.Vector4(0.0, 0.0, 0.0, CLIP))
    texture.set_editor_property(
        "compression_settings",
        unreal.TextureCompressionSettings.TC_NORMALMAP if normal
        else unreal.TextureCompressionSettings.TC_DEFAULT if colour
        else unreal.TextureCompressionSettings.TC_MASKS)
    return texture


def build(name, parts, export, folder):
    """One material, two-sided: cloth is a single sheet, seen from both sides. Opaque,
    or masked where the base colour has a shape cut out."""
    material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
        name, folder, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("two_sided", True)
    material.set_editor_property("used_with_skeletal_mesh", True)
    cutout = "cutout" in parts
    if cutout:
        material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
        material.set_editor_property("opacity_mask_clip_value", CLIP)
    types = unreal.MaterialSamplerType
    outputs = {
        "base": (True, types.SAMPLERTYPE_COLOR,
                 (("RGB", unreal.MaterialProperty.MP_BASE_COLOR),
                  *([("A", unreal.MaterialProperty.MP_OPACITY_MASK)] if cutout else []))),
        "normal": (False, types.SAMPLERTYPE_NORMAL,
                   (("RGB", unreal.MaterialProperty.MP_NORMAL),)),
        "packed": (False, types.SAMPLERTYPE_MASKS,
                   (("R", unreal.MaterialProperty.MP_AMBIENT_OCCLUSION),
                    ("G", unreal.MaterialProperty.MP_ROUGHNESS),
                    ("B", unreal.MaterialProperty.MP_METALLIC)))}
    for row, (part, file) in enumerate(sorted(
            (part, file) for part, file in parts.items() if part in outputs)):
        colour, sampler, links = outputs[part]
        node = library.create_material_expression(
            material, unreal.MaterialExpressionTextureSampleParameter2D, -500, 300 * row)
        node.set_editor_property("parameter_name", part.capitalize())
        node.set_editor_property("texture", import_texture(
            export / file, folder, colour, normal=part == "normal",
            cutout=cutout and part == "base"))
        node.set_editor_property("sampler_type", sampler)
        for output, target in links:
            library.connect_material_property(node, output, target)
    library.recompile_material(material)
    return material


def apply(mesh, export, folder, unreal_name):
    """Give a mesh materials built from export.json; return how many slots got one."""
    manifest = json.loads((export / "export.json").read_text(encoding="utf-8"))
    made = {unreal_name(name): build(f"M_{unreal_name(name)}", parts, export, folder)
            for name, parts in roles(manifest).items() if "base" in parts}
    slots, count = [], 0
    for old in mesh.get_editor_property("materials"):  # copies: set back as a whole
        slot = unreal.SkeletalMaterial()
        name = old.get_editor_property("material_slot_name")
        slot.set_editor_property("material_slot_name", name)
        slot.set_editor_property("material_interface", made.get(
            str(name), old.get_editor_property("material_interface")))
        count += str(name) in made
        slots.append(slot)
    mesh.set_editor_property("materials", slots)
    return count
