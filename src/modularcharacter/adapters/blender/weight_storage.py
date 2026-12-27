"""How far Unreal's 8-bit weights carry the vertices of a posed character; see
core/validation/weight_storage.py for how it stores them."""
from __future__ import annotations

import math

import numpy

from modularcharacter.core.validation.weight_storage import stored_weights


class StoredWeights:
    """What 8 bits change in the weights of one mesh, to be asked in any pose.

    Holds only the vertices whose weights change. Positions are of the mesh at rest
    without its shape keys, in the world; a Blender unit is a metre.
    """

    def __init__(self, obj, armature):
        self.bones = [bone.name for bone in armature.data.bones]
        places = {name: place for place, name in enumerate(self.bones)}
        groups = {group.index: places[group.name] for group in obj.vertex_groups
                  if group.name in places}
        points, bones, changes = [], [], []
        for vertex in obj.data.vertices:
            used = [item for item in vertex.groups if item.group in groups and item.weight > 0]
            kept = stored_weights([item.weight for item in used])
            change = [short - wanted for _, wanted, short in kept]
            if any(abs(value) > 1e-6 for value in change):
                spare = 8 - len(kept)
                points.append((*(obj.matrix_world @ vertex.co), 1.0))
                bones.append([groups[used[index].group] for index, _, _ in kept] + [0] * spare)
                changes.append(change + [0.0] * spare)
        self.points = numpy.array(points, dtype=numpy.float64).reshape(-1, 4)
        self.influences = numpy.array(bones, dtype=numpy.int64).reshape(-1, 8)
        self.changes = numpy.array(changes, dtype=numpy.float64).reshape(-1, 8)

    def largest_distance_cm(self, carried: numpy.ndarray) -> float:
        """The furthest a vertex is from where it would be with exact weights, when the
        bones are carried away from their rest by `carried` (`carried_bones`)."""
        moved = numpy.zeros((len(self.points), 3))
        for slot in range(self.influences.shape[1]):
            used = numpy.flatnonzero(self.changes[:, slot])
            if len(used):
                moved[used] += self.changes[used, slot, None] * numpy.einsum(
                    "nij,nj->ni", carried[self.influences[used, slot]], self.points[used])
        largest = float(numpy.linalg.norm(moved, axis=1).max(initial=0.0)) * 100
        return round(largest, 5) if math.isfinite(largest) else 1e9  # JSON holds no NaN


def carried_bones(armature) -> numpy.ndarray:
    """For every bone of the armature, how its pose carries a point of the world at rest."""
    world = armature.matrix_world
    back = world.inverted()
    return numpy.array([
        (world @ armature.pose.bones[bone.name].matrix @ bone.matrix_local.inverted() @ back)[:3]
        for bone in armature.data.bones], dtype=numpy.float64)
