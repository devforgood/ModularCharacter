"""What an animation action moves, from the paths of its curves. Standard library only."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

# Keys nearer to each other than this are the same: files store them rounded.
SAME_KEY = 1e-6
_NAME = r'\["((?:[^"\\]|\\.)*)"\]'
_BONE = re.compile(r"^pose\.bones" + _NAME + r"(.*)$")
_SHAPE_KEY = re.compile(r"^key_blocks" + _NAME + r"\.value$")
_OBJECT = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale",
           "delta_location", "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale")


def _unescaped(name: str) -> str:
    return re.sub(r"\\(.)", r"\1", name)


def animated(curves: Iterable[tuple[str, float, float]]) -> dict[str, Any]:
    """The bones, shape keys and other properties that `curves` animate. A curve is its
    path and the least and greatest value of its keys. `keys_differ` tells what the
    action changes from what it only holds: exporters write keys for every bone."""
    bones: dict[str, dict[str, bool]] = {}
    shape_keys: dict[str, bool] = {}
    transforms: dict[str, bool] = {}
    others: dict[str, bool] = {}
    for path, low, high in curves:
        differ = high - low > SAME_KEY
        if match := _BONE.match(path):
            into, key = bones.setdefault(_unescaped(match[1]), {}), match[2].lstrip(".")
        elif match := _SHAPE_KEY.match(path):
            into, key = shape_keys, _unescaped(match[1])
        else:
            into, key = (transforms if path in _OBJECT else others), path
        into[key] = into.get(key, False) or differ

    def listed(found: dict[str, bool], label: str) -> list[dict[str, Any]]:
        return [{label: key, "keys_differ": differ} for key, differ in sorted(found.items())]

    return {
        "bones": [{"name": name, "channels": sorted(channels),
                   "keys_differ": any(channels.values())}
                  for name, channels in sorted(bones.items())],
        "shape_keys": listed(shape_keys, "name"),
        "object_transforms": listed(transforms, "channel"),
        "other_properties": listed(others, "path"),
    }
