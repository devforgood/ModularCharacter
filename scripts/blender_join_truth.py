"""Join a character's separate mesh objects into one mesh and record which faces were which.

Run inside Blender (tools/segmentation_truth.py does that). Many real characters
come with body, clothing and equipment as separate objects. Joined into one
mesh object, such a character is a single-mesh segmentation problem whose
answer its author already gave: the object, and if needed the material, each
face came from. A rule file says which label each object (or object and
material) is; every face must be matched by a rule, or nothing is written.
The first rule that fits a face decides. Where one object holds pieces of
different kinds, a rule can name separate pieces of it: `connected_to` lists
faces of the object, and the rule is for those faces and all joined to them.

Writes a derived .blend with the joined object (textures packed, the source
untouched) and a reference label file for its faces. The rule index used for
the bookkeeping is removed from the mesh before it is saved, so `segment`
cannot see it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from modularcharacter.adapters.blender.scene import load_source  # noqa: E402
from modularcharacter.core.segmentation.labels import LABEL_FILE_VERSION, LABELS  # noqa: E402

ATTRIBUTE = "_truth_rule"


def pieces(mesh, faces: list[int]) -> set[int]:
    """The faces joined to the given ones through shared vertices, themselves included."""
    outside = [face for face in faces if not 0 <= face < len(mesh.polygons)]
    if outside:
        raise SystemExit(f"connected_to names faces the object does not have: {outside}")
    users: dict[int, list[int]] = {}
    for polygon in mesh.polygons:
        for vertex in polygon.vertices:
            users.setdefault(vertex, []).append(polygon.index)
    found, todo = set(faces), list(faces)
    while todo:
        for vertex in mesh.polygons[todo.pop()].vertices:
            for face in users.pop(vertex, ()):
                if face not in found:
                    found.add(face)
                    todo.append(face)
    return found


def rule_of(rules: list[dict], obj, material: str | None, face: int,
            named: dict[int, set[int]]) -> int | None:
    for index, rule in enumerate(rules):
        if rule["object"] != obj.name:
            continue
        if rule.get("material") is not None and rule["material"] != material:
            continue
        if index in named and face not in named[index]:
            continue
        return index
    return None


def use_textures(spec: dict, source: Path) -> list[str]:
    """Point images at the files the rule file names, in a folder relative to the source.

    Downloads often keep textures in another folder, or as PNG where the FBX asks
    for DDS. Returns the names it could not find; the source folder is not changed.
    """
    wanted = spec.get("textures")
    if not wanted:
        return []
    folder = (source.parent / wanted["folder"]).resolve()
    # by_stem: an image asked for as T_x.dds is the file T_x.* in the folder.
    stems = ({path.stem.lower(): path.name for path in folder.iterdir() if path.is_file()}
             if wanted.get("by_stem") and folder.is_dir() else {})
    missing = []
    for image in bpy.data.images:
        asked = image.filepath.replace("\\", "/").rpartition("/")[2]
        name = wanted.get("images", {}).get(asked) or stems.get(Path(asked).stem.lower())
        if name is None:
            continue
        path = folder / name
        if not path.is_file():
            missing.append(name)
            continue
        image.filepath = str(path)
        image.reload()
    return missing


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--rules", type=Path, required=True)
    parser.add_argument("--blend", type=Path, required=True)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    spec = json.loads(args.rules.read_text(encoding="utf-8"))
    rules = spec["rules"]
    for rule in rules:
        if rule["label"] not in LABELS:
            raise SystemExit(f"Unknown label {rule['label']!r}; known: {', '.join(LABELS)}")
    load_source(args.input)
    missing_textures = use_textures(spec, args.input)
    if missing_textures:
        raise SystemExit(f"Textures not found: {missing_textures}")
    excluded = {entry["object"] for entry in spec.get("exclude", [])}
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    missing_excluded = sorted(excluded - {obj.name for obj in meshes})
    unmatched: dict[str, int] = {}
    counts = [0] * len(rules)
    kept = []
    for obj in meshes:
        if obj.name in excluded:
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        mesh = obj.data
        if not mesh.polygons:
            bpy.data.objects.remove(obj, do_unlink=True)
            continue
        if obj.data.users > 1:
            obj.data = mesh = mesh.copy()
        named = {index: pieces(mesh, rule["connected_to"]) for index, rule in enumerate(rules)
                 if rule["object"] == obj.name and "connected_to" in rule}
        values = []
        for polygon in mesh.polygons:
            slot = mesh.materials[polygon.material_index] if mesh.materials else None
            index = rule_of(rules, obj, slot.name if slot else None,
                            polygon.index, named)
            if index is None:
                key = f"{obj.name} / {slot.name if slot else '-'}"
                unmatched[key] = unmatched.get(key, 0) + 1
                index = -1
            else:
                counts[index] += 1
            values.append(index)
        attribute = mesh.attributes.new(ATTRIBUTE, "INT", "FACE")
        attribute.data.foreach_set("value", values)
        kept.append(obj)
    result = {"status": "failed", "unmatched": unmatched, "missing_excluded": missing_excluded,
              "faces_by_rule": counts, "joined_object": spec["joined_object"]}
    if unmatched or not kept or missing_excluded:
        args.result.write_text(json.dumps(result, indent=2), encoding="utf-8")
        raise SystemExit("Faces without a rule, or excluded objects not found: "
                         + json.dumps({"unmatched": unmatched, "missing": missing_excluded}))
    names = [obj.name for obj in kept]
    bpy.ops.object.select_all(action="DESELECT")
    for obj in kept:
        obj.select_set(True)
    active = max(kept, key=lambda obj: len(obj.data.polygons))
    bpy.context.view_layer.objects.active = active
    if len(kept) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = spec["joined_object"]
    mesh = joined.data
    values = [0] * len(mesh.polygons)
    mesh.attributes[ATTRIBUTE].data.foreach_get("value", values)
    mesh.attributes.remove(mesh.attributes[ATTRIBUTE])
    labels = [rules[index]["label"] for index in values]
    by_rule = [{**rules[index], "face_count": values.count(index)} for index in range(len(rules))]
    try:
        bpy.ops.file.pack_all()
    except RuntimeError as error:   # a texture that cannot be found stays a path
        result["pack_warning"] = str(error)
    args.blend.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(args.blend), check_existing=False)
    args.truth.write_text(json.dumps({
        "schema_version": LABEL_FILE_VERSION, "object": joined.name,
        "face_count": len(labels), "labels": labels,
        "provenance": {**spec.get("provenance", {}), "character": spec.get("character"),
                       "source": spec.get("source"), "by_rule": by_rule,
                       "excluded": spec.get("exclude", [])},
    }), encoding="utf-8")
    result.update(status="completed", face_count=len(labels),
                  objects_joined=names)
    args.result.write_text(json.dumps(result, indent=2), encoding="utf-8")


main()
