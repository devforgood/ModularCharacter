"""What is wrong with the textures and materials of a face, from measurements.

Standard library only. Blender reads the numbers (scripts/blender_face_texture.py);
here they become findings. A finding names a region or material, the number and the
limit it broke. Two kinds: `artifact`, something to repair, and `blocker`, a reason a
region's texels cannot be repaired by themselves.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

# Fine detail (adapters/blender/texture_measures.py) below which a part lacks it: 5 % under
# the least of ten authored characters. With their textures blurred or smeared, 8 of 8
# strongly blurred, 7 of 8 smeared and 6 of 8 moderately blurred faces fall below in some
# part, and so do both faces an image-to-3D model made (docs/FACE_REPAIR.md).
DETAIL_LIMITS = {"skin": 0.44, "brows": 0.56, "eyes": 1.70, "lips": 0.57}


@dataclass(frozen=True)
class DetectorParameters:
    """Rules of thumb; only DETAIL_LIMITS are calibrated."""
    max_metallic: float = 0.1
    min_roughness: float = 0.3
    max_coat: float = 0.2
    max_transmission: float = 0.05
    max_see_through: float = 0.5      # share of a region's texels neither solid nor a hole
    max_overlap: float = 0.05         # share of its texels used twice
    max_degenerate: float = 0.01      # share of its area without any texel
    min_largest_island: float = 0.5   # share of the skin in one piece of the texture

    def as_dict(self) -> dict:
        return {**asdict(self), "min_fine_detail": dict(DETAIL_LIMITS)}


def finding(kind: str, name: str, where: str, value, limit, note: str) -> dict:
    return {"kind": kind, "finding": name, "where": where, "value": value, "limit": limit,
            "note": note}


def diagnose(measured: Mapping, parameters: DetectorParameters | None = None) -> dict:
    """Findings, and `not_judged`: parts too small in the picture to measure."""
    limits = parameters or DetectorParameters()
    found, not_judged = [], []
    for part, detail in measured["detail"].items():
        if detail["fine"] is None:
            not_judged.append(part)
        elif detail["fine"] < DETAIL_LIMITS[part]:
            found.append(finding("artifact", "lacks_fine_detail", part, detail["fine"],
                                 DETAIL_LIMITS[part], "blurred, smeared, or never drawn; "
                                 "which of these is not told apart"))
    skin = measured["regions"].get("face_skin")
    # The face is the material most of the skin has; hair cards may have a little of it.
    if skin and skin["materials"]:
        main = max(skin["materials"], key=lambda entry: entry["triangle_count"])
        found += material_findings(main, measured["materials"].get(main["material"]), limits)
    for region, entry in measured["regions"].items():
        uv = entry["uv"].get(measured["active_uv_layer"])
        if uv is None:
            found.append(finding("blocker", "no_uv_map", region, None, None,
                                 "the texture cannot be found from the mesh"))
            continue
        if (uv["overlap_ratio"] or 0.0) > limits.max_overlap:
            found.append(finding("blocker", "texels_shared", region, uv["overlap_ratio"],
                                 limits.max_overlap,
                                 "a repair of one place shows in another, often mirrored"))
        if uv["degenerate_area_ratio"] > limits.max_degenerate:
            found.append(finding("blocker", "uv_degenerate", region, uv["degenerate_area_ratio"],
                                 limits.max_degenerate, "surface without texels of its own"))
        if uv["outside_unit_square"]:
            found.append(finding("blocker", "uv_outside_unit_square", region,
                                 uv["outside_unit_square"], 0, "tiles or UDIM: not handled"))
        if region == "face_skin" and uv["largest_island_ratio"] < limits.min_largest_island:
            found.append(finding("blocker", "uv_shattered", region, uv["largest_island_ratio"],
                                 limits.min_largest_island,
                                 "neighbours on the face are not neighbours in the texture"))
    return {"parameters": limits.as_dict(), "findings": found, "not_judged": not_judged}


def material_findings(use: Mapping, inputs: Mapping | None,
                      limits: DetectorParameters) -> list[dict]:
    """What a material does on skin that skin does not do."""
    where, found = use["material"], []
    if inputs is None:
        return [finding("blocker", "material_not_read", where, None, None,
                        use["problem"] or "no Principled BSDF")]
    if use["problem"]:
        found.append(finding("blocker", "base_colour_not_read", where, None, None,
                             use["problem"]))
    elif use["colorspace"] != "sRGB":
        found.append(finding("artifact", "base_colour_space", where, use["colorspace"], "sRGB",
                             "a colour texture read as data"))
    alpha = use.get("alpha")
    if alpha and alpha["see_through_ratio"] > limits.max_see_through:
        found.append(finding("artifact", "see_through", where, alpha["see_through_ratio"],
                             limits.max_see_through, "the face is drawn half transparent"))

    def number(key: str):
        entry = inputs.get(key)
        if entry is None:
            return None
        return use["scalars"].get(key) if entry["linked"] else entry["value"]
    for key, name, limit, above in (
            ("metallic", "metallic_skin", limits.max_metallic, True),
            ("roughness", "glossy_skin", limits.min_roughness, False),
            ("coat", "coated_skin", limits.max_coat, True),
            ("transmission", "glassy_skin", limits.max_transmission, True)):
        value = number(key)
        if value is not None and (value > limit if above else value < limit):
            found.append(finding("artifact", name, where, value, limit,
                                 f"mean {key} on the skin"))
    normal = inputs["normal"]
    if normal["linked"] and not normal["images"]:
        found.append(finding("artifact", "normal_without_image", where, None, None,
                             "a normal map is connected that has no image"))
    for image in normal["images"]:
        if image["colorspace"] != "Non-Color":
            found.append(finding("artifact", "normal_colour_space", where, image["colorspace"],
                                 "Non-Color", "a normal map read as colour"))
    return found
