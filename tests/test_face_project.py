"""Carrying a change from a picture of a mesh to its texture."""
from __future__ import annotations

import pytest

from modularcharacter.core.face_repair.plan import judge_applied

numpy = pytest.importorskip("numpy")

from modularcharacter.adapters.blender.face_project import (  # noqa: E402
    PADDING, Camera, carry, enlarged,
)

SIZE = 64
FRONT = Camera(numpy.zeros(3), numpy.array([1.0, 0, 0]), numpy.array([0, 0, 1.0]),
               numpy.array([0, -1.0, 0]), 1.0, SIZE)
# A square facing the camera, as two triangles, unwrapped as it is seen.
SQUARE = numpy.array([[[-0.4, 0, -0.4], [0.4, 0, -0.4], [0.4, 0, 0.4]],
                      [[-0.4, 0, -0.4], [0.4, 0, 0.4], [-0.4, 0, 0.4]]])
UV = (SQUARE[:, :, [0, 2]] + 0.5) * SIZE
CHANGE = numpy.zeros((SIZE, SIZE, 3))
CHANGE[20:40, 24:44] = (0.2, -0.1, 0.05)
NEAR = numpy.zeros((SIZE, SIZE))          # what the square itself has as depth


def carried(corners=SQUARE, uv=UV, everyone=None, change=CHANGE, depth=NEAR, shape=(SIZE, SIZE)):
    return carry(change, depth, FRONT, corners, uv, uv if everyone is None else everyone, shape)


def test_a_change_arrives_where_it_was_made_and_nowhere_else() -> None:
    found = carried()
    changed = found["reached"] | found["padded"]         # the diagonal lies in no triangle
    assert found["pixels_per_texel"] == 1.0 and not found["shared"].any()
    assert changed[20:40, 24:44].all() and numpy.allclose(found["add"][20:40, 24:44],
                                                         CHANGE[20:40, 24:44], atol=1e-6)
    assert not changed[:19].any() and not changed[:, 45:].any()
    assert (found["add"][~changed] == 0.0).all()
    # Unwrapped a tile further, as some assets are, it is the same texels.
    moved = carried(uv=UV + (SIZE, -2 * SIZE))["add"]
    assert numpy.abs(moved - found["add"])[21:39, 25:43].max() < 1e-3


def test_a_mirrored_and_turned_unwrap_is_followed() -> None:
    turned = numpy.stack([SIZE - UV[:, :, 1], UV[:, :, 0]], axis=2)
    found = carried(uv=turned[:, ::-1], corners=SQUARE[:, ::-1])
    rows, columns = numpy.nonzero(found["reached"])
    assert 24 <= rows.min() and rows.max() < 44
    assert SIZE - 40 <= columns.min() and columns.max() < SIZE - 20


def test_what_the_camera_does_not_see_keeps_its_colour() -> None:
    hidden = NEAR.copy()
    hidden[:, :34] = 0.3                                 # hair in front of the left part
    found = carried(depth=hidden)
    rows, columns = numpy.nonzero(found["reached"])
    assert columns.min() >= 34
    edge_on = SQUARE.copy()
    edge_on[:, :, 1] = edge_on[:, :, 0] * 20             # turned almost along the view
    lean = numpy.zeros((SIZE, SIZE)) - (numpy.arange(SIZE) + 0.5 - SIZE / 2) / SIZE * -20
    assert not carried(corners=edge_on, depth=-lean)["reached"].any()


def test_texels_another_place_shows_too_are_counted() -> None:
    found = carried(everyone=numpy.concatenate([UV, UV[:, ::-1] + 0.0]))
    assert found["shared"].sum() > 0.95 * found["reached"].sum()
    beside = UV + (30.0, 0.0)
    part = carried(everyone=numpy.concatenate([UV, beside]))["shared"]
    assert 0 < part.sum() < found["reached"].sum()


def test_a_change_at_an_islands_edge_is_padded_but_not_over_its_neighbour() -> None:
    change = numpy.zeros((SIZE, SIZE, 3))
    change[:] = 0.1
    found = carried(change=change)
    assert found["padded"][30, 58 + 1] and not found["padded"][30, 58 + PADDING + 1]
    assert found["add"][30, 59, 0] == pytest.approx(0.1)
    neighbour = numpy.array([[[58.5, 0.0], [64.0, 0.0], [58.5, 64.0]]])
    beside = carried(change=change, everyone=numpy.concatenate([UV, neighbour]))
    assert not beside["padded"][20, 59]


def test_a_coarse_texture_takes_the_mean_of_what_it_covers() -> None:
    fine = numpy.zeros((SIZE, SIZE, 3))
    fine[8:56, 8:56] = numpy.where(numpy.indices((48, 48)).sum(axis=0) % 2, 0.3, -0.1)[..., None]
    found = carried(change=fine, uv=UV / 8, shape=(8, 8))
    assert found["pixels_per_texel"] == 8.0
    assert numpy.abs(found["add"][2:6, 2:6] - 0.1).max() < 0.03


def test_enlarging_keeps_a_texture_where_it_is() -> None:
    texture = numpy.repeat(numpy.linspace(0, 1, 16)[None, :, None], 8, axis=0)
    large = enlarged(texture.repeat(3, axis=2), 2)
    assert large.shape == (16, 32, 3)
    assert large[5, 10:20, 0] == pytest.approx(((numpy.arange(10, 20) + 0.5) / 2 - 0.5) / 15)


def test_a_copy_that_does_not_show_the_painting_is_reviewed() -> None:
    good = {"shown_share": 0.95, "beside": 0.1, "fine_painted": 2.0, "fine_shown": 1.5}
    assert judge_applied(good) == []
    assert judge_applied({**good, "shown_share": 0.5}) == ["painting_not_shown"]
    assert judge_applied({**good, "fine_shown": 0.5}) == ["detail_lost_in_texture"]
    assert judge_applied({**good, "beside": 3.0}) == ["changed_beside_the_painting"]
