from __future__ import annotations

import pytest

from modularcharacter.providers.mhr_body_prior import (
    MHR_VERTEX_UNIT_TO_METER,
    _even_sample_indices,
    _matrix4,
    _topology_digest,
    _write_ascii_ply,
)


def test_mhr_transform_requires_explicit_proper_rotation():
    identity = (
        (1.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    assert _matrix4(identity) == identity


def test_mhr_transform_rejects_wrong_shape_nonfinite_and_reflection():
    with pytest.raises(ValueError, match="4x4"):
        _matrix4(((1.0, 0.0), (0.0, 1.0)))
    with pytest.raises(ValueError, match="finite"):
        _matrix4((
            (float("nan"), 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ))
    with pytest.raises(ValueError, match="determinant"):
        _matrix4((
            (-1.0, 0.0, 0.0, 0.0),
            (0.0, 1.0, 0.0, 0.0),
            (0.0, 0.0, 1.0, 0.0),
            (0.0, 0.0, 0.0, 1.0),
        ))


def test_mhr_unit_conversion_is_centimeters_to_meters():
    assert MHR_VERTEX_UNIT_TO_METER == 0.01


def test_mhr_topology_hash_is_deterministic_and_order_sensitive():
    first = _topology_digest(((0, 1, 2), (2, 3, 0)))
    assert first == _topology_digest(((0, 1, 2), (2, 3, 0)))
    assert first != _topology_digest(((0, 2, 1), (2, 3, 0)))


def test_ascii_ply_writer_preserves_vertex_and_face_counts(tmp_path):
    path = tmp_path / "candidate.ply"
    _write_ascii_ply(path, ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                            (0.0, 1.0, 0.0)), ((0, 1, 2),))
    contents = path.read_text(encoding="ascii")
    assert "element vertex 3" in contents
    assert "element face 1" in contents
    assert "3 0 1 2" in contents



def test_mhr_fit_sampling_is_deterministic_and_bounded():
    indices = _even_sample_indices(100000, 2048)
    assert len(indices) == 2048
    assert indices[0] == 0
    assert indices[-1] == 99999
    assert indices == _even_sample_indices(100000, 2048)
    assert len(_even_sample_indices(12, 2048)) == 12

def test_mhr_ply_writer_refuses_to_overwrite_existing_file(tmp_path):
    path = tmp_path / "candidate.ply"
    path.write_text("original", encoding="ascii")
    with pytest.raises(FileExistsError):
        _write_ascii_ply(path, ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                                (0.0, 1.0, 0.0)), ((0, 1, 2),))
    assert path.read_text(encoding="ascii") == "original"
