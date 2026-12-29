"""Geometry results as a body-region report holds them, for the tests of its gate."""
from __future__ import annotations

from modularcharacter.core.body_reconstruction import summarize_geometry_checks

PASSED = {"status": "candidate", "review_reasons": []}


def geometry(status: str = "candidate", *reasons: str) -> dict:
    """The combined result of all three checks, the first with this status and reasons."""
    return summarize_geometry_checks(
        geometry={"status": status, "review_reasons": list(reasons)},
        topology=PASSED, vertex_links=PASSED)
