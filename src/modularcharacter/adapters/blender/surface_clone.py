"""Fill a place on a surface with the material found elsewhere on it.

NumPy only. Works on points in the world and never on neighbouring texels: generated
meshes have their UVs in thousands of pieces, and a place that is whole on the surface is
scattered over the texture. `nearest` in what follows is whatever finds, for points, the
nearest place on the clean surface (Blender's BVH tree in use, a formula in tests).
Lengths are in cubes of the grid of surface_patches.py.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy


@dataclass(frozen=True)
class CloneParameters:
    """Set on patches planted in four real characters (docs/TEXTURE_CONTAMINATION.md)."""
    edge: float = 0.15       # of the way from clean to stain: a patch this far is its edge
    aside: float = 12.0      # L*a*b*: a mixed colour lies no further from that way,
    past: float = 1.2        # nor further along it than the stain does
    edge_rounds: int = 4     # patches outwards that the soft edge of a stain is followed,
    edge_share: float = 0.5  # and at most this share of its own radius
    rim_rounds: int = 3      # patches around it that the filling has to meet
    samples: int = 200       # points inside, and as many around, that a donor is judged by
    donors: int = 150        # places tried
    reach: float = 60.0      # cubes from the region, beside twice its own size
    far: float = 2.0         # cubes between a point carried over and the surface there,
    bend: float = 0.25       # or this share of the region's radius when that is more
    covered: float = 0.9     # of the region's points that have to land on clean surface
    rim_covered: float = 0.5 # and of those around it
    turned: float = 0.5      # cosine: the surface there may lean this far away
    max_shift: float = 20.0  # L*a*b*: a donor further off in shade is another material
    max_misfit: float = 15.0 # L*a*b*: surroundings less alike than this are another place
    alike: float = 12.0      # L*a*b*: two points are of one colour
    more: float = 2.0        # times its share of the rim a colour may have inside,
    max_foreign: float = 0.05    # give or take this share, and this share of points may not
    soft: float = 1.0        # cubes: the grain of the rim that is not followed


def spread(count: int, wanted: int) -> numpy.ndarray:
    """At most `wanted` numbers below `count`, evenly spread; the same every time."""
    return numpy.unique(numpy.linspace(0, count - 1, min(count, wanted)).astype(int))


def next_to(inside: numpy.ndarray, pairs: numpy.ndarray) -> numpy.ndarray:
    """The patches that touch those of `inside` and are not among them."""
    found = numpy.zeros(len(inside), dtype=bool)
    found[pairs[inside[pairs[:, 0]], 1]] = True
    found[pairs[inside[pairs[:, 1]], 0]] = True
    return found & ~inside


def with_edge(inside: numpy.ndarray, allowed: numpy.ndarray, colours: numpy.ndarray,
              pairs: numpy.ndarray, parameters: CloneParameters) -> numpy.ndarray:
    """The region with the patches around it in which its colour is mixed with the clean
    one, and one more all round. The search leaves mixed patches out. What is of a third
    colour, such as a trim beside the stain, is not touched."""
    stain = numpy.median(colours[inside], axis=0)
    radius = (float(inside.sum()) / numpy.pi) ** 0.5       # as if it were a disc
    rounds = max(1, min(parameters.edge_rounds, int(parameters.edge_share * radius)))
    ring = inside
    for _ in range(rounds + 1):
        ring = ring | (next_to(ring, pairs) & allowed)
    beyond = next_to(ring, pairs) & allowed
    between = allowed
    if beyond.any():
        clean = numpy.median(colours[beyond], axis=0)
        way = stain - clean
        along = (colours - clean) @ way / max(float(way @ way), 1e-9)
        aside = numpy.linalg.norm(colours - clean - along[:, None] * way, axis=1)
        between = allowed & (aside <= parameters.aside) & (along <= parameters.past)
        for _ in range(rounds):
            inside = inside | (next_to(inside, pairs) & between & (along > parameters.edge))
    return inside | (next_to(inside, pairs) & between)


def turn(start: numpy.ndarray, end: numpy.ndarray) -> numpy.ndarray:
    """The smallest rotation that takes one unit vector to another."""
    axis, cosine = numpy.cross(start, end), float(start @ end)
    if cosine < -0.999:         # opposite: half a turn about anything across
        across = numpy.cross(start, numpy.eye(3)[numpy.argmin(numpy.abs(start))])
        across /= numpy.linalg.norm(across)
        return 2.0 * numpy.outer(across, across) - numpy.eye(3)
    x, y, z = axis
    skew = numpy.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return numpy.eye(3) + skew + skew @ skew / (1.0 + cosine)


def facing_of(normals: numpy.ndarray) -> numpy.ndarray:
    """The direction most of a place faces, front and back of a cloth being one."""
    facing = numpy.linalg.eigh(normals.T @ normals)[1][:, -1]
    return facing if (normals @ facing).sum() >= 0.0 else -facing


def out_of_place(filled: numpy.ndarray, rim: numpy.ndarray, parameters: CloneParameters
                 ) -> float:
    """The share of `filled` (L*a*b*) whose colour is much more common there than around it:
    a strap or a stud that the rim has less of, or nothing."""
    within, around = ((numpy.linalg.norm(filled[:, None] - some[None], axis=2)
                       <= parameters.alike).mean(axis=1) for some in (filled, rim))
    return float((within > parameters.more * around + parameters.max_foreign).mean())


@dataclass(frozen=True)
class Donor:
    """A clean place: points of the region go to `place + turn (point - center)`."""
    center: numpy.ndarray
    place: numpy.ndarray
    turn: numpy.ndarray
    far: float               # cubes: how far from its place the surface may lie
    misfit: float            # L*a*b*: what is left of the difference around the rim
    shift: float             # L*a*b*: the difference in shade that is taken away

    def carry(self, points: numpy.ndarray) -> numpy.ndarray:
        return self.place + (points - self.center) @ self.turn.T


Nearest = Callable[[numpy.ndarray], tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]]


def lands(found_normal: numpy.ndarray, distance: numpy.ndarray, clean: numpy.ndarray,
          normals: numpy.ndarray, far: float, parameters: CloneParameters) -> numpy.ndarray:
    """Which carried points lie on clean surface that leans as theirs did. Either side of
    it will do: cloth is often two layers, and a stain goes through both."""
    return (clean & (distance <= far)
            & (numpy.abs((found_normal * normals).sum(axis=1)) >= parameters.turned))


def find_donor(inside: tuple[numpy.ndarray, numpy.ndarray],
               rim: tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray],
               places: tuple[numpy.ndarray, numpy.ndarray], nearest: Nearest,
               colour_at: Callable[[numpy.ndarray], numpy.ndarray],
               parameters: CloneParameters) -> Donor | None:
    """The place whose surroundings are most like those of the region.

    `inside` has points and normals of the region, `rim` points, normals and L*a*b* of
    what lies around it, `places` points and normals of clean surface to try. `nearest`
    gives the hits, their distance, normal and whether they are clean; `colour_at` the
    L*a*b* of hits. None when no place has clean surface for all of it.
    """
    points, normals = inside
    center = points.mean(axis=0)
    facing = facing_of(normals)
    far = max(parameters.far, parameters.bend * float(
        numpy.linalg.norm(points - center, axis=1).max()))
    everything = numpy.concatenate([points, rim[0]])
    all_normals = numpy.concatenate([normals, rim[1]])
    # What is tried lies on the surface; the middle of a bent region lies beside it.
    on_surface = points[numpy.linalg.norm(points - center, axis=1).argmin()]
    lift = float((center - on_surface) @ facing)
    best = None
    for place, normal in zip(*places, strict=True):
        rotation = turn(facing, normal)
        carried = place + lift * normal + (everything - center) @ rotation.T
        hits, distance, found, clean = nearest(carried)
        good = lands(found, distance, clean, all_normals @ rotation.T, far, parameters)
        seen = good[len(points):]
        if good[:len(points)].mean() < parameters.covered or seen.sum() < 8 \
                or seen.mean() < parameters.rim_covered:
            continue
        apart = rim[2][seen] - colour_at(hits[len(points):][seen])
        shade = numpy.median(apart, axis=0)
        misfit = float(numpy.linalg.norm(apart - shade, axis=1).mean())
        shift = float(numpy.linalg.norm(shade))
        if shift > parameters.max_shift or misfit > parameters.max_misfit:
            continue
        filled = colour_at(hits[:len(points)][good[:len(points)]]) + shade
        if out_of_place(filled, rim[2], parameters) > parameters.max_foreign:
            continue
        # A shade can be taken away, a pattern that does not go on cannot.
        if best is None or misfit + 0.3 * shift < best.misfit + 0.3 * best.shift:
            best = Donor(center, place + lift * normal, rotation, far, misfit, shift)
    return best


def spread_from_rim(points: numpy.ndarray, rim: numpy.ndarray, values: numpy.ndarray,
                    soft: float) -> numpy.ndarray:
    """For each point the values at the rim, the near ones counting most: what has to be
    added inside so that nothing jumps at the edge."""
    found = numpy.empty((len(points), values.shape[1]))
    for start in range(0, len(points), 4096):
        part = points[start:start + 4096]
        away = ((part[:, None] - rim[None]) ** 2).sum(axis=2)
        weight = 1.0 / (away + soft ** 2) ** 1.5
        found[start:start + 4096] = weight @ values / weight.sum(axis=1, keepdims=True)
    return found
