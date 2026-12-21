"""File formats the pipeline reads and writes. Standard library only."""
from __future__ import annotations

IMPORT_EXTENSIONS = (".fbx", ".obj", ".glb", ".gltf")
PART_EXPORT_FORMATS = ("glb", "fbx", "blend")
# Canonical top-level categories. Face, armor, footwear, gloves and similar
# refinements go into a part's free-form subcategory.
PART_CATEGORIES = ("head", "hair", "body", "clothing", "accessory", "unknown")

# Blender's frame; importers convert every source file into it.
COORDINATE_FRAME = {"up_axis": "Z", "forward_axis": "-Y", "handedness": "right"}
COORDINATE_SYSTEM = "blender_z_up_neg_y_forward"
