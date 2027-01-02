"""Native Blender composition must preserve source attributes and explicit rig weights."""
from __future__ import annotations

from pathlib import Path

import pytest

from conftest import REPO_ROOT, run_blender

pytestmark = [pytest.mark.blender, pytest.mark.blender_rig]

COMPOSITOR = REPO_ROOT / "scripts" / "body_prior_blender_compose.py"

FIXTURE = r"""
import json
import runpy
import sys
from pathlib import Path
import bpy

root = Path(sys.argv[sys.argv.index("--") + 1])
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)

# A source quad with a material, UVs, point color and one weighted bone.
source_mesh = bpy.data.meshes.new("SourceMesh")
source_mesh.from_pydata([(0,0,0), (1,0,0), (1,1,0), (0,1,0)], [], [(0,1,2,3)])
source_mesh.update()
source = bpy.data.objects.new("Body", source_mesh)
bpy.context.scene.collection.objects.link(source)
material = bpy.data.materials.new("SourceMaterial")
source_mesh.materials.append(material)
source_mesh.polygons[0].material_index = 0
uv = source_mesh.uv_layers.new(name="UVMap")
for item, value in zip(uv.data, [(0,0), (1,0), (1,1), (0,1)]):
    item.uv = value
color = source_mesh.color_attributes.new(name="Tint", type="FLOAT_COLOR", domain="POINT")
for item in color.data:
    item.color = (0.2, 0.3, 0.4, 1.0)

arm_data = bpy.data.armatures.new("Rig")
arm = bpy.data.objects.new("Rig", arm_data)
bpy.context.scene.collection.objects.link(arm)
bpy.context.view_layer.objects.active = arm
arm.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bone = arm_data.edit_bones.new("Root")
bone.head, bone.tail = (0,0,0), (0,0,1)
bpy.ops.object.mode_set(mode="OBJECT")
group = source.vertex_groups.new(name="Root")
group.add([0,1,2,3], 1.0, "REPLACE")
modifier = source.modifiers.new("Armature", "ARMATURE")
modifier.object = arm

# Candidate has one incomplete triangle and one complete triangle; only the
# incomplete region may be appended.
candidate_mesh = bpy.data.meshes.new("CandidateMesh")
candidate_mesh.from_pydata(
    [(0,0,1), (1,0,1), (1,1,1), (0,1,1)],
    [], [(0,1,2), (0,2,3)])
candidate_mesh.update()
candidate = bpy.data.objects.new("Prior", candidate_mesh)
candidate.location.x = 2.0  # Exercise candidate-world to source-local conversion.
bpy.context.scene.collection.objects.link(candidate)
candidate_mesh.materials.append(material)
cuv = candidate_mesh.uv_layers.new(name="UVMap")
for item, value in zip(cuv.data, [(0,0), (1,0), (1,1), (0,0), (1,1), (0,1)]):
    item.uv = value
ccolor = candidate_mesh.color_attributes.new(
    name="Tint", type="FLOAT_COLOR", domain="POINT")
for item in ccolor.data:
    item.color = (0.8, 0.7, 0.6, 1.0)

manifest = {
    "schema_version": "1.0",
    "source_object": "Body",
    "candidate_object": "Prior",
    "region_statuses": {"upper": "partial", "lower": "complete"},
    "face_region_ids": ["upper", "lower"],
    "generated_vertex_weights": {
        "0": {"Root": 1.0}, "1": {"Root": 1.0}, "2": {"Root": 1.0}
    }
}
manifest_path = root / "manifest.json"
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
output_path = root / "review.blend"
sys.argv = ["body_prior_blender_compose.py", "--",
            "--source-object", "Body", "--candidate-object", "Prior",
            "--manifest", str(manifest_path), "--output", str(output_path)]
runpy.run_path(str(root / "compositor.py"), run_name="__main__")

review = bpy.data.objects["Body_BodyPriorReview"]
assert len(review.data.vertices) == 7
assert len(review.data.polygons) == 2
assert len(source.data.vertices) == 4 and len(source.data.polygons) == 1
assert [round((review.matrix_world @ review.data.vertices[i].co).x, 6) for i in (4, 5, 6)] == [2.0, 3.0, 3.0]
assert len(review.data.uv_layers) == 1
assert len(review.data.color_attributes["Tint"].data) == 7
assert review.data.materials[0] == material
assert review.vertex_groups["Root"].weight(0) == 1.0
for index in (4, 5, 6):
    assert abs(review.vertex_groups["Root"].weight(index) - 1.0) < 1e-6
report = json.loads(review["body_prior_report"])
assert report["status"] == "needs_review"
assert report["approval_ready"] is False
assert report["appended_polygons"] == 1
assert report["topology_diagnostics"]["boundary_edges"] == 7
assert report["topology_diagnostics"]["connected_face_components"] == 2
assert report["topology_diagnostics"]["degenerate_faces"] == 0
assert report["topology_diagnostics"]["repair_performed"] is False
assert report["contact_diagnostics"]["source_boundary_edges"] == 4
assert report["contact_diagnostics"]["candidate_boundary_edges"] == 3
assert report["contact_diagnostics"]["nearest_boundary_distance"] > 0.0
assert report["contact_diagnostics"]["source_boundary_vertices_within_tolerance"] == 0
assert report["contact_diagnostics"]["bvh_intersection_pairs"] == 0
assert report["contact_diagnostics"]["repair_performed"] is False
assert report["source_geometry_sha256"]
assert report["candidate_geometry_sha256"]
assert output_path.is_file()

# Missing generated-vertex weights must fail before writing another artifact.
manifest["generated_vertex_weights"] = {}
manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
sys.argv = ["body_prior_blender_compose.py", "--",
            "--source-object", "Body", "--candidate-object", "Prior",
            "--manifest", str(manifest_path), "--output", str(root / "must_not_exist.blend")]
try:
    runpy.run_path(str(root / "compositor.py"), run_name="__main__")
except ValueError as error:
    assert "missing weights" in str(error)
else:
    raise AssertionError("missing generated-vertex weights were accepted")
assert not (root / "must_not_exist.blend").exists()
"""


def test_native_compositor_preserves_attributes_and_requires_explicit_weights(
    blender: str, tmp_path: Path
) -> None:
    script = tmp_path / "fixture.py"
    script.write_text(FIXTURE, encoding="utf-8")
    # The fixture loads the production script by path from the checked-out repository.
    wrapper = tmp_path / "compositor.py"
    wrapper.write_text(COMPOSITOR.read_text(encoding="utf-8"), encoding="utf-8")
    result = run_blender(
        blender, "--factory-startup", "--python-exit-code", "1",
        "--python", str(script), "--", str(tmp_path),
    )
    assert result.returncode == 0, result.stdout + result.stderr
