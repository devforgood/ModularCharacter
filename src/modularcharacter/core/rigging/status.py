"""Asset-level rig class from per-part rig state (docs/POSE_NORMALIZATION.md section 2)."""
from __future__ import annotations

from collections.abc import Iterable

RIG_CLASSES = ("rigged", "unrigged", "partial", "invalid", "unknown")


def part_rig_class(status: str, weight_status: str | None) -> str:
    """Class one mesh counts as, from its part record's rig.status and rig.weight_status."""
    if status == "skinned":
        return "rigged" if weight_status == "valid" else "partial"
    if status == "rigid_attached":
        return "rigged"  # it follows the bone it is parented to
    if status in ("unrigged", "invalid"):
        return status
    return "unknown"


def asset_rig_class(part_classes: Iterable[str]) -> str:
    """Class of a whole asset from the classes of its meshes.

    One invalid mesh makes the asset invalid and one unknown mesh makes it
    unknown, because either stops automated pose normalization.
    """
    classes = set(part_classes)
    if not classes:
        return "unknown"
    if "invalid" in classes:
        return "invalid"
    if "unknown" in classes:
        return "unknown"
    if classes == {"rigged"}:
        return "rigged"
    if classes == {"unrigged"}:
        return "unrigged"
    return "partial"
