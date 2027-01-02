"""Audit source attribute and rig preservation after body-prior composition.

Run Blender with --source-object, --composite-object and --result arguments.
The composite must retain source vertices, polygons and loops as ordered prefixes.
This is a validation gate, not a mesh composer; it never grants approval.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy


def _arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-object", required=True)
    parser.add_argument("--composite-object", required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--tolerance", type=float, default=1e-7)
    args, unknown = parser.parse_known_args(raw)
    if unknown:
        raise SystemExit("Unknown arguments: " + " ".join(unknown))
    if not math.isfinite(args.tolerance) or args.tolerance < 0:
        raise SystemExit("--tolerance must be finite and non-negative")
    return args


def _close(left, right, tolerance):
    return abs(float(left) - float(right)) <= tolerance


def _vector_equal(left, right, tolerance):
    return len(left) == len(right) and all(
        _close(a, b, tolerance) for a, b in zip(left, right, strict=True)
    )


def _same_value(left, right, tolerance):
    if isinstance(left, (tuple, list)) and isinstance(right, (tuple, list)):
        return len(left) == len(right) and all(
            _same_value(a, b, tolerance) for a, b in zip(left, right, strict=True)
        )
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return _close(left, right, tolerance)
    return left == right


def _armature_signature(obj):
    signatures = []
    for modifier in obj.modifiers:
        if modifier.type != "ARMATURE":
            continue
        armature = modifier.object
        bones = []
        if armature is not None and armature.type == "ARMATURE":
            for bone in armature.data.bones:
                bones.append({
                    "name": bone.name,
                    "parent": bone.parent.name if bone.parent else None,
                    "use_deform": bone.use_deform,
                    "matrix_local": tuple(
                        tuple(float(value) for value in row) for row in bone.matrix_local
                    ),
                })
        signatures.append({
            "name": modifier.name,
            "target": armature.name if armature else None,
            "target_data": armature.data.name if armature and armature.data else None,
            "bones": bones,
            "use_vertex_groups": modifier.use_vertex_groups,
            "use_bone_envelopes": modifier.use_bone_envelopes,
            "use_deform_preserve_volume": modifier.use_deform_preserve_volume,
            "show_viewport": modifier.show_viewport,
            "show_render": modifier.show_render,
        })
    return signatures


def audit(source, composite, tolerance):
    if source.type != "MESH" or composite.type != "MESH":
        raise ValueError("source and composite objects must both be meshes")
    src, out = source.data, composite.data
    failures, checks = [], {}

    def record(name, passed, reason):
        checks[name] = bool(passed)
        if not passed:
            failures.append(reason)

    vertices_ok = len(out.vertices) >= len(src.vertices) and all(
        _vector_equal(src.vertices[i].co, out.vertices[i].co, tolerance)
        for i in range(len(src.vertices))
    )
    record("source_vertex_prefix_preserved", vertices_ok, "source vertex coordinates/order changed")

    polygons_ok = len(out.polygons) >= len(src.polygons) and all(
        tuple(src.polygons[i].vertices) == tuple(out.polygons[i].vertices)
        for i in range(len(src.polygons))
    )
    record("source_polygon_prefix_preserved", polygons_ok, "source polygon topology/order changed")

    material_indices_ok = len(out.polygons) >= len(src.polygons) and all(
        src.polygons[i].material_index == out.polygons[i].material_index
        for i in range(len(src.polygons))
    )
    record("source_polygon_material_indices_preserved", material_indices_ok,
           "source polygon material assignments changed")

    loops_ok = len(out.loops) >= len(src.loops) and all(
        src.loops[i].vertex_index == out.loops[i].vertex_index
        for i in range(len(src.loops))
    )
    record("source_loop_prefix_preserved", loops_ok, "source loop ordering changed")

    src_uv = {layer.name: layer for layer in src.uv_layers}
    out_uv = {layer.name: layer for layer in out.uv_layers}
    uv_ok = set(src_uv).issubset(out_uv)
    for name, layer in src_uv.items():
        target = out_uv.get(name)
        if target is None or len(target.data) < len(layer.data):
            uv_ok = False
            continue
        uv_ok = uv_ok and all(
            _vector_equal(layer.data[i].uv, target.data[i].uv, tolerance)
            for i in range(len(layer.data))
        )
    record("source_uv_layers_preserved", uv_ok, "source UV layers or loop coordinates changed")

    src_colors = {attr.name: attr for attr in src.color_attributes}
    out_colors = {attr.name: attr for attr in out.color_attributes}
    colors_ok = set(src_colors).issubset(out_colors)
    for name, attr in src_colors.items():
        target = out_colors.get(name)
        if target is None or target.domain != attr.domain or target.data_type != attr.data_type:
            colors_ok = False
            continue
        if len(target.data) < len(attr.data):
            colors_ok = False
            continue
        for i, item in enumerate(attr.data):
            left, right = tuple(item.color), tuple(target.data[i].color)
            if not _same_value(left, right, tolerance):
                colors_ok = False
                break
    record("source_color_attributes_preserved", colors_ok,
           "source color attributes changed or are missing")

    src_materials = [slot.material.name if slot.material else None for slot in source.material_slots]
    out_materials = [slot.material.name if slot.material else None for slot in composite.material_slots]
    materials_ok = out_materials[:len(src_materials)] == src_materials
    record("source_material_slots_preserved", materials_ok,
           "source material slot order/identity changed")

    src_groups = {group.name: group.index for group in source.vertex_groups}
    out_groups = {group.name: group.index for group in composite.vertex_groups}
    groups_ok = (
        set(src_groups).issubset(out_groups)
        and all(
            composite.vertex_groups[index].name == name
            for name, index in src_groups.items()
            if index < len(composite.vertex_groups)
        )
    )
    if groups_ok:
        for vertex in src.vertices:
            old_weights = {
                source.vertex_groups[item.group].name: item.weight
                for item in vertex.groups if item.group < len(source.vertex_groups)
            }
            new_weights = {
                composite.vertex_groups[item.group].name: item.weight
                for item in out.vertices[vertex.index].groups
                if item.group < len(composite.vertex_groups)
            }
            if set(old_weights) != set(new_weights) or any(
                not _close(weight, new_weights[name], tolerance)
                for name, weight in old_weights.items()
            ):
                groups_ok = False
                break
    record("source_vertex_group_weights_preserved", groups_ok,
           "source vertex-group names or weights changed")

    src_armatures = _armature_signature(source)
    out_armatures = _armature_signature(composite)
    armatures_ok = out_armatures[:len(src_armatures)] == src_armatures
    record("armature_modifier_stack_preserved", armatures_ok,
           "source armature modifier targets/settings changed")

    generated_weights_ok = True
    if src_armatures:
        for vertex in out.vertices[len(src.vertices):]:
            weights = [item.weight for item in vertex.groups]
            if (
                any(not math.isfinite(weight) or weight < 0.0 or weight > 1.0
                    for weight in weights)
                or not _close(sum(weights), 1.0, 1e-4)
            ):
                generated_weights_ok = False
                break
    record("generated_vertex_weights_normalized", generated_weights_ok,
           "generated vertices do not have normalized skin weights")

    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "blender_source_attribute_and_rig_prefix_audit_v1",
        "blender_version": bpy.app.version_string,
        "source_object": source.name,
        "composite_object": composite.name,
        "source_counts": {"vertices": len(src.vertices), "polygons": len(src.polygons),
                          "loops": len(src.loops)},
        "composite_counts": {"vertices": len(out.vertices), "polygons": len(out.polygons),
                             "loops": len(out.loops)},
        "source_uv_layers": sorted(src_uv),
        "source_color_attributes": sorted(src_colors),
        "source_material_slots": src_materials,
        "source_vertex_groups": sorted(src_groups),
        "armature_modifiers": src_armatures,
        "checks": checks,
        "passed": not failures,
        "failures": failures,
        "review_reasons": [
            "this audit verifies preservation, not anatomical correctness or visual quality",
            "generated skin weights must follow an explicit approved transfer policy",
            "the result remains unapproved until the complete review workflow accepts it",
        ],
    }


def main():
    args = _arguments()
    result_path = args.result.expanduser().resolve()
    if result_path.exists():
        raise SystemExit("result path already exists")
    source = bpy.data.objects.get(args.source_object)
    composite = bpy.data.objects.get(args.composite_object)
    if source is None or composite is None:
        raise SystemExit("source or composite object was not found in the blend file")
    report = audit(source, composite, args.tolerance)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    with result_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    if not report["passed"]:
        raise SystemExit("attribute/rig preservation audit failed; see report")


if __name__ == "__main__":
    main()
