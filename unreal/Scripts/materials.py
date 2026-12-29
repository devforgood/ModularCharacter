"""Materials from an export's manifest, with the links FBX does not carry."""
import json

import unreal

from modularcharacter.core.export.naming import unreal_name
from modularcharacter.core.export.unreal_materials import material_plans

library = unreal.MaterialEditingLibrary
assets = unreal.EditorAssetLibrary
properties = unreal.MaterialProperty
CLIP = 0.25  # what is more transparent than this is not drawn; higher thins out hair
TARGETS = {"Base Color": properties.MP_BASE_COLOR, "Normal": properties.MP_NORMAL,
           "Metallic": properties.MP_METALLIC, "Roughness": properties.MP_ROUGHNESS,
           "Specular IOR Level": properties.MP_SPECULAR, "Alpha": properties.MP_OPACITY_MASK}
LUMINANCE = (0.2126, 0.7152, 0.0722)  # how Blender makes one number of a colour


def import_texture(path, folder, kind, cutout=False):
    """An exported texture, read as `colour`, `normal` or `data`."""
    task = unreal.AssetImportTask()
    for key, value in {"filename": str(path), "destination_path": folder, "automated": True,
                       "replace_existing": True, "save": False}.items():
        task.set_editor_property(key, value)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    texture = assets.load_asset(f"{folder}/{path.stem}")
    if texture is None:
        raise RuntimeError(f"{path.name} was not imported")
    compression = unreal.TextureCompressionSettings
    texture.set_editor_property("srgb", kind == "colour")
    # Blender and glTF have green pointing up in a normal map, Unreal down.
    texture.set_editor_property("flip_green_channel", kind == "normal")
    texture.set_editor_property("virtual_texture_streaming", False)  # or its sampler is another
    if cutout:  # or thin strands vanish in the smaller mips
        texture.set_editor_property("do_scale_mips_for_alpha_coverage", True)
        texture.set_editor_property("alpha_coverage_thresholds",
                                    unreal.Vector4(0.0, 0.0, 0.0, CLIP))
    texture.set_editor_property("compression_settings", {
        "normal": compression.TC_NORMALMAP, "colour": compression.TC_DEFAULT,
        "data": compression.TC_MASKS}[kind])
    return texture


class Graph:
    """The nodes of one material."""

    def __init__(self, material, plan, textures):
        self.material, self.plan, self.textures = material, plan, textures
        self.samples, self.count = {}, 0

    def node(self, kind, **values):
        self.count += 1
        node = library.create_material_expression(
            self.material, kind, -250 * (1 + self.count % 4), 130 * self.count)
        for key, value in values.items():
            node.set_editor_property(key, value)
        return node

    def link(self, source, output, target, slot):
        if not library.connect_material_expressions(source, output, target, slot):
            raise RuntimeError(f"{self.material.get_name()}: {output or 'the output'} of "
                               f"{source.get_name()} does not go into {slot or 'the input'}")

    def sample(self, file):
        if file not in self.samples:
            types = unreal.MaterialSamplerType
            texture = self.textures[file]
            self.samples[file] = self.node(
                unreal.MaterialExpressionTextureSampleParameter2D,
                parameter_name=texture.get_name(), texture=texture,
                sampler_type={"colour": types.SAMPLERTYPE_COLOR,
                              "normal": types.SAMPLERTYPE_NORMAL,
                              "data": types.SAMPLERTYPE_MASKS}[self.plan["files"][file]])
        return self.samples[file]

    def source(self, key, entry):
        """(node, output) that gives what the manifest says of an input."""
        vector = key in ("Base Color", "Emission Color", "Normal")
        if "value" in entry:
            if vector:
                return self.node(unreal.MaterialExpressionConstant3Vector, constant=(
                    unreal.LinearColor(*entry["value"][:3], 1.0))), ""
            return self.node(unreal.MaterialExpressionConstant, r=entry["value"]), ""
        node = self.sample(entry["file"])
        output = entry["channel"].upper()
        if output == "RGB" and not vector:
            dot = self.node(unreal.MaterialExpressionDotProduct)
            self.link(node, "RGB", dot, "A")
            self.link(self.node(unreal.MaterialExpressionConstant3Vector, constant=(
                unreal.LinearColor(*LUMINANCE, 1.0))), "", dot, "B")
            node, output = dot, ""
        if entry.get("strength", 1) != 1:  # from the surface's own normal, as Blender does
            mixed = self.node(unreal.MaterialExpressionLinearInterpolate,
                              const_alpha=entry["strength"])
            self.link(self.node(unreal.MaterialExpressionConstant3Vector, constant=(
                unreal.LinearColor(0, 0, 1, 1))), "", mixed, "A")
            self.link(node, output, mixed, "B")
            node, output = mixed, ""
        if entry["inverted"]:
            turned = self.node(unreal.MaterialExpressionOneMinus)
            self.link(node, output, turned, "")
            node, output = turned, ""
        return node, output


def build(name, plan, textures, folder):
    """One material, two-sided: cloth is a single sheet, seen from both sides. Opaque,
    or masked where a texture has a shape cut out. One of that name is made over."""
    path = f"{folder}/{name}"
    if assets.does_asset_exist(path):
        material = assets.load_asset(path)
        library.delete_all_material_expressions(material)
    else:
        material = unreal.AssetToolsHelpers.get_asset_tools().create_asset(
            name, folder, unreal.Material, unreal.MaterialFactoryNew())
    material.set_editor_property("two_sided", True)
    material.set_editor_property("used_with_skeletal_mesh", True)
    material.set_editor_property("used_with_morph_targets", True)
    material.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED if plan["masked"]
                                 else unreal.BlendMode.BLEND_OPAQUE)
    material.set_editor_property("opacity_mask_clip_value", CLIP)
    graph, inputs = Graph(material, plan, textures), plan["inputs"]
    ends = {target: graph.source(key, inputs[key])
            for key, target in TARGETS.items() if key in inputs}
    if "Emission Color" in inputs:
        glow = graph.node(unreal.MaterialExpressionMultiply)
        for key, slot in (("Emission Color", "A"), ("Emission Strength", "B")):
            node, output = graph.source(key, inputs[key])
            graph.link(node, output, glow, slot)
        ends[properties.MP_EMISSIVE_COLOR] = (glow, "")
    for target, (node, output) in ends.items():
        if not library.connect_material_property(node, output, target):
            raise RuntimeError(f"{name}: {target} could not be connected")
    library.recompile_material(material)
    return material


def make(export, folder, wanted=None):
    """The materials of an export, by the name of the slot they are for, and for each
    what is left to do by hand. `wanted`: only these slots."""
    manifest = json.loads((export / "export.json").read_text(encoding="utf-8"))
    plans = {name: plan for name, plan in material_plans(manifest).items()
             if wanted is None or unreal_name(name) in wanted}
    built = {name: plan for name, plan in plans.items() if plan["inputs"] is not None}
    cut = {plan["inputs"]["Alpha"]["file"] for plan in built.values() if plan["masked"]
           and plan["inputs"]["Alpha"]["channel"] == "a"}
    kinds = {file: kind for plan in built.values() for file, kind in plan["files"].items()}
    textures = {file: import_texture(export / file, folder, kind, cutout=file in cut)
                for file, kind in sorted(kinds.items())}
    return ({unreal_name(name): build(f"M_{unreal_name(name)}", plan, textures, folder)
             for name, plan in built.items()},
            {name: plan["by_hand"] for name, plan in plans.items() if plan["by_hand"]})


def assign(mesh, made):
    """Give the slots of a mesh the materials made for them; return how many got one."""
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


def slot_names(mesh):
    return {str(slot.get_editor_property("material_slot_name"))
            for slot in mesh.get_editor_property("materials")}


def apply(mesh, export, folder):
    """Give one mesh materials built from export.json; return how many slots got one."""
    made, _ = make(export, folder, slot_names(mesh))
    return assign(mesh, made)


def connected_inputs(material):
    """The inputs of a built material that something is connected to, named as in Blender."""
    names = {**TARGETS, "Emission Color": properties.MP_EMISSIVE_COLOR}
    return sorted(key for key, target in names.items()
                  if library.get_material_property_input_node(material, target) is not None)
