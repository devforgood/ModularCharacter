"""Read what a material does with alpha and light, inside Blender. Changes nothing
except where `make_opaque` says so, in the scene in memory."""
from __future__ import annotations

SEE_THROUGH = (0.1, 0.9)       # alpha strictly between: neither a hole nor solid
SEE_THROUGH_SHARE = 0.5        # of the points sampled, for a surface to count as see-through
SAMPLES = 4000


def principled(material):
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    return next((node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED"),
                None)


def images_behind(socket) -> list:
    """(image node, name of its output used) for every image that feeds `socket`."""
    found, seen, queue = [], set(), list(socket.links) if socket is not None else []
    while queue:
        link = queue.pop()
        node = link.from_node
        if node.type == "TEX_IMAGE" and node.image is not None:
            if (node.name, link.from_socket.name) not in seen:
                seen.add((node.name, link.from_socket.name))
                found.append((node, link.from_socket.name))
            continue
        if node.name in seen:
            continue
        seen.add(node.name)
        queue.extend(entry for socket_in in node.inputs for entry in socket_in.links)
    return found


def driver_of(socket):
    """(image node, "Color", "Alpha", "Red", "Green" or "Blue") when one image drives a
    scalar input directly or through one split of its channels; None otherwise: what
    other nodes make of an image is not worked out."""
    if socket is None or not socket.is_linked:
        return None
    link = socket.links[0]
    if link.from_node.type == "SEPARATE_COLOR":
        split = link.from_socket.name
        behind = link.from_node.inputs[0]
        if split not in ("Red", "Green", "Blue") or not behind.is_linked:
            return None
        node = behind.links[0].from_node
        return (node, split) if node.type == "TEX_IMAGE" and node.image else None
    node = link.from_node
    return (node, link.from_socket.name) if node.type == "TEX_IMAGE" and node.image else None


def channel(pixels, output: str):
    """The values an image node's output gives a scalar input."""
    if output in ("Red", "Green", "Blue", "Alpha"):
        return pixels[..., ("Red", "Green", "Blue", "Alpha").index(output)]
    return pixels[..., 0] * 0.2126 + pixels[..., 1] * 0.7152 + pixels[..., 2] * 0.0722


def pixels_of(image):
    """[height, width, 4], rows from the bottom as Blender has them."""
    import numpy
    width, height = image.size
    flat = numpy.empty(width * height * 4, dtype=numpy.float32)
    image.pixels.foreach_get(flat)
    return flat.reshape(height, width, 4)


def see_through_share(obj, slot: int) -> float | None:
    """Of the corners of the faces that use a material slot, the share where the material
    is neither solid nor a hole. None when no single image drives its alpha."""
    import numpy
    shader = principled(obj.material_slots[slot].material)
    if shader is None:
        return None
    alpha = shader.inputs["Alpha"]
    if not alpha.is_linked:
        return float(SEE_THROUGH[0] < alpha.default_value < SEE_THROUGH[1])
    driver = driver_of(alpha)
    layer = obj.data.uv_layers.active
    if driver is None or layer is None or driver[0].image.size[0] == 0:
        return None
    node, output = driver
    loops = [loop for polygon in obj.data.polygons if polygon.material_index == slot
             for loop in polygon.loop_indices]
    if not loops:
        return None
    values = channel(pixels_of(node.image), output)
    height, width = values.shape
    uv = numpy.array([layer.data[loop].uv for loop in loops[::max(1, len(loops) // SAMPLES)]])
    found = values[(numpy.floor(uv[:, 1] * height).astype(int)) % height,
                   (numpy.floor(uv[:, 0] * width).astype(int)) % width]
    return float(((found > SEE_THROUGH[0]) & (found < SEE_THROUGH[1])).mean())


def make_opaque(objects, everything: bool = False) -> list[str]:
    """Draw solid every material that is see-through over most of its surface, and name
    them. Hair cards and lace, whose alpha cuts holes, stay as they are, unless
    `everything` is to be drawn as the pixel-to-face map has it: solid."""
    changed = []
    for obj in objects:
        for slot, entry in enumerate(obj.material_slots):
            if entry.material is None or entry.material.name in changed:
                continue
            if principled(entry.material) is None:
                continue
            share = 1.0 if everything else see_through_share(obj, slot)
            if share is not None and share > SEE_THROUGH_SHARE:
                socket = principled(entry.material).inputs["Alpha"]
                for link in list(socket.links):
                    entry.material.node_tree.links.remove(link)
                socket.default_value = 1.0
                changed.append(entry.material.name)
    return sorted(changed)


def show_albedo(objects) -> None:
    """Make every material shine with its base colour and nothing else, keeping the holes
    its alpha cuts: what is drawn then is the texture, without light, gloss or relief."""
    import bpy
    plain = bpy.data.materials.new("NoMaterial")
    plain.use_nodes = True
    for obj in objects:      # one without a material would take on the glow of the others
        if not obj.material_slots:
            obj.data.materials.append(plain)
        for slot in obj.material_slots:
            slot.material = slot.material or plain
    for material in {slot.material for obj in objects for slot in obj.material_slots
                     if slot.material}:
        shader = principled(material)
        if shader is None:
            continue
        tree = material.node_tree
        base, glow = shader.inputs["Base Color"], shader.inputs["Emission Color"]
        for node, _ in images_behind(base):
            # Else Cycles multiplies the colour by the image's alpha when only the colour
            # is connected, and a face whose alpha means something else comes out dark.
            node.image.alpha_mode = "CHANNEL_PACKED"
        for link in list(glow.links):
            tree.links.remove(link)
        if base.is_linked:
            tree.links.new(base.links[0].from_socket, glow)
        else:
            glow.default_value = base.default_value
        for link in list(base.links):
            tree.links.remove(link)
        base.default_value = (0.0, 0.0, 0.0, 1.0)
        for name, value in (("Emission Strength", 1.0), ("Specular IOR Level", 0.0),
                            ("Coat Weight", 0.0), ("Sheen Weight", 0.0), ("Metallic", 0.0),
                            ("Transmission Weight", 0.0)):
            socket = shader.inputs[name]
            for link in list(socket.links):
                tree.links.remove(link)
            socket.default_value = value
