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


def measures():
    """The repaint measures. They need numpy, which this file does not ask for
    until a texture is read."""
    from modularcharacter.adapters.blender import repaint_measures
    return repaint_measures


def arguments():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--action", choices=["inspect", "refine", "apply-ai", "bake", "validate"],
                        required=True)
    parser.add_argument("--ai-dir", type=Path)
    parser.add_argument("--mask-expand", type=int, default=4)
    parser.add_argument("--mask-feather", type=int, default=4)
    parser.add_argument("--protect-detail", type=float)
    parser.add_argument("--job", type=Path)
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
                  ("coat_weight", "Coat Weight"), ("sheen_weight", "Sheen Weight"),
                  ("subsurface_weight", "Subsurface Weight"))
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


def refine(records, job):
    """Apply each profile to the materials the job gives it, or that are of its type.

    job: profiles (id -> profile), named ([material, profile id] pairs, the user's
    word), all_materials, auto_confidence.
    """
    selected, unchanged = [], []
    profiles = job["profiles"]
    matching = []
    if job["named"]:  # the user says which materials these are; names are not consulted
        by_name = {record["name"]: record for record in records}
        unknown = [name for name, _ in job["named"] if name not in by_name]
        if unknown:
            raise SystemExit(f"No material named {', '.join(unknown)}. The asset has: "
                             + ", ".join(sorted(by_name)) + ".")
        matching = [({**by_name[name], "material_type": profiles[profile_id]["material_type"],
                      "classification_confidence": 1.0, "classification_method": "user"},
                     profiles[profile_id])
                    for name, profile_id in job["named"] if by_name[name]["principled"]]
    else:
        for profile in profiles.values():
            found = [record for record in records
                     if record["principled"] and record["material_type"] == profile["material_type"]
                     and record["classification_confidence"] >= job["auto_confidence"]]
            matching += [(record, profile)
                         for record in (found if job["all_materials"] else found[:1])]
    for record, profile in matching:
        material = bpy.data.materials[record["name"]]
        refined_material = material.copy()
        refined_material.name = material.name + "_refined_" + profile["profile_id"]
        changes, skipped = apply_profile(principled(refined_material), profile["pbr"])
        described = {
            "source_material": material.name, "profile_id": profile["profile_id"],
            "material_type": record["material_type"],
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


# -- textures for the AI stage -----------------------------------------------------------

def pixels_of(image):
    """The image as an array [height, width, 4], rows from the bottom as Blender has them."""
    import numpy
    width, height = image.size
    flat = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(flat)
    return flat.reshape(height, width, 4)


def save_png(name: str, array, path: Path, colorspace: str = "sRGB") -> None:
    height, width = array.shape[:2]
    image = bpy.data.images.new(name, width=width, height=height, alpha=True)
    image.colorspace_settings.name = colorspace
    image.pixels.foreach_set(array.astype("float32").ravel())
    image.filepath_raw = str(path)
    image.file_format = "PNG"
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save()
    bpy.data.images.remove(image)
    if not path.is_file():
        raise RuntimeError(f"Blender did not write {path.name}.")


def rasterize(triangles, width: int, height: int):
    """Texels whose centre lies in a UV triangle or within half a texel of it.

    Returns (mask, triangles outside the unit square). The half texel keeps the
    seams between triangles and the border of an island inside the mask.
    """
    import numpy
    mask = numpy.zeros((height, width), dtype=bool)
    outside = 0
    for (ax, ay), (bx, by), (cx, cy) in triangles:
        if min(ax, bx, cx) < 0 or max(ax, bx, cx) > 1 or min(ay, by, cy) < 0 or max(
                ay, by, cy) > 1:
            outside += 1
            continue
        points = [(ax * width, ay * height), (bx * width, by * height), (cx * width, cy * height)]
        area = ((points[1][0] - points[0][0]) * (points[2][1] - points[0][1])
                - (points[2][0] - points[0][0]) * (points[1][1] - points[0][1]))
        if area < 0:
            points = [points[0], points[2], points[1]]
        left = max(int(min(p[0] for p in points) - 1), 0)
        right = min(int(max(p[0] for p in points) + 2), width)
        low = max(int(min(p[1] for p in points) - 1), 0)
        high = min(int(max(p[1] for p in points) + 2), height)
        if right <= left or high <= low:
            continue
        xs = numpy.arange(left, right) + 0.5
        ys = (numpy.arange(low, high) + 0.5)[:, None]
        inside = numpy.ones((high - low, right - left), dtype=bool)
        for (px, py), (qx, qy) in zip(points, points[1:] + points[:1], strict=True):
            length = max(((qx - px) ** 2 + (qy - py) ** 2) ** 0.5, 1e-12)
            # Signed distance to the edge, positive inside.
            inside &= ((qx - px) * (ys - py) - (qy - py) * (xs - px)) / length >= -0.5
        mask[low:high, left:right] |= inside
    return mask, outside


def dilated(mask, texels: int):
    import numpy
    for _ in range(max(texels, 0)):
        padded = numpy.pad(mask, 1)
        mask = (padded[1:-1, 1:-1] | padded[:-2, 1:-1] | padded[2:, 1:-1]
                | padded[1:-1, :-2] | padded[1:-1, 2:])
    return mask


def blurred(values, radius: int):
    """Box blur, twice, so that an edge falls off over about 2 * radius texels."""
    import numpy
    if radius <= 0:
        return values
    for _ in range(2):
        for axis in (0, 1):
            padded = numpy.pad(values, [(radius + 1, radius) if a == axis else (0, 0)
                                        for a in (0, 1)], mode="edge")
            total = numpy.cumsum(padded, axis=axis, dtype=numpy.float64)
            size = values.shape[axis]
            upper = numpy.take(total, range(2 * radius + 1, 2 * radius + 1 + size), axis=axis)
            lower = numpy.take(total, range(0, size), axis=axis)
            values = (upper - lower) / (2 * radius + 1)
    return values


def uv_triangles(material, image) -> tuple[list, list]:
    """UV triangles of the polygons that use `material`, and of those that use another
    material with the same image: texels of the second kind are not `material`'s to change."""
    own, others = [], []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.uv_layers.active:
            continue
        uses_image = [slot.material is not None and slot.material != material
                      and slot.material.node_tree is not None
                      and any(node.type == "TEX_IMAGE" and node.image == image
                              for node in slot.material.node_tree.nodes)
                      for slot in obj.material_slots]
        is_own = [slot.material == material for slot in obj.material_slots]
        if not any(is_own) and not any(uses_image):
            continue
        mesh = obj.data
        mesh.calc_loop_triangles()
        uv = mesh.uv_layers.active.data
        for triangle in mesh.loop_triangles:
            index = triangle.material_index
            if index >= len(is_own):
                continue
            corners = [tuple(uv[loop].uv) for loop in triangle.loops]
            if is_own[index]:
                own.append(corners)
            elif uses_image[index]:
                others.append(corners)
    return own, others


def seam_pairs(material, width: int, height: int) -> list:
    """For every mesh edge of `material` that lies in two places of the UV map, a
    point just inside the island on each side: neighbours on the surface, apart in
    the texture. The points are the middles of the two UV edges, moved a texel and
    a half toward the middle of their polygons."""
    reach = 1.5 / max(min(width, height), 1)
    pairs = []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.uv_layers.active:
            continue
        own = [slot.material == material for slot in obj.material_slots]
        if not any(own):
            continue
        mesh = obj.data
        uv = mesh.uv_layers.active.data
        sides: dict[tuple[int, int], list] = {}
        for polygon in mesh.polygons:
            if polygon.material_index >= len(own) or not own[polygon.material_index]:
                continue
            loops = list(polygon.loop_indices)
            corners = [uv[loop].uv for loop in loops]
            middle = (sum(corner[0] for corner in corners) / len(corners),
                      sum(corner[1] for corner in corners) / len(corners))
            for first, second in zip(loops, loops[1:] + loops[:1], strict=True):
                key = tuple(sorted((mesh.loops[first].vertex_index,
                                    mesh.loops[second].vertex_index)))
                ends = {mesh.loops[first].vertex_index: tuple(uv[first].uv),
                        mesh.loops[second].vertex_index: tuple(uv[second].uv)}
                sides.setdefault(key, []).append((ends[key[0]], ends[key[1]], middle))
        for found in sides.values():
            if len(found) != 2:
                continue        # an open edge, or one more than two polygons meet at
            (a1, b1, m1), (a2, b2, m2) = found
            if max(abs(a1[0] - a2[0]), abs(a1[1] - a2[1]),
                   abs(b1[0] - b2[0]), abs(b1[1] - b2[1])) < 1e-6:
                continue        # the same place in the UV map: no seam
            points = []
            for a, b, m in ((a1, b1, m1), (a2, b2, m2)):
                x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
                away = ((m[0] - x) ** 2 + (m[1] - y) ** 2) ** 0.5
                step = min(reach, away) / away if away > 0 else 0.0
                points.append([x + (m[0] - x) * step, y + (m[1] - y) * step])
            if all(0 <= value <= 1 for point in points for value in point):
                pairs.append(points)
    return pairs


def prepare_ai_input(entry: dict, index: int, directory: Path, expand: int, feather: int,
                     protect_detail: float | None = None) -> None:
    """Write the base colour texture of one refined material and the mask of its texels.

    With `protect_detail`, the tiles of the texture whose fine detail is that much
    or more are taken out of the mask: the repaint cannot change them.

    Sets entry["ai_input"], or entry["ai_skipped"] with the reason when the
    material has nothing an image model could safely be given.
    """
    import numpy
    material = bpy.data.materials[entry["refined_material"]]
    shader = principled(material)
    images = [node.image for node in nodes_behind(shader.inputs["Base Color"])
              if node.type == "TEX_IMAGE" and node.image]
    images = list(dict.fromkeys(images))
    if len(images) != 1:
        entry["ai_skipped"] = (f"{len(images)} images drive Base Color; exactly one is needed")
        return
    image = images[0]
    width, height = image.size
    if width == 0 or height == 0:
        entry["ai_skipped"] = f"image {image.name} cannot be read"
        return
    own, others = uv_triangles(material, image)
    if not own:
        entry["ai_skipped"] = "no polygon with a UV map uses the material"
        return
    hard, outside = rasterize(own, width, height)
    taken, _ = rasterize(others, width, height)
    if not hard.any():
        entry["ai_skipped"] = "the material's UVs cover no texel inside the unit square"
        return
    soft = numpy.maximum(blurred(dilated(hard, expand).astype(numpy.float64), feather),
                         hard.astype(numpy.float64))
    overlap = int((hard & taken).sum())
    soft[taken] = 0.0  # texels another material shows are never changed
    protected = None
    if protect_detail is not None:
        kept = measures().detailed_tiles(pixels_of(image), protect_detail) & (soft > 0)
        soft[kept] = 0.0
        protected = {"level": protect_detail, "tile_size": measures().TILE,
                     "texels": int(kept.sum())}
    soft = numpy.round(soft * 255.0) / 255.0  # as the 8-bit file will hold it
    mask = numpy.zeros((height, width, 4), dtype=numpy.float32)
    mask[..., :3] = soft[..., None]
    mask[..., 3] = 1.0
    stem = f"{index:02d}"
    save_png("ai_base_color", pixels_of(image), directory / f"{stem}_base_color.png",
             image.colorspace_settings.name)
    save_png("ai_mask", mask, directory / f"{stem}_mask.png", "Non-Color")
    entry["ai_input"] = {
        "image": image.name, "size": [width, height],
        "base_color_file": f"{stem}_base_color.png", "mask_file": f"{stem}_mask.png",
        "mask_expand_texels": expand, "mask_feather_texels": feather,
        "mask_coverage": round(float((soft > 0).mean()), 6),
        "texels_shared_with_other_materials": overlap,
        "triangles_outside_unit_square": outside,
        "reduced_to_8_bit": bool(image.is_float),
        # Islands laid over each other are repainted as one and shown as several.
        "uv_overlap": measures().uv_overlap(own, width, height),
        **({"protected_detail": protected} if protected is not None else {}),
    }


def apply_ai(job: dict) -> list[dict]:
    """Composite each generated texture over its original through the mask and use it."""
    import numpy
    directory = Path(job["directory"])
    applied = []
    for item in job["materials"]:
        material = bpy.data.materials[item["refined_material"]]
        original = bpy.data.images[item["image"]]
        width, height = original.size
        before = pixels_of(original)
        mask_image = bpy.data.images.load(str(directory / item["mask_file"]))
        mask = pixels_of(mask_image)[..., 0:1].astype(numpy.float64)
        generated_image = bpy.data.images.load(str(directory / item["generated_file"]))
        generated_size = list(generated_image.size)
        if generated_size != [width, height]:
            generated_image.scale(width, height)
        generated = pixels_of(generated_image)
        result = before.astype(numpy.float64).copy()
        result[..., :3] = before[..., :3] * (1.0 - mask) + generated[..., :3] * mask
        untouched = mask[..., 0] == 0
        difference = numpy.abs(result - before)
        outside = float(difference[untouched].max()) if untouched.any() else 0.0
        if outside != 0.0:
            raise RuntimeError(f"{item['refined_material']}: the composite differs from the "
                               "original outside the mask.")
        save_png("ai_composite", result, directory / item["composite_file"],
                 original.colorspace_settings.name)
        composite = bpy.data.images.load(str(directory / item["composite_file"]))
        composite.name = original.name + "_ai"
        composite.colorspace_settings.name = original.colorspace_settings.name
        composite.pack()
        for node in material.node_tree.nodes:  # the refined copy only; the source keeps its image
            if node.type == "TEX_IMAGE" and node.image == original:
                node.image = composite
        bpy.data.images.remove(mask_image)
        bpy.data.images.remove(generated_image)
        inside = mask[..., 0] > 0
        tiles = tile_changes(before, result, mask[..., 0], height)
        # Measured for the reviewer; none of them accepts or rejects the repaint.
        measured = {
            "tile_detail": measures().tile_detail(before, result, mask[..., 0]),
            "new_lines": measures().new_lines(before, result, mask[..., 0]),
            "repeated_motifs": measures().repeated_motifs(before, result, mask[..., 0]),
            "seams": measures().seam_differences(
                before, result, seam_pairs(material, width, height)),
        }
        applied.append({
            "refined_material": material.name, "source_image": original.name,
            "image": composite.name, "composite_file": item["composite_file"],
            "generated_size": generated_size, "resized": generated_size != [width, height],
            "changed_texel_fraction": round(float(inside.mean()), 6),
            "max_difference_outside_mask": outside,
            "mean_change_inside_mask": round(float(difference[inside][:, :3].mean()), 6)
            if inside.any() else 0.0,
            "tile_changes": tiles, **measured,
        })
    return applied


TILE = 32   # texels; a tile is measured when the mask covers at least half of it


def tile_changes(before, after, mask, height: int) -> dict:
    """How much the repaint changed each tile of the texture the mask mostly covers.

    The change of a tile is the mean absolute difference of its colour channels, on a
    0-255 scale. A model that keeps the texture's pattern and adds grain changes tiles
    a little; one that paints over an emblem, a seam or lettering changes a few tiles
    a lot. These are measured for the reviewer, with the worst tiles located (x, y from
    the image's top-left corner, as image editors show it); no limit is judged.
    """
    import numpy
    rows, columns = before.shape[0] // TILE, before.shape[1] // TILE
    found = []
    for row in range(rows):
        for column in range(columns):
            window = (slice(row * TILE, (row + 1) * TILE), slice(column * TILE, (column + 1) * TILE))
            if mask[window].mean() < 0.5:
                continue
            change = float(numpy.abs(after[window][..., :3] - before[window][..., :3]).mean())
            found.append((change * 255.0, column * TILE, height - (row + 1) * TILE))
    if not found:
        return {"tile_size": TILE, "tiles_measured": 0, "median": None, "p95": None,
                "max": None, "worst": []}
    changes = numpy.array([entry[0] for entry in found])
    worst = sorted(found, reverse=True)[:5]
    return {"tile_size": TILE, "tiles_measured": len(found),
            "median": round(float(numpy.median(changes)), 3),
            "p95": round(float(numpy.percentile(changes, 95)), 3),
            "max": round(float(changes.max()), 3),
            "worst": [{"x": x, "y": y, "change": round(change, 3)} for change, x, y in worst]}


# -- baking ------------------------------------------------------------------------------

# Pass name -> (Blender bake type, colour space of the written image, file suffix).
BAKE_PASSES = {"base_color": ("DIFFUSE", "sRGB", "BaseColor"),
               "roughness": ("ROUGHNESS", "Non-Color", "Roughness"),
               "normal": ("NORMAL", "Non-Color", "Normal"),
               # Blender has no metallic pass: the value is shown as emission and that is baked.
               "metallic": ("EMIT", "Non-Color", "Metallic")}


def safe_name(name: str) -> str:
    return "".join(c if c.isalnum() or c == "_" else "_" for c in name)


def bake_material(material, directory: Path, size: int | None) -> dict:
    """Bake what `material` shows into three images, one UV layout, and write them.

    Nothing is kept in the scene: the image nodes the bake needs are removed again
    and the caller does not save the file.
    """
    users = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"
             and any(slot.material == material for slot in obj.material_slots)]
    if not users:
        return {"skipped": "no mesh in the scene uses the material"}
    without_uv = [obj.name for obj in users if not obj.data.uv_layers.active]
    if without_uv:
        return {"skipped": "no UV map on " + ", ".join(without_uv)}
    shader = principled(material)
    if size is None:  # as large as the largest image the material already uses
        used = [node.image.size[0] for node in material.node_tree.nodes
                if node.type == "TEX_IMAGE" and node.image and node.image.size[0] > 0]
        size = max(used, default=1024)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1  # these passes read the material; nothing is sampled
    # Every material on a baked object needs an active image node, or Blender
    # refuses. The others get a scratch image nobody keeps.
    scratch = bpy.data.images.new("bake_scratch", width=4, height=4)
    targets, added = {}, []
    for obj in users:
        for slot in obj.material_slots:
            other = slot.material
            if other is None or other in targets or not other.use_nodes:
                continue
            node = other.node_tree.nodes.new("ShaderNodeTexImage")
            node.image = scratch
            other.node_tree.nodes.active = node
            targets[other] = node
            added.append((other, node))
    # A metallic surface has no diffuse colour, so its base colour would bake black.
    metallic = shader.inputs["Metallic"]
    metallic_links = [(link.from_socket, link.to_socket) for link in metallic.links]
    metallic_value = metallic.default_value
    result = {}
    try:
        for name, (bake_type, colorspace, suffix) in BAKE_PASSES.items():
            image = bpy.data.images.new(f"bake_{name}", width=size, height=size, alpha=False)
            image.colorspace_settings.name = colorspace
            targets[material].image = image
            if name == "base_color":
                for link in list(metallic.links):
                    material.node_tree.links.remove(link)
                metallic.default_value = 0.0
            emission = surface = None
            if name == "metallic":
                tree = material.node_tree
                output = tree.get_output_node("CYCLES")
                surface = [(link.from_socket, link.to_socket)
                           for link in output.inputs["Surface"].links]
                emission = tree.nodes.new("ShaderNodeEmission")
                if metallic.links:
                    tree.links.new(metallic.links[0].from_socket, emission.inputs["Color"])
                else:
                    emission.inputs["Color"].default_value = (*[metallic.default_value] * 3, 1.0)
                tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
            for index, obj in enumerate(users):
                for other in bpy.context.view_layer.objects:
                    other.select_set(False)
                obj.hide_set(False)
                obj.hide_render = False
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                options = {"type": bake_type, "use_clear": index == 0, "margin": 8}
                if bake_type == "DIFFUSE":
                    options["pass_filter"] = {"COLOR"}
                bpy.ops.object.bake(**options)
            if name == "base_color":
                metallic.default_value = metallic_value
                for source, target in metallic_links:
                    material.node_tree.links.new(source, target)
            if emission is not None:
                material.node_tree.nodes.remove(emission)
                for source, target in surface:
                    material.node_tree.links.new(source, target)
            path = directory / f"T_{safe_name(material.name)}_{suffix}.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            image.filepath_raw = str(path)
            image.file_format = "PNG"
            image.save()
            result[name] = {"file": f"{directory.name}/{path.name}", "size": [size, size],
                            "colorspace": colorspace}
            if name == "normal":
                result[name]["sideways"] = measures().sideways_normals(pixels_of(image))
            targets[material].image = scratch
            bpy.data.images.remove(image)
    finally:
        for other, node in added:
            other.node_tree.nodes.remove(node)
        bpy.data.images.remove(scratch)
    return result


# -- validation of a finished refinement -------------------------------------------------

def check(findings: list[str], applicable: bool = True) -> dict:
    return {"result": "not_applicable" if not applicable else "failed" if findings
            else "passed", "findings": findings}


def validate(job: dict, source_snapshot: dict, source_records: list[dict]) -> dict:
    """Compare the open refined file with the source and with what the manifest says."""
    import numpy
    manifest = job["manifest"]
    workspace = Path(job["workspace"])
    entries = manifest["materials"]
    renamed = {entry["refined_material"]: entry["source_material"] for entry in entries}
    refined_snapshot = snapshot(renamed)
    checks = {kind: check([] if source_snapshot[kind] == refined_snapshot[kind] else
                          [f"{kind} of the refined file differ from the source"])
              for kind in source_snapshot}

    before = {record["name"]: record for record in source_records}
    sockets = dict(SCALAR_SOCKETS)
    strengths = dict(STRENGTH_NODES)
    wrong, kept = [], []
    for entry in entries:
        material = bpy.data.materials.get(entry["refined_material"])
        shader = principled(material) if material else None
        if shader is None:
            wrong.append(f"{entry['refined_material']} is not in the refined file")
            continue
        if not any(slot.material == material for obj in bpy.data.objects if obj.type == "MESH"
                   for slot in obj.material_slots):
            wrong.append(f"{material.name} is in no material slot")
        behind = nodes_behind(shader.inputs["Normal"])
        for key, change in entry["changes"].items():
            if key in sockets:
                found = [float(shader.inputs[sockets[key]].default_value)]
            else:
                found = [float(node.inputs["Strength"].default_value) for node in behind
                         if node.type == strengths[key]]
            if not found or any(abs(value - change["after"]) > 1e-6 for value in found):
                wrong.append(f"{material.name}: {key} is {found}, the manifest says "
                             f"{change['after']}")
        source = bpy.data.materials.get(entry["source_material"])
        source_shader = principled(source) if source else None
        if source_shader is None:
            kept.append(f"{entry['source_material']} is not in the refined file")
            continue
        recorded = before.get(entry["source_material"], {}).get("principled") or {}
        for key, socket_name in (("roughness", "Roughness"), ("metallic", "Metallic"),
                                 ("ior", "IOR")):
            if key in recorded and abs(
                    float(source_shader.inputs[socket_name].default_value) - recorded[key]) > 1e-6:
                kept.append(f"{source.name}: {key} is no longer what the source has")
    checks["refined_materials"] = check(wrong, bool(entries))
    checks["source_materials_kept"] = check(kept, bool(entries))

    def shown(name: str) -> list:
        """The nodes that reach the material's output; a loose node shows nothing."""
        material = bpy.data.materials.get(name)
        output = material.node_tree.get_output_node("CYCLES") if material else None
        return nodes_behind(output.inputs["Surface"]) if output else []

    unreadable = [f"{name}: image {node.image.name if node.image else '(none)'} cannot be read"
                  for name in renamed for node in shown(name)
                  if node.type == "TEX_IMAGE" and (node.image is None or node.image.size[0] == 0)]
    checks["textures_readable"] = check(unreadable, bool(entries))

    def load(relative: str):
        image = bpy.data.images.load(str(workspace / relative))
        if image.size[0] == 0:
            raise RuntimeError(f"{relative} cannot be read")
        return image

    composites, with_ai = [], [entry for entry in entries if entry.get("ai", {}).get("image")]
    for entry in with_ai:
        made = entry["ai"]
        try:
            packed = bpy.data.images.get(made["image"])
            if packed is None or packed.packed_file is None:
                composites.append(f"{made['image']} is not packed in the refined file")
                continue
            original = pixels_of(load("ai/" + made["base_color_file"]))
            mask = pixels_of(load("ai/" + made["mask_file"]))[..., 0]
            composite = pixels_of(load("ai/" + made["composite_file"]))
            outside = mask == 0
            # 8-bit files: equal means within one step of rounding.
            if outside.any() and float(
                    numpy.abs(composite - original)[outside].max()) > 1.5 / 255:
                composites.append(f"{made['composite_file']} differs from the original "
                                  "outside the mask")
            if float(numpy.abs(pixels_of(packed) - composite).max()) > 1.5 / 255:
                composites.append(f"{made['image']} in the refined file is not "
                                  f"{made['composite_file']}")
        except (RuntimeError, KeyError) as error:
            composites.append(f"{entry['refined_material']}: {error}")
    checks["ai_composites"] = check(composites, bool(with_ai))

    baked, with_bake = [], [entry for entry in entries if entry.get("baked")]
    for entry in with_bake:
        for name, made in entry["baked"].items():
            if name == "skipped":
                baked.append(f"{entry['refined_material']}: not baked, {made}")
                continue
            try:
                image = load(made["file"])
                if list(image.size) != made["size"]:
                    baked.append(f"{made['file']} is {list(image.size)}, not {made['size']}")
                # A metallic map of a surface that is not metal is black, rightly.
                if name != "metallic" and float(pixels_of(image)[..., :3].max()) == 0.0:
                    baked.append(f"{made['file']} is black everywhere")
                if made["colorspace"] != BAKE_PASSES[name][1]:
                    baked.append(f"{made['file']} is recorded as {made['colorspace']}")
            except (RuntimeError, KeyError) as error:
                baked.append(f"{entry['refined_material']} {name}: {error}")
    checks["baked_textures"] = check(baked, bool(with_bake))
    return checks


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
    if args.action == "validate":
        # The source was read above; the refined file is opened in its place.
        job = json.loads(args.job.read_text(encoding="utf-8"))
        source_snapshot = snapshot()
        bpy.ops.wm.open_mainfile(filepath=job["refined"])
        args.output.write_text(json.dumps(
            {"blender": bpy.app.version_string,
             "checks": validate(job, source_snapshot, records)}, indent=2), encoding="utf-8")
        print(f"Material validate report: {args.output}")
        return
    if args.action == "bake":
        # The refined file is the open file. It is not saved: baking leaves no trace in it.
        job = json.loads(args.job.read_text(encoding="utf-8"))
        baked = {name: bake_material(bpy.data.materials[name], Path(job["directory"]),
                                     job.get("size"))
                 for name in job["materials"]}
        args.output.write_text(json.dumps({"baked": baked}, indent=2), encoding="utf-8")
        print(f"Material bake report: {args.output}")
        return
    if args.action == "inspect":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Material inspect report: {args.output}")
        return

    if args.action == "apply-ai":
        # The refined file is the open file. Its materials already hold the profile's values.
        job = json.loads(args.job.read_text(encoding="utf-8"))
        before = snapshot()
        applied = apply_ai(job)
        after = snapshot()
        bpy.ops.wm.save_mainfile()
        bpy.ops.wm.open_mainfile(filepath=bpy.data.filepath)
        kept = preservation(before, after, snapshot())
        kept["compared"] = ["refined file", "after compositing", "refined file opened again"]
        missing = [item["image"] for item in applied if item["image"] not in bpy.data.images]
        if missing:
            kept["status"], kept["missing_images"] = "failed", missing
        args.output.write_text(json.dumps({"applied": applied, "preservation": kept}, indent=2),
                               encoding="utf-8")
        print(f"Material apply-ai report: {args.output}")
        return

    job = json.loads(args.job.read_text(encoding="utf-8"))
    before = snapshot()
    changes, unchanged = refine(records, job)
    refinement = {"profiles": [{"profile_id": profile["profile_id"],
                                "profile_version": profile["schema_version"]}
                               for profile in job["profiles"].values()],
                  "changes": changes, "unchanged": unchanged,
                  "status": "completed" if changes else "needs_review"}
    result["refinement"] = refinement
    report = args.output.with_suffix(".json")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if changes:
        renamed = {entry["refined_material"]: entry["source_material"] for entry in changes}
        after = snapshot(renamed)
        if args.ai_dir:
            for index, entry in enumerate(changes):
                prepare_ai_input(entry, index, args.ai_dir, args.mask_expand, args.mask_feather,
                                 args.protect_detail)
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
        types = sorted({profile["material_type"] for profile in job["profiles"].values()})
        refinement["reason"] = (
            ("None of the named materials" if job["named"] else
             "No material is classified as " + " or ".join(types) + " with confidence,")
            + " has a Principled BSDF and a value the profile can set."
            + ("" if job["named"] else " Name the materials with --material."))
    report.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Material refine report: {report}")


if __name__ == "__main__":
    main()
