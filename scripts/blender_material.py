"""Inspect or non-destructively refine materials in a source asset.

Run by material_cli.py inside Blender 4.5 LTS. The source is imported/read but never saved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from modularcharacter.core.materials.profiles import classify_material  # noqa: E402
from modularcharacter.adapters.blender.scene import load_source  # noqa: E402


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--action", choices=["inspect", "refine"], required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--all-materials", action="store_true")
    parser.add_argument("--material", action="append", default=[])
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def load_asset(path: Path | None):
    if path is None:
        return
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        load_source(path)


def principled(material):
    if not material.use_nodes or material.node_tree is None:
        return None
    return next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)


def socket_value(node, name, default=None):
    socket = node.inputs.get(name)
    if socket is None:
        return default
    return float(socket.default_value)


def connection(shader, name: str) -> dict:
    socket = shader.inputs.get(name)
    if socket is None:
        return {"linked": False, "images": [], "nodes": []}
    behind = nodes_behind(socket)
    return {"linked": socket.is_linked,
            "images": sorted({node.image.name for node in behind
                              if node.type == "TEX_IMAGE" and node.image}),
            "nodes": sorted({node.type for node in behind})}


def problems_of(material, shader, has_uv: bool) -> list[str]:
    """What stands in the way of refining or baking this material."""
    problems = []
    if shader is None:
        problems.append("no Principled BSDF node")
    images = [node for node in (material.node_tree.nodes if material.node_tree else [])
              if node.type == "TEX_IMAGE"]
    problems += [f"image node {node.name} has no image" for node in images if node.image is None]
    problems += [f"image {node.image.name} cannot be read" for node in images
                 if node.image is not None and node.image.size[0] == 0]
    if images and not has_uv:
        problems.append("textured, but no mesh that uses it has a UV map")
    return problems


def material_inventory():
    records = []
    for material in bpy.data.materials:
        users = []
        assignments = []
        for obj in bpy.data.objects:
            if obj.type != "MESH":
                continue
            for slot_index, slot in enumerate(obj.material_slots):
                if slot.material == material:
                    count = sum(1 for poly in obj.data.polygons if poly.material_index == slot_index)
                    assignments.append({"object": obj.name, "slot_index": slot_index,
                                        "polygon_count": count})
                    if obj.name not in users:
                        users.append(obj.name)
        shader = principled(material)
        textures = []
        if material.node_tree:
            for node in material.node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image:
                    image = node.image
                    usage = sorted({link.to_socket.name for output in node.outputs
                                    for link in output.links})
                    textures.append({"image": image.name, "size": [int(image.size[0]), int(image.size[1])],
                                     "colorspace": image.colorspace_settings.name,
                                     "packed": image.packed_file is not None, "used_for": usage})
        material_type, confidence, method = classify_material(material.name)
        uv_objects = [obj.name for obj in bpy.data.objects if obj.type == "MESH"
                      and any(slot.material == material for slot in obj.material_slots)
                      and len(obj.data.uv_layers) > 0]
        records.append({
            "name": material.name, "use_nodes": material.use_nodes,
            "material_type": material_type, "classification_confidence": confidence,
            "classification_method": method, "users": users, "assignments": assignments,
            "uv_objects": uv_objects, "has_uv": bool(uv_objects), "textures": textures,
            "principled": ({"base_color": list(shader.inputs["Base Color"].default_value),
                            "roughness": socket_value(shader, "Roughness"),
                            "metallic": socket_value(shader, "Metallic"),
                            "ior": socket_value(shader, "IOR")} if shader else None),
            # What drives each input: a number, or the images behind it.
            "connections": ({name: connection(shader, name) for name in
                             ("Base Color", "Roughness", "Metallic", "Normal")}
                            if shader else None),
            "problems": problems_of(material, shader, bool(uv_objects)),
        })
    return records


# Profile key, Principled BSDF input. A linked input is driven by a texture or a
# node, so its number does nothing: it is reported as skipped, not as changed.
SCALAR_SOCKETS = (("roughness", "Roughness"), ("metallic", "Metallic"), ("ior", "IOR"),
                  ("coat_weight", "Coat Weight"))
# Profile key, type of the node behind the shader's Normal input whose Strength is set.
STRENGTH_NODES = (("normal_strength", "NORMAL_MAP"), ("bump_strength", "BUMP"))


def nodes_behind(socket) -> list:
    """Every node that feeds `socket`, directly or through other nodes."""
    found, queue = [], [link.from_node for link in socket.links]
    while queue:
        node = queue.pop()
        if node in found:
            continue
        found.append(node)
        queue.extend(link.from_node for entry in node.inputs for link in entry.links)
    return found


def apply_profile(shader, values: dict) -> tuple[dict, dict]:
    """Set what the profile names on one shader; return (changes, skipped with reasons)."""
    changes, skipped = {}, {}
    for key, socket_name in SCALAR_SOCKETS:
        if key not in values:
            continue
        socket = shader.inputs.get(socket_name)
        if socket is None:
            skipped[key] = f"the shader has no {socket_name} input"
        elif socket.is_linked:
            skipped[key] = f"{socket_name} is driven by a texture or node"
        else:
            before = float(socket.default_value)
            socket.default_value = float(values[key])
            changes[key] = {"before": before, "after": float(socket.default_value)}
    behind = nodes_behind(shader.inputs["Normal"]) if shader.inputs.get("Normal") else []
    for key, node_type in STRENGTH_NODES:
        if key not in values:
            continue
        nodes = [node for node in behind if node.type == node_type
                 and not node.inputs["Strength"].is_linked]
        if not nodes:
            skipped[key] = "no such node feeds the shader's Normal input"
            continue
        before = [float(node.inputs["Strength"].default_value) for node in nodes]
        for node in nodes:
            node.inputs["Strength"].default_value = float(values[key])
        changes[key] = {"before": before[0] if len(before) == 1 else before,
                        "after": float(values[key])}
    return changes, skipped


def refine(records, profile, all_materials, named=()):
    selected, unchanged = [], []
    profile_type = profile["material_type"]
    if named:  # the user says which materials these are; names are not consulted
        by_name = {record["name"]: record for record in records}
        unknown = [name for name in named if name not in by_name]
        if unknown:
            raise SystemExit(f"No material named {', '.join(unknown)}. The asset has: "
                             + ", ".join(sorted(by_name)) + ".")
        matching = [{**by_name[name], "material_type": profile_type,
                     "classification_confidence": 1.0, "classification_method": "user"}
                    for name in named if by_name[name]["principled"]]
    else:
        matching = [record for record in records
                    if record["principled"] and record["material_type"] == profile_type]
        if not all_materials:
            matching = matching[:1]
    for record in matching:
        material = bpy.data.materials[record["name"]]
        refined_material = material.copy()
        refined_material.name = material.name + "_refined_" + profile["profile_id"]
        changes, skipped = apply_profile(principled(refined_material), profile["pbr"])
        described = {
            "source_material": material.name, "material_type": record["material_type"],
            "classification_confidence": record["classification_confidence"],
            "classification_method": record["classification_method"],
            "changes": changes, "skipped": skipped,
        }
        if not changes:  # nothing the profile names can be set here: leave the material alone
            bpy.data.materials.remove(refined_material)
            unchanged.append(described)
            continue
        for obj in bpy.data.objects:
            if obj.type != "MESH":
                continue
            for slot in obj.material_slots:
                if slot.material == material:
                    slot.material = refined_material
        # Nothing uses the source material now; without this it would not be saved,
        # and the refined file could not show what it was refined from.
        material.use_fake_user = True
        selected.append({**described, "refined_material": refined_material.name})
    return selected, unchanged


def digest(values) -> str:
    return hashlib.sha256(repr(values).encode("utf-8")).hexdigest()[:16]


def snapshot(renamed: dict[str, str] | None = None) -> dict:
    """Everything refinement must leave as it is, as one hash per kind and object.

    `renamed` maps a refined material back to the material it replaces, so that
    the slots of a refined file compare equal to the slots of its source.
    """
    renamed = renamed or {}
    kinds = {"geometry": {}, "uvs": {}, "material_assignments": {}, "skin_weights": {},
             "armatures": {}}
    for obj in sorted(bpy.data.objects, key=lambda item: item.name):
        if obj.type == "ARMATURE":
            kinds["armatures"][obj.name] = digest([
                (bone.name, bone.parent.name if bone.parent else None,
                 [round(v, 6) for row in bone.matrix_local for v in row])
                for bone in obj.data.bones])
        if obj.type != "MESH":
            continue
        mesh = obj.data
        kinds["geometry"][obj.name] = digest([
            [tuple(round(v, 6) for v in vertex.co) for vertex in mesh.vertices],
            [tuple(polygon.vertices) for polygon in mesh.polygons],
            [round(v, 6) for row in obj.matrix_world for v in row]])
        kinds["uvs"][obj.name] = digest([
            (layer.name, [tuple(round(v, 6) for v in entry.uv) for entry in layer.data])
            for layer in mesh.uv_layers])
        kinds["material_assignments"][obj.name] = digest([
            [renamed.get(slot.material.name, slot.material.name) if slot.material else None
             for slot in obj.material_slots],
            [polygon.material_index for polygon in mesh.polygons]])
        names = [group.name for group in obj.vertex_groups]
        kinds["skin_weights"][obj.name] = digest([
            names,
            [sorted((names[entry.group], round(entry.weight, 6)) for entry in vertex.groups)
             for vertex in mesh.vertices],
            sorted(modifier.object.name for modifier in obj.modifiers
                   if modifier.type == "ARMATURE" and modifier.object)])
    return kinds


def preservation(before: dict, after: dict, reopened: dict) -> dict:
    checks = {kind: "passed" if before[kind] == after[kind] == reopened[kind] else "failed"
              for kind in before}
    return {"status": "failed" if "failed" in checks.values() else "passed", "checks": checks,
            "compared": ["source as read", "after refinement", "refined file opened again"]}


def main():
    args = arguments()
    load_asset(args.input)
    records = material_inventory()
    result = {"schema_version": "1.0", "materials": records}
    if args.action == "inspect":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Material inspect report: {args.output}")
        return

    if not args.profile or not args.profile.is_file():
        raise SystemExit("A valid --profile JSON file is required for refinement.")
    profile = json.loads(args.profile.read_text(encoding="utf-8"))
    before = snapshot()
    changes, unchanged = refine(records, profile, args.all_materials, args.material)
    refinement = {"profile_id": profile["profile_id"],
                  "profile_version": profile["schema_version"],
                  "changes": changes, "unchanged": unchanged,
                  "status": "completed" if changes else "needs_review"}
    result["refinement"] = refinement
    report = args.output.with_suffix(".json")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if changes:
        renamed = {entry["refined_material"]: entry["source_material"] for entry in changes}
        after = snapshot(renamed)
        try:  # the refined file must not depend on where the source's textures lie
            bpy.ops.file.pack_all()
        except RuntimeError as error:
            refinement["warnings"] = [f"Some textures could not be packed: {error}"]
        bpy.ops.wm.save_as_mainfile(filepath=str(args.output), copy=True)
        bpy.ops.wm.open_mainfile(filepath=str(args.output))
        refinement["preservation"] = preservation(before, after, snapshot(renamed))
        missing = [entry["refined_material"] for entry in changes
                   if entry["refined_material"] not in bpy.data.materials]
        if missing:
            refinement["preservation"]["status"] = "failed"
            refinement["preservation"]["missing_materials"] = missing
        if refinement["preservation"]["status"] == "failed":
            refinement["status"] = "failed"
    else:
        refinement["reason"] = (
            ("None of the named materials" if args.material else
             "No material is classified as " + profile["material_type"] + " with confidence,")
            + " has a Principled BSDF and a value the profile can set."
            + ("" if args.material else " Name the materials with --material."))
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Material refine report: {report}")


if __name__ == "__main__":
    main()
