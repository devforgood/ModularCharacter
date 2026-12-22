"""Smoothing a face labelling over the face graph.

The labelling that minimizes

    E(L) = sum_i D_i(L_i) + smoothness * sum_(i,j) w_ij * [L_i != L_j]

is looked for. D_i is what it costs to contradict the evidence for face i, scaled
by the face's area; w_ij is the length of the edge two faces share, lowered where
a boundary is likely (a crease, a change of curvature, of material, of evidence).
Minimizing the second sum shortens the boundary, which is what takes the teeth out.

The solver is alpha expansion over a max-flow, which is exact for two labels.
Left alone it would also erase what is thin but real: a strap one face wide costs
as much boundary as a row of teeth. So what the solver changed is looked at piece
by piece, and a piece is put back and pinned when removing it cut a region in
two, removed a region too large to be noise, or shaved off something long and
narrow. The solver must not raise the energy; when it does, or fails, the
labelling given is kept.
"""
from __future__ import annotations

import math
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from modularcharacter.core.segmentation.graph import FaceGraph
from modularcharacter.core.segmentation.labels import SEMANTIC_LABELS, UNKNOWN

SOLVERS = ("graph_cut", "none")
_EPSILON = 1e-9
_FLOOR = 1e-6   # no evidence is ever taken as certain
_ROUNDS = 6


@dataclass(frozen=True)
class RefinementParameters:
    solver: str = "graph_cut"
    smoothness: float = 3.0                  # set on a generated mesh; uncalibrated
    # A hard label does not say how sure it is. The faces along the boundary are
    # the ones a ragged labelling gets wrong, so they are trusted less.
    label_confidence: float = 0.8
    boundary_confidence: float = 0.6
    dihedral_scale: float = 45.0             # degrees; larger makes creases matter less
    curvature_scale: float = 45.0            # degrees
    material_boundary_factor: float = 0.5    # 1 ignores materials
    probability_contrast: float = 2.0        # 0 ignores differences in evidence
    protect_probability: float = 0.95        # faces this sure are not changed
    max_shift: int = 2                       # rings of faces a boundary may move
    max_island_faces: int = 4                # 0 keeps every island
    max_island_area_ratio: float = 0.01      # of the mesh's area
    protect_thin_regions: bool = True
    # A piece shaved off a region is put back when it has more faces than this
    # for every edge that joined it to the region: it was long and narrow.
    max_protrusion_ratio: float = 6.0

    def problems(self) -> list[str]:
        found = []
        if self.solver not in SOLVERS:
            found.append(f"solver must be one of {', '.join(SOLVERS)}")
        if self.smoothness < 0:
            found.append("smoothness cannot be negative")
        for name in ("label_confidence", "boundary_confidence", "protect_probability"):
            if not 0.5 <= getattr(self, name) < 1.0:
                found.append(f"{name} must be at least 0.5 and below 1")
        for name in ("dihedral_scale", "curvature_scale"):
            if getattr(self, name) <= 0:
                found.append(f"{name} must be positive")
        if not 0.0 < self.material_boundary_factor <= 1.0:
            found.append("material_boundary_factor must be above 0 and at most 1")
        if self.probability_contrast < 0 or self.max_shift < 0 or self.max_island_faces < 0:
            found.append("probability_contrast, max_shift and max_island_faces cannot be negative")
        if not 0.0 <= self.max_island_area_ratio <= 1.0:
            found.append("max_island_area_ratio must be between 0 and 1")
        if self.max_protrusion_ratio <= 0:
            found.append("max_protrusion_ratio must be positive")
        return found

    def as_dict(self) -> dict:
        return asdict(self)


class OptimizationError(RuntimeError):
    """A solver could not finish or made the labelling worse."""


def fill_unknown(graph: FaceGraph, labels: Sequence[str],
                 held: Sequence[bool] | None = None) -> tuple[list[str], list[int]]:
    """Give each unlabelled face the label of the nearest labelled face it is joined to.

    Returns the labelling and the faces that were filled. Faces of a component
    with no labelled face stay `unknown`, and so do `held` faces: ones whose
    being unknown is itself the answer (a shell a vote or a person left open).
    """
    filled = list(labels)
    queue = deque(face for face, label in enumerate(filled) if label != UNKNOWN)
    inferred = []
    while queue:
        face = queue.popleft()
        for index in graph.neighbors[face]:
            other = graph.other(index, face)
            if filled[other] == UNKNOWN and not (held and held[other]):
                filled[other] = filled[face]
                inferred.append(other)
                queue.append(other)
    return filled, sorted(inferred)


def boundary_distance(graph: FaceGraph, labels: Sequence[object], limit: int) -> list[int]:
    """Rings of faces between each face and the nearest boundary; `limit + 1` beyond that."""
    distance = [limit + 1] * graph.face_count
    queue = deque()
    for link in graph.links:
        if labels[link.first] != labels[link.second]:
            for face in (link.first, link.second):
                if distance[face] != 0:
                    distance[face] = 0
                    queue.append(face)
    while queue:
        face = queue.popleft()
        if distance[face] >= limit:
            continue
        for index in graph.neighbors[face]:
            other = graph.other(index, face)
            if distance[other] > distance[face] + 1:
                distance[other] = distance[face] + 1
                queue.append(other)
    return distance


def _mean(values: Sequence[float]) -> float:
    positive = [value for value in values if value > 0.0]
    return sum(positive) / len(positive) if positive else 1.0


def unary_costs(
    graph: FaceGraph,
    labels: Sequence[str],
    probabilities: Sequence[Mapping[str, float] | None] | None,
    distance: Sequence[int],
    active: Sequence[str],
    parameters: RefinementParameters,
) -> list[list[float]]:
    """What each active label costs on each face. A face without evidence costs nothing."""
    mean_area = _mean(graph.areas)
    costs = []
    for face, label in enumerate(labels):
        entry = probabilities[face] if probabilities is not None else None
        if entry:
            chances = [max(entry.get(name, 0.0), _FLOOR) for name in active]
        elif label in active and len(active) > 1:
            sure = (parameters.boundary_confidence if distance[face] == 0
                    else parameters.label_confidence)
            chances = [sure if name == label else (1.0 - sure) / (len(active) - 1)
                       for name in active]
        else:
            costs.append([0.0] * len(active))
            continue
        total = sum(chances)
        scale = graph.areas[face] / mean_area
        costs.append([-math.log(chance / total) * scale for chance in chances])
    return costs


def pair_weights(
    graph: FaceGraph,
    material_indices: Sequence[int] | None,
    probabilities: Sequence[Mapping[str, float] | None] | None,
    parameters: RefinementParameters,
) -> list[float]:
    """What it costs to part the two faces of each link."""
    mean_length = _mean([link.length for link in graph.links])
    weights = []
    for link in graph.links:
        weight = link.length / mean_length
        weight *= math.exp(-link.dihedral / parameters.dihedral_scale)
        weight *= math.exp(-abs(graph.curvature[link.first] - graph.curvature[link.second])
                           / parameters.curvature_scale)
        if material_indices is not None \
                and material_indices[link.first] != material_indices[link.second]:
            weight *= parameters.material_boundary_factor
        if probabilities is not None:
            first, second = probabilities[link.first], probabilities[link.second]
            if first and second:
                apart = 0.5 * sum(abs(first.get(name, 0.0) - second.get(name, 0.0))
                                  for name in SEMANTIC_LABELS)
                weight *= math.exp(-parameters.probability_contrast * apart)
        weights.append(weight)
    return weights


def energy(graph: FaceGraph, assignment: Sequence[int], unary: Sequence[Sequence[float]],
           weights: Sequence[float], smoothness: float) -> float:
    total = sum(unary[face][label] for face, label in enumerate(assignment) if label >= 0)
    total += smoothness * sum(weight for link, weight in zip(graph.links, weights, strict=True)
                              if assignment[link.first] != assignment[link.second])
    return total


def label_regions(graph: FaceGraph, assignment: Sequence[int]) -> list[list[int]]:
    """Faces grouped into connected regions of one label."""
    seen = [False] * graph.face_count
    regions = []
    for start in range(graph.face_count):
        if seen[start]:
            continue
        seen[start] = True
        region, stack = [], [start]
        while stack:
            face = stack.pop()
            region.append(face)
            for index in graph.neighbors[face]:
                other = graph.other(index, face)
                if not seen[other] and assignment[other] == assignment[start]:
                    seen[other] = True
                    stack.append(other)
        regions.append(region)
    return regions


def clean_islands(graph: FaceGraph, assignment: list[int], pinned: Sequence[bool],
                  parameters: RefinementParameters) -> tuple[int, int]:
    """Relabel small islands to the label they share most boundary with.

    An island is small when it has few faces and little area. One that is a whole
    component of the mesh is a separate piece, not noise, and is kept; so is one
    with a pinned face. Returns islands and faces relabelled.
    """
    if parameters.max_island_faces == 0:
        return 0, 0
    limit = parameters.max_island_area_ratio * sum(graph.areas)
    islands = faces = 0
    regions = sorted(label_regions(graph, assignment), key=lambda region: (len(region), region[0]))
    for region in regions:
        if len(region) > parameters.max_island_faces or assignment[region[0]] < 0:
            continue
        if sum(graph.areas[face] for face in region) > limit \
                or any(pinned[face] for face in region):
            continue
        inside = set(region)
        shared: dict[int, float] = {}
        for face in region:
            for index in graph.neighbors[face]:
                other = graph.other(index, face)
                if other not in inside and assignment[other] >= 0:
                    shared[assignment[other]] = (shared.get(assignment[other], 0.0)
                                                 + graph.links[index].length)
        shared.pop(assignment[region[0]], None)   # it grew while smaller islands were merged
        if not shared:
            continue
        target = min(shared, key=lambda label: (-shared[label], label))
        for face in region:
            assignment[face] = target
        islands += 1
        faces += len(region)
    return islands, faces


def minimum_cut(node_count: int, source_caps: Sequence[float], sink_caps: Sequence[float],
                pairs: Sequence[tuple[int, int, float, float]]) -> list[bool]:
    """Minimum cut by Dinic's algorithm. Node i has an arc from the source of
    `source_caps[i]` and one to the sink of `sink_caps[i]`; each pair is
    (i, j, capacity i->j, capacity j->i). Returns, per node, whether it ends on
    the sink side."""
    source, sink = node_count, node_count + 1
    head: list[list[int]] = [[] for _ in range(node_count + 2)]
    to: list[int] = []
    cap: list[float] = []

    def arc(a: int, b: int, forward: float, backward: float) -> None:
        head[a].append(len(to))
        to.append(b)
        cap.append(forward)
        head[b].append(len(to))
        to.append(a)
        cap.append(backward)

    for node in range(node_count):
        if source_caps[node] > 0.0:
            arc(source, node, source_caps[node], 0.0)
        if sink_caps[node] > 0.0:
            arc(node, sink, sink_caps[node], 0.0)
    for a, b, forward, backward in pairs:
        if forward > 0.0 or backward > 0.0:
            arc(a, b, forward, backward)

    while True:
        level = [-1] * (node_count + 2)
        level[source] = 0
        queue = deque([source])
        while queue:
            node = queue.popleft()
            for index in head[node]:
                if cap[index] > _EPSILON and level[to[index]] < 0:
                    level[to[index]] = level[node] + 1
                    queue.append(to[index])
        if level[sink] < 0:
            return [level[node] < 0 for node in range(node_count)]
        position = [0] * (node_count + 2)
        path: list[int] = []
        node = source
        while True:
            if node == sink:
                pushed = min(cap[index] for index in path)
                for index in path:
                    cap[index] -= pushed
                    cap[index ^ 1] += pushed
                path, node = [], source
                continue
            advanced = False
            while position[node] < len(head[node]):
                index = head[node][position[node]]
                if cap[index] > _EPSILON and level[to[index]] == level[node] + 1:
                    path.append(index)
                    node = to[index]
                    advanced = True
                    break
                position[node] += 1
            if advanced:
                continue
            if node == source:
                break
            level[node] = -1          # dead end
            index = path.pop()
            node = to[index ^ 1]
            position[node] += 1


def graph_cut(graph: FaceGraph, assignment: list[int], unary, weights, smoothness: float,
              pinned: Sequence[bool], label_count: int, max_rounds: int = 5) -> int:
    """Alpha expansion: for each label in turn, the best set of faces to give it.
    Exact when there are two labels. Returns the number of faces changed."""
    free = [face for face in range(graph.face_count) if assignment[face] >= 0 and not pinned[face]]
    node_of = {face: node for node, face in enumerate(free)}
    start = list(assignment)
    if label_count == 2:
        # From "every face has label 1", one expansion of label 0 reaches every
        # labelling, so the cut is the global minimum.
        for face in free:
            assignment[face] = 1
    for _ in range(max_rounds):
        moved = False
        for alpha in range(label_count if label_count > 2 else 1):
            # A node on the sink side takes alpha; one on the source side keeps its label.
            keep = [unary[face][assignment[face]] for face in free]
            take = [unary[face][alpha] for face in free]
            pairs = []
            for link, weight in zip(graph.links, weights, strict=True):
                weight *= smoothness
                a, b = assignment[link.first], assignment[link.second]
                first, second = node_of.get(link.first), node_of.get(link.second)
                if first is None and second is None:
                    continue
                if first is None or second is None:
                    node, fixed = (second, a) if first is None else (first, b)
                    mine = b if first is None else a
                    if fixed >= 0:
                        keep[node] += weight * (mine != fixed)
                        take[node] += weight * (alpha != fixed)
                    continue
                both_keep = weight * (a != b)
                first_takes = weight * (alpha != b)
                second_takes = weight * (a != alpha)
                # E = both_keep + (first_takes - both_keep) x_i + (0 - first_takes) x_j
                #     + (second_takes + first_takes - both_keep) [x_i = 0 and x_j = 1]
                take[first] += first_takes - both_keep
                take[second] -= first_takes
                pairs.append((first, second, second_takes + first_takes - both_keep, 0.0))
            lowest = [min(k, t) for k, t in zip(keep, take, strict=True)]
            takes = minimum_cut(len(free), [t - low for t, low in zip(take, lowest, strict=True)],
                                [k - low for k, low in zip(keep, lowest, strict=True)], pairs)
            for node, face in enumerate(free):
                if takes[node] and assignment[face] != alpha:
                    assignment[face] = alpha
                    moved = True
        if not moved or label_count <= 2:
            break
    return sum(1 for face in free if assignment[face] != start[face])


def thin_regions_lost(graph: FaceGraph, before: Sequence[int], after: Sequence[int],
                      parameters: RefinementParameters) -> list[int]:
    """Faces whose change removed something that was thin but not noise.

    The changed faces are taken in connected pieces that went from one label to
    another. A piece is at fault when, of the region it was part of,
      - nothing is left beside it and it is larger than an island that is cleaned;
      - what is left touches it in two or more separate places, so it joined them;
      - what is left touches it along few edges for its size, so it stuck out far.
    """
    changed = [face for face in range(graph.face_count)
               if before[face] != after[face] and before[face] >= 0]
    piece_of: dict[int, int] = {}
    pieces: list[list[int]] = []
    for start in changed:
        if start in piece_of:
            continue
        piece_of[start] = len(pieces)
        piece, stack = [], [start]
        while stack:
            face = stack.pop()
            piece.append(face)
            for index in graph.neighbors[face]:
                other = graph.other(index, face)
                if other not in piece_of and before[other] == before[start] \
                        and after[other] == after[start] and before[other] != after[other]:
                    piece_of[other] = len(pieces)
                    stack.append(other)
        pieces.append(piece)

    island_limit = parameters.max_island_area_ratio * sum(graph.areas)
    lost: list[int] = []
    for piece in pieces:
        label = before[piece[0]]
        inside = set(piece)
        contacts, contact_edges = set(), 0
        for face in piece:
            for index in graph.neighbors[face]:
                other = graph.other(index, face)
                if other not in inside and after[other] == label:
                    contacts.add(other)
                    contact_edges += 1
        if not contacts:
            if len(piece) > parameters.max_island_faces \
                    or sum(graph.areas[face] for face in piece) > island_limit:
                lost.extend(piece)
            continue
        # Faces of the region that touch the piece, if only at a vertex: through
        # them two contacts count as one place.
        around = {other for face in piece for vertex in graph.face_vertices[face]
                  for other in graph.vertex_faces[vertex]
                  if other not in inside and after[other] == label}
        start = next(iter(contacts))
        seen, stack = {start}, [start]
        while stack:
            face = stack.pop()
            for index in graph.neighbors[face]:
                other = graph.other(index, face)
                if other in around and other not in seen:
                    seen.add(other)
                    stack.append(other)
        if not contacts <= seen or len(piece) > parameters.max_protrusion_ratio * contact_edges:
            lost.extend(piece)
    return sorted(lost)


def refine_labels(
    graph: FaceGraph,
    labels: Sequence[str],
    probabilities: Sequence[Mapping[str, float] | None] | None = None,
    material_indices: Sequence[int] | None = None,
    parameters: RefinementParameters | None = None,
    held: Sequence[bool] | None = None,
) -> dict:
    """Smooth a labelling. Returns the labels and a record of what was done.

    `held` faces must be unknown and stay unknown; nothing is filled across them.

    status: `refined`, `unchanged` (nothing to improve, or solver `none`),
    `no_labels` (nothing is labelled) or `kept_original` (the solver failed; the
    labels returned are the ones given).
    """
    parameters = parameters or RefinementParameters()
    problems = parameters.problems()
    if problems:
        raise ValueError("; ".join(problems))
    total_area = sum(graph.areas) or 1.0
    record = {
        "solver": parameters.solver, "parameters": parameters.as_dict(), "status": "unchanged",
        "energy_before": None, "energy_after": None,
        "changed_face_count": 0, "changed_face_ratio": 0.0, "changed_area_ratio": 0.0,
        "inferred_face_count": 0, "inferred_area_ratio": 0.0,
        "islands_removed": 0, "island_faces_relabelled": 0, "solver_changes": 0,
        "protected_face_count": 0, "thin_region_faces_restored": 0, "error": None,
    }
    active = [name for name in SEMANTIC_LABELS if name in set(labels)]
    if not active:
        record["status"] = "no_labels"
        return {"labels": list(labels), "refinement": record}
    if parameters.solver == "none":
        return {"labels": list(labels), "refinement": record}

    if held is not None and any(flag and label != UNKNOWN
                                for flag, label in zip(held, labels, strict=True)):
        raise ValueError("Only unknown faces can be held unknown.")
    filled, inferred = fill_unknown(graph, labels, held)
    assignment = [active.index(label) if label in active else -1 for label in filled]
    distance = boundary_distance(graph, filled, parameters.max_shift)
    pinned = [distance[face] > parameters.max_shift for face in range(graph.face_count)]
    if probabilities is not None:
        for face, entry in enumerate(probabilities):
            if entry and max(entry.values()) >= parameters.protect_probability:
                pinned[face] = True
                record["protected_face_count"] += 1
    unary = unary_costs(graph, labels, probabilities, distance, active, parameters)
    weights = pair_weights(graph, material_indices, probabilities, parameters)
    record["energy_before"] = round(energy(graph, assignment, unary, weights,
                                           parameters.smoothness), 6)
    restored = 0
    try:
        islands, island_faces = clean_islands(graph, assignment, pinned, parameters)
        cleaned = energy(graph, assignment, unary, weights, parameters.smoothness)
        start = list(assignment)
        for _ in range(_ROUNDS):
            assignment[:] = start
            changes = graph_cut(graph, assignment, unary, weights, parameters.smoothness,
                                pinned, len(active))
            lost = (thin_regions_lost(graph, start, assignment, parameters)
                    if parameters.protect_thin_regions else [])
            if not lost:
                break
            # Put back and solve again around them, so the boundary settles beside them.
            for face in lost:
                if not pinned[face]:
                    pinned[face] = True
                    restored += 1
        else:
            raise OptimizationError("Thin regions were still being removed after "
                                    f"{_ROUNDS} rounds.")
        after = energy(graph, assignment, unary, weights, parameters.smoothness)
        if after > cleaned + 1e-6 * max(1.0, abs(cleaned)):
            raise OptimizationError(
                f"The solver raised the energy from {cleaned:.6f} to {after:.6f}.")
    except Exception as error:  # noqa: BLE001 - whatever went wrong, the given labels stand
        record.update(status="kept_original", error=f"{type(error).__name__}: {error}")
        return {"labels": list(labels), "refinement": record}

    refined = [active[label] if label >= 0 else UNKNOWN for label in assignment]
    changed = [face for face, label in enumerate(labels)
               if label != UNKNOWN and refined[face] != label]
    record.update(
        status="refined" if changed or inferred else "unchanged",
        energy_after=round(after, 6),
        changed_face_count=len(changed),
        changed_face_ratio=round(len(changed) / graph.face_count, 6),
        changed_area_ratio=round(sum(graph.areas[face] for face in changed) / total_area, 6),
        inferred_face_count=len(inferred),
        inferred_area_ratio=round(sum(graph.areas[face] for face in inferred) / total_area, 6),
        islands_removed=islands, island_faces_relabelled=island_faces, solver_changes=changes,
        thin_region_faces_restored=restored,
    )
    return {"labels": refined, "refinement": record}
