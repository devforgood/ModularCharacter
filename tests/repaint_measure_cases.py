"""Cases for the repaint measures. They need numpy, which the project's own
environment does not have and Blender's Python does: `test_repaint_measures.py`
runs them where numpy is installed, `test_blender_material.py` inside Blender."""
from __future__ import annotations

import numpy

from modularcharacter.adapters.blender.repaint_measures import (
    detailed_tiles, new_lines, repeated_motifs, seam_differences, sideways_normals, thin_lines, tile_detail,
    uv_overlap,
)


def picture(luma: numpy.ndarray) -> numpy.ndarray:
    return numpy.repeat((luma / 255.0)[..., None], 4, axis=2)


def grain(size: int = 128, strength: float = 12.0) -> numpy.ndarray:
    return numpy.clip(numpy.random.default_rng(3).normal(128.0, strength, (size, size)), 0, 255)


def case_a_smeared_tile_is_a_candidate_even_when_the_mask_only_touches_it() -> None:
    before = grain()
    after = before.copy()
    after[64:96, 32:64] = 128.0          # one tile painted flat
    mask = numpy.zeros((128, 128))
    mask[64:74, 32:64] = 1.0             # the mask covers less than half of that tile
    mask[0:32, 0:32] = 1.0               # and all of one that was left alone
    found = tile_detail(picture(before), picture(after), mask)
    assert found["tiles_measured"] == 2 and found["partly_masked_tiles"] == 1
    assert found["loss_candidates"] == 1
    [worst] = found["worst"]
    # Rows are counted from the bottom in the array and from the top in the report.
    assert (worst["x"], worst["y"]) == (32, 128 - 96)
    assert worst["after"] < 0.5 * worst["before"] and worst["mask_coverage"] < 0.5
    # A flat texture has no detail to lose, whatever is painted over it.
    flat = picture(numpy.full((128, 128), 90.0))
    assert tile_detail(flat, flat, mask)["loss_candidates"] == 0
    assert tile_detail(flat, flat, numpy.zeros((128, 128)))["tiles_measured"] == 0


def case_tiles_with_detail_are_found_before_a_repaint() -> None:
    values = numpy.full((96, 96), 100.0)
    values[32:64, 0:32] = grain(32, 30.0)
    texels = detailed_tiles(picture(values), 5.0)
    assert texels[32:64, 0:32].all() and int(texels.sum()) == 32 * 32


def case_a_thin_line_is_found_and_the_edge_of_an_area_is_not() -> None:
    values = numpy.full((64, 64), 100.0)
    values[20, 10:40] = 160.0            # a bright line, one texel wide, along a row
    values[30:60, 50:52] = 40.0          # a dark line, two texels wide, along a column
    values[5, 10:20] = 160.0             # too short to be a line
    values[40:64, 0:20] = 160.0          # an area: its edge differs from one side only
    lines = thin_lines(picture(values))
    assert lines[20, 10:40].all() and lines[30:60, 50:52].all()
    assert int(lines.sum()) == 30 + 60



def case_thin_diagonal_lines_are_found_without_wrapping_image_edges() -> None:
    values = numpy.full((64, 64), 100.0)
    indices = numpy.arange(10, 50)
    values[indices, indices] = 160.0
    reverse = numpy.arange(10, 50)
    values[reverse, 63 - reverse] = 40.0
    found = thin_lines(picture(values))
    assert found[indices, indices].all()
    assert found[reverse, 63 - reverse].all()
    assert int(found.sum()) == 80
    # A bright stripe touching only one image boundary is not a two-sided line.
    edge = numpy.full((64, 64), 100.0)
    edge[:, 0] = 200.0
    assert not thin_lines(picture(edge)).any()


def case_only_lines_the_repaint_drew_inside_the_mask_count() -> None:
    before = numpy.full((64, 64), 100.0)
    before[20, 10:40] = 160.0
    after = before.copy()
    after[21, 10:40], after[20, 10:40] = 160.0, 100.0     # the old line, moved by a texel
    after[45, 0:64] = 30.0                                # a new one
    mask = numpy.zeros((64, 64))
    mask[:, 0:32] = 1.0
    found = new_lines(picture(before), picture(after), mask)
    assert found["new_line_texels"] == 32 and found["line_texels_before"] == 22
    assert found["worst"][0] == {"x": 0, "y": 0, "texels": 32}
    assert new_lines(picture(before), picture(before), mask)["new_line_texels"] == 0



def case_repainted_periodic_motif_is_reported_but_original_is_not() -> None:
    rng = numpy.random.default_rng(19)
    before = rng.uniform(0.0, 255.0, (64, 64))
    pattern = rng.uniform(0.0, 255.0, (8, 8))
    after = numpy.tile(pattern, (8, 8))
    mask = numpy.ones((64, 64))
    found = repeated_motifs(picture(before), picture(after), mask)
    assert found["tiles_measured"] == 4
    assert found["repeated_tiles"] == 4
    period = found["worst"][0]["period"]
    assert 2 <= max(abs(period[0]), abs(period[1])) <= 16
    assert repeated_motifs(picture(after), picture(after), mask)["repeated_tiles"] == 0


def case_noise_painted_flat_or_smooth_is_not_a_repeated_motif() -> None:
    rng = numpy.random.default_rng(23)
    before = picture(rng.uniform(0.0, 255.0, (64, 64)))
    mask = numpy.ones((64, 64))
    slope = numpy.tile(numpy.linspace(60.0, 190.0, 64), (64, 1))
    for after in (numpy.full((64, 64), 128.0),                    # one colour
                  rng.normal(128.0, 3.0, (64, 64)),               # and with faint noise
                  slope, slope.T):                                # one colour into another
        assert repeated_motifs(before, picture(after), mask)["repeated_tiles"] == 0
    # Stripes repeat across themselves, whatever is alike along them.
    stripes = numpy.tile(numpy.repeat([90.0, 160.0], 3), (64, 11))[:, :64]
    found = repeated_motifs(before, picture(stripes), mask)
    assert found["repeated_tiles"] == 4 and found["worst"][0]["period"][1] != 0


def case_uniform_or_unmasked_texture_is_not_a_repeated_motif() -> None:
    flat = picture(numpy.full((64, 64), 100.0))
    assert repeated_motifs(flat, flat, numpy.ones((64, 64)))["repeated_tiles"] == 0
    assert repeated_motifs(flat, flat, numpy.zeros((64, 64)))["tiles_measured"] == 0


def case_a_seam_whose_sides_were_painted_apart_is_listed() -> None:
    before = picture(numpy.full((40, 40), 100.0))
    after = before.copy()
    after[0:20, 0:20, :3] = 200.0 / 255.0
    pairs = [[[0.25, 0.25], [0.75, 0.25]],        # one side repainted, the other not
             [[0.75, 0.75], [0.75, 0.25]]]        # neither
    found = seam_differences(before, after, pairs)
    assert found["seam_edges"] == 2 and found["edges_grown"] == 1
    assert found["before"]["max"] == 0.0 and round(found["after"]["max"]) == 100
    [worst] = found["worst"]
    assert worst["sides"] == [{"x": 10, "y": 29}, {"x": 30, "y": 29}]
    assert seam_differences(before, after, [])["seam_edges"] == 0


def case_islands_laid_over_each_other_share_texels() -> None:
    square = [[(0.0, 0.0), (0.5, 0.0), (0.5, 0.5)], [(0.0, 0.0), (0.5, 0.5), (0.0, 0.5)]]
    apart = uv_overlap(square, 64, 64)
    assert apart["covered_texels"] == 32 * 32 and apart["texels_used_twice"] == 0
    mirrored = [[(0.5, 0.0), (0.0, 0.0), (0.0, 0.5)], [(0.5, 0.0), (0.0, 0.5), (0.5, 0.5)]]
    both = uv_overlap(square + mirrored, 64, 64)
    assert both["overlap_ratio"] == 1.0
    outside = uv_overlap([[(1.5, 0.0), (2.0, 0.0), (2.0, 0.5)]], 64, 64)
    assert outside["covered_texels"] == 0 and outside["overlap_ratio"] is None


def case_normals_that_point_sideways_are_counted() -> None:
    normals = numpy.zeros((10, 10, 4))
    normals[...] = (0.5, 0.5, 1.0, 1.0)           # straight out
    normals[0, 0:3] = (1.0, 0.5, 0.6, 1.0)        # x = 1, z = 0.2
    found = sideways_normals(normals)
    assert found == {"texels": 100, "sideways_texels": 3, "sideways_ratio": 0.03}


CASES = [value for name, value in sorted(globals().items()) if name.startswith("case_")]

if __name__ == "__main__":     # inside Blender: every case, and the name of one that fails
    for case in CASES:
        case()
    print(f"REPAINT MEASURE CASES PASSED: {len(CASES)}")
