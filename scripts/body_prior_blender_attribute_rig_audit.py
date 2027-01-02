"""Audit source-attribute and rig preservation after body-prior composition.

Run:
  blender --background scene.blend --python scripts/body_prior_blender_attribute_rig_audit.py -- \
    --source-object BodySource --composite-object BodyComposite --result audit.json

The composite must retain source vertices/faces/loops as exact prefixes. This is a
validation gate, not a mesh composer and never grants approval.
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


def _attribute_value(item, data_type):
    if data_type in {"FLOAT", "INT", "BOOLEAN", "STRING"}:
        return item.value
    if data_type in {"FLOAT_VECTOR", "FLOAT2"}:
        return tuple(item.vector if hasattr(item, "vector") else item.value)
    if data_type == "FLOAT_COLOR":
        return tuple(item.color)
    if data_type == "BYTE_COLOR":
        return tuple(item.color)
    if data_type == "QUATERNION":
        return tuple(item.value)
    if data_type == "FLOAT4X4":
        return tuple(tuple(row) for row in item.value)
    return None


def _same_value(left, right, tolerance):
    if isinstance(left, (tuple, list)) and isinstance(right, (tuple, list)):
        if len(left) != len(right):
            return False
        return all(_same_value(a, b, tolerance) for a, b in zip(left, right, strict=True))
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return _close(left, right, tolerance)
    return left == right


def _armature_signature(obj):
    result = []
    for modifier in obj.modifiers:
        if modifier.type != "ARMATURE":
            continue
        result.append({
            "name": modifier.name,
            "target": modifier.object.name if modifier.object else None,
            "use_vertex_groups": modifier.use_vertex_groups,
            "use_bone_envelopes": modifier.use_bone_envelopes,
            "use_deform_preserve_volume": modifier.use_deform_preserve_volume,
            "show_viewport": modifier.show_viewport,
            "show_render": modifier.show_render,
        })
    return result


def audit(source, composite, tolerance):
    if source.type != "MESH" or composite.type != "MESH":
        raise ValueError("source and composite objects must both be meshes")
    source_mesh, output_mesh = source.data, composite.data
    failures = []
    checks = {}

    if len(output_mesh.vertices) < len(source_mesh.vertices):
        failures.append("composite has fewer vertices than source")
    else:
        vertex_ok = all(
            _vector_equal(source_mesh.vertices[index].co, output_mesh.vertices[index].co, tolerance)
            for index in range(len(source_mesh.vertices))
        )
        checks["source_vertex_prefix_preserved"] = vertex_ok
        if not vertex_ok:
            failures.append("source vertex coordinates/order changed")

    if len(output_mesh.polygons) < len(source_mesh.polygons):
        failures.append("composite has fewer polygons than source")
    else:
        polygon_ok = all(
            tuple(source_mesh.polygons[index].vertices) == tuple(output_mesh.polygons[index].vertices)
            for index in range(len(source_mesh.polygons))
        )
        checks["source_polygon_prefix_preserved"] = polygon_ok
        if not polygon_ok:
            failures.append("source polygon topology/order changed")
        material_index_ok = all(
            source_mesh.polygons[index].material_index == output_mesh.polygons[index].material_index
            for index in range(len(source_mesh.polygons))
        )
        checks["source_polygon_material_indices_preserved"] = material_index_ok
        if not material_index_ok:
            failures.append("source polygon material assignments changed")

    if len(output_mesh.loops) < len(source_mesh.loops):
        failures.append("composite has fewer loops than source")
    else:
        loop_ok = all(
            tuple(source_mesh.loops[index].vertex_index) == tuple(output_mesh.loops[index].vertex_index)
            for index in range(len(source_mesh.loops))
        )
        checks["source_loop_prefix_preserved"] = loop_ok
        if not loop_ok:
            failures.append("source loop ordering changed")

    source_uv = {layer.name: layer for layer in source_mesh.uv_layers}
    output_uv = {layer.name: layer for layer in output_mesh.uv_layers}
    uv_ok = set(source_uv).issubset(output_uv)
    for name, layer in source_uv.items():
        target = output_uv.get(name)
        if target is None or len(target.data) < len(layer.data):
            uv_ok = False
            continue
        uv_ok = uv_ok and all(
            _vector_equal(layer.data[index].uv, target.data[index].uv, tolerance)
            for index in range(len(layer.data))
        )
    checks["source_uv_layers_preserved"] = uv_ok
    if not uv_ok:
        failures.append("source UV layers or loop coordinates changed")

    source_colors = {attr.name: attr for attr in source_mesh.color_attributes}
    output_colors = {attr.name: attr for attr in output_mesh.color_attributes}
    colors_ok = set(source_colors).issubset(output_colors)
    for name, attr in source_colors.items():
        target = output_colors.get(name)
        if target is None or target.domain != attr.domain or target.data_type != attr.data_type:
            colors_ok = False
            continue
        if len(target.data) < len(attr.data):
            colors_ok = False
            continue
        for index, item in enumerate(attr.data):
            left = _attribute_value(item, attr.data_type)
            right = _attribute_value(target.data[index], target.data_type)
            if left is None or right is None or not _same_value(left, right, tolerance):
                colors_ok = False
                break
    checks["source_color_attributes_preserved"] = colors_ok
    if not colors_ok:
        failures.append("source color attributes changed or are missing")

    source_materials = [slot.material.name if slot.material else None for slot in source.material_slots]
    output_materials = [slot.material.name if slot.material else None for slot in composite.material_slots]
    materials_ok = output_materials[:len(source_materials)] == source_materials
    checks["source_material_slots_preserved"] = materials_ok
    if not materials_ok:
        failures.append("source material slot order/identity changed")

    source_groups = {group.name: group.index for group in source.vertex_groups}
    output_groups = {group.name: group.index for group in composite.vertex_groups}
    groups_ok = set(source_groups).issubset(output_groups)
    if groups_ok:
        for vertex in source_mesh.vertices:
            source_weights = {
                source.vertex_groups[item.group].name: item.weight
                for item in vertex.groups if item.group < len(source.vertex_groups)
            }
            output_weights = {
                composite.vertex_groups[item.group].name: item.weight
                for item in output_mesh.vertices[vertex.index].groups
                if item.group < len(composite.vertex_groups)
            }
            for group_name, weight in source_weights.items():
                if not _close(weight, output_weights.get(group_name, 0.0), tolerance):
                    groups_ok = False
                    break
            if not groups_ok:
                break
    checks["source_vertex_group_weights_preserved"] = groups_ok
    if not groups_ok:
        failures.append("source vertex-group names or weights changed")

    source_armatures = _armature_signature(source)
    output_armatures = _armature_signature(composite)
    armatures_ok = output_armatures[:len(source_armatures)] == source_armatures
    checks["armature_modifier_stack_preserved"] = armatures_ok
    if not armatures_ok:
        failures.append("source armature modifier targets/settings changed")

    added_weight_policy_ok = True
    if source_armatures:
        for vertex in output_mesh.vertices[len(source_mesh.vertices):]:
            total = sum(
                item.weight for item in vertex.groups
                if item.group < len(composite.vertex_groups)
            )
            if not math.isfinite(total) or not _close(total, 1.0, 1e-4):
                added_weight_policy_ok = False
                break
    checks["generated_vertex_weights_normalized"] = added_weight_policy_ok
    if not added_weight_policy_ok:
        failures.append("generated vertices do not have normalized skin weights")

    return {
        "schema_version": "1.0",
        "status": "needs_review",
        "approval_ready": False,
        "method": "blender_source_attribute_and_rig_prefix_audit_v1",
        "blender_version": bpy.app.version_string,
        "source_object": source.name,
        "composite_object": composite.name,
        "source_counts": {
            "vertices": len(source_mesh.vertices),
            "polygons": len(source_mesh.polygons),
            "loops": len(source_mesh.loops),
        },
        "composite_counts": {
            "vertices": len(output_mesh.vertices),
            "polygons": len(output_mesh.polygons),
            "loops": len(output_mesh.loops),
        },
        "source_uv_layers": sorted(source_uv),
        "source_color_attributes": sorted(source_colors),
        "source_material_slots": source_materials,
        "source_vertex_groups": sorted(source_groups),
        "armature_modifiers": source_armatures,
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
    with result_path.open("x", encoding="utf-8", newline="\\n") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False)
        stream.write("\\n")
    if not report["passed"]:
        raise SystemExit("attribute/rig preservation audit failed; see report")


if __name__ == "__main__":
    main()
