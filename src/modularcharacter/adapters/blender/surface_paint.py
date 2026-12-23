"""A close-up of a place on a surface, straight on, for an image model to paint in, and the
way back from the painting to the surface.

NumPy only. The picture is worked out from the texture, not rendered: it holds the numbers
of the texture, and only what lies near the place, so that no arm in front hides it.
Lengths are in cubes of the grid of surface_patches.py; pictures have their rows from the
bottom.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy

from modularcharacter.adapters.blender.face_project import Camera, cells
from modularcharacter.adapters.blender.surface_clone import facing_of

OFF_GRID = (0.00137, 0.00071)     # pixels


@dataclass(frozen=True)
class PaintParameters:
    context: float = 1.6     # of the picture's width beyond the place, in times its own
    least: float = 24.0      # cubes: the narrowest picture
    behind: float = 1.0      # of its radius, and `far`: what lies further off is not drawn
    far: float = 2.0         # cubes behind what the picture shows that still get its colour,
    bend: float = 0.25       # or this share of the radius: the other layer of a cloth
    turned: float = 0.3      # cosine: what leans further is seen too much from the side
    covered: float = 0.85    # of the place that the picture has to show


@dataclass(frozen=True)
class Closeup:
    camera: Camera
    depth: numpy.ndarray     # nearness of what each pixel shows, -inf for nothing
    triangle: numpy.ndarray  # and its triangle, -1 for none
    shares: numpy.ndarray    # and the weights of its corners
    far: float
    turned: float

    def points(self) -> numpy.ndarray:
        """Where each pixel that shows something lies (in the order of `triangle >= 0`)."""
        rows, columns = numpy.nonzero(self.triangle >= 0)
        camera = self.camera
        across, along = (((values + 0.5) / camera.size - 0.5) * camera.width
                         for values in (columns, rows))
        return (camera.center + across[:, None] * camera.right + along[:, None] * camera.up
                + self.depth[rows, columns][:, None] * camera.toward)

    def find(self, points: numpy.ndarray, normals: numpy.ndarray | None = None
             ) -> tuple[numpy.ndarray, numpy.ndarray, numpy.ndarray]:
        """Pixel column and row of places on the surface, and whether the picture shows
        them, or a layer right in front of them, well enough."""
        x, y, near = self.camera.place(points)
        size = self.camera.size
        good = (x >= 0) & (x < size) & (y >= 0) & (y < size)
        front = self.depth[numpy.clip(y, 0, size - 1).astype(int),
                           numpy.clip(x, 0, size - 1).astype(int)]
        good &= numpy.abs(front - near) <= self.far
        if normals is not None:
            good &= numpy.abs(normals @ self.camera.toward) >= self.turned
        return x, y, good


def look_at(points: numpy.ndarray, normals: numpy.ndarray, size: int,
            parameters: PaintParameters) -> tuple[Camera, float]:
    """The view straight on a place given by points spread over it, and its radius."""
    toward = facing_of(normals)
    center = points.mean(axis=0)
    helper = numpy.array([0.0, 0.0, 1.0]) if abs(toward[2]) < 0.9 else numpy.array([0.0, 1.0, 0.0])
    right = numpy.cross(helper, toward)
    right /= numpy.linalg.norm(right)
    radius = float(numpy.linalg.norm(points - center, axis=1).max())
    width = max(parameters.least, 2.0 * radius * (1.0 + parameters.context))
    return Camera(center, right, numpy.cross(toward, right), toward, width, size), radius


def draw_near(camera: Camera, radius: float, corners: numpy.ndarray, own: numpy.ndarray,
              parameters: PaintParameters) -> Closeup:
    """What the camera sees of the triangles (N x 3 x 3) near the place it looks at. Those
    of the place's `own` surface hide the others: a strap in front of it does not cover it."""
    size = camera.size
    depth = numpy.full((size, size), -numpy.inf)
    triangle = numpy.full((size, size), -1)
    shares = numpy.zeros((size, size, 3))
    far = max(parameters.far, parameters.bend * radius)
    x, y, near = (values.reshape(-1, 3) for values in camera.place(corners.reshape(-1, 3)))
    # A pixel exactly on the line between two triangles would be in neither.
    x, y = x + OFF_GRID[0], y + OFF_GRID[1]
    slab = parameters.behind * radius + far
    in_frame = ((x.max(axis=1) > 0) & (x.min(axis=1) < size) & (y.max(axis=1) > 0)
                & (y.min(axis=1) < size) & (near.max(axis=1) > -slab)
                & (near.min(axis=1) < slab))
    taken = numpy.zeros((size, size), dtype=bool)
    order = [*numpy.nonzero(in_frame & own)[0], None, *numpy.nonzero(in_frame & ~own)[0]]
    for index in order:
        if index is None:
            taken = triangle >= 0
            continue
        # `cells` wraps round, as textures do; a triangle across the edge is cut off here.
        found = cells(numpy.stack([x[index], y[index]], axis=1) + size, 3 * size, 3 * size)
        if found is None:
            continue
        rows, columns, share = found[0] - size, found[1] - size, found[2]
        inside = (rows >= 0) & (rows < size) & (columns >= 0) & (columns < size)
        rows, columns, share = rows[inside], columns[inside], share[inside]
        here = share @ near[index]
        front = ((here > depth[rows, columns]) & (numpy.abs(here) <= slab)
                 & ~taken[rows, columns])
        rows, columns = rows[front], columns[front]
        depth[rows, columns], triangle[rows, columns] = here[front], index
        shares[rows, columns] = share[front]
    return Closeup(camera, depth, triangle, shares, far, parameters.turned)


def prefilled(closeup: Closeup, colours: numpy.ndarray, dirty: numpy.ndarray,
              shade: Callable[[numpy.ndarray], numpy.ndarray], empty: numpy.ndarray
              ) -> numpy.ndarray:
    """The picture without the stain. `colours` and `dirty` are for the pixels that show
    something; dirty ones get the `shade` of their place, those that show nothing `empty`,
    so that the model finds neither the stain nor an outline to continue."""
    picture = numpy.empty((*closeup.triangle.shape, 3))
    picture[:] = empty
    colours = colours.copy()
    if dirty.any():
        colours[dirty] = shade(closeup.points()[dirty])
    known = numpy.isfinite(colours).all(axis=1)
    colours[~known] = empty
    picture[closeup.triangle >= 0] = colours
    return numpy.clip(picture, 0.0, 1.0)
