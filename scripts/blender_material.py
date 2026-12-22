"""Inspect or non-destructively refine materials in a source asset.

Run by material_cli.py inside Blender 4.5 LTS. The source is imported/read but never saved.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from modularcharacter.core.materials.profiles import classify_material  # noqa: E402


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--action", choices=["inspect", "refine"], required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--all-materials", action="store_true")
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    return args


def load_asset(path: Path | None):
    if path is None:
        return
    if not path.is_file():
        raise SystemExit(f"Input file not found: {path}")
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path))
        return
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ext = path.suffix.lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path), use_anim=True)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            bpy.ops.import_scene.obj(filepath=str(path))
    elif ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        raise SystemExit(f"Unsupported input format: {ext}")


def principled(material):
    if not material.use_nodes or material.node_tree is None:
        return None
    return next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)


def socket_value(node, name, default=None):
    socket = node.inputs.get(name)
    if socket is None:
        return default
    return float(socket.default_value)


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
        })
    return records


def refine(records, profile, all_materials):
    selected = []
    profile_type = profile["material_type"]
    for record in records:
        if not record["principled"]:
            continue
        if record["material_type"] != profile_type:
            if not all_materials:
                continue
            continue  # Other profiles are deliberately not guessed or substituted.
        material = bpy.data.materials.get(record["name"])
        if material is None:
            continue
        source_shader = principled(material)
        if source_shader is None:
            continue
        refined_material = material.copy()
        refined_material.name = material.name + "_refined_" + profile["profile_id"]
        shader = principled(refined_material)
        before = {}
        after = {}
        for key, socket_name in (("roughness", "Roughness"), ("metallic", "Metallic"),
                                 ("ior", "IOR")):
            socket = shader.inputs.get(socket_name)
            if socket is None or key not in profile["pbr"]:
                continue
            before[key] = float(socket.default_value)
            socket.default_value = float(profile["pbr"][key])
            after[key] = float(socket.default_value)
        for obj in bpy.data.objects:
            if obj.type != "MESH":
                continue
            for slot in obj.material_slots:
                if slot.material == material:
                    slot.material = refined_material
        selected.append({"source_material": material.name, "refined_material": refined_material.name,
                         "changes": {key: {"before": before[key], "after": after[key]}
                                     for key in after}})
    return selected


def main():
    args = arguments()
    load_asset(args.input)
    records = material_inventory()
    result = {"schema_version": "1.0", "materials": records}
    if args.action == "refine":
        if not args.profile or not args.profile.is_file():
            raise SystemExit("A valid --profile JSON file is required for refinement.")
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        changes = refine(records, profile, args.all_materials)
        result["refinement"] = {"profile_id": profile["profile_id"], "changes": changes,
                                "status": "completed" if changes else "needs_review"}
        if not changes:
            raise SystemExit("No confidently classified matching Principled materials were found.")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(args.output))
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
    report = args.output.with_suffix(".json") if args.action == "refine" else args.output
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Material {args.action} report: {report}")


if __name__ == "__main__":
    main()
