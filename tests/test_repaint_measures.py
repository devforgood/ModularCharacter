"""The repaint measures, where numpy is installed (see repaint_measure_cases.py)."""
from __future__ import annotations

import pytest

pytest.importorskip("numpy")

from repaint_measure_cases import CASES  # noqa: E402


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.__name__)
def test_repaint_measure(case) -> None:
    case()
