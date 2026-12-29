"""The repaint measures outside Blender (see repaint_measure_cases.py)."""
from __future__ import annotations

import pytest
from repaint_measure_cases import CASES


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.__name__)
def test_repaint_measure(case) -> None:
    case()
