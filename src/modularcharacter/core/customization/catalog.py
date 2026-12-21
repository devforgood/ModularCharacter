"""The shared parameter catalog. Standard library only.

The catalog names customization parameters and fixes what each one means. It
does not require any mesh structure, shape key or bone: an asset's deformation
profile says which parameters that asset supports.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

CATALOG_SCHEMA_VERSION = "1.0"
DEFAULT_CATALOG = Path(__file__).with_name("parameter-catalog.json")
GROUPS = ("face", "body")
_ID = re.compile(r"[a-z][a-z0-9_]*\Z")


def check_catalog(catalog: Any) -> list[str]:
    """Problems that make a catalog unusable; empty when it is sound."""
    if not isinstance(catalog, Mapping):
        return ["the catalog is not a JSON object"]
    problems = []
    if catalog.get("schema_version") != CATALOG_SCHEMA_VERSION:
        problems.append(f"schema_version must be {CATALOG_SCHEMA_VERSION!r}")
    for field in ("catalog_id", "version"):
        if not isinstance(catalog.get(field), str) or not catalog[field]:
            problems.append(f"{field} is missing")
    parameters = catalog.get("parameters")
    if not isinstance(parameters, list) or not parameters:
        return [*problems, "parameters is missing or empty"]
    seen = set()
    for index, parameter in enumerate(parameters):
        if not isinstance(parameter, Mapping):
            problems.append(f"parameters[{index}] is not an object")
            continue
        name = parameter.get("id")
        where = f"parameter {name!r}"
        if not isinstance(name, str) or not _ID.match(name):
            problems.append(f"parameters[{index}].id must be lower-case snake_case")
        elif name in seen:
            problems.append(f"{where} is listed twice")
        seen.add(name)
        if parameter.get("group") not in GROUPS:
            problems.append(f"{where}: group must be one of {', '.join(GROUPS)}")
        low, high = (list(parameter.get("range") or []) + [None, None])[:2]
        default = parameter.get("default")
        numbers = all(isinstance(value, (int, float)) and not isinstance(value, bool)
                      for value in (low, high, default))
        if not numbers or not low <= default <= high or low == high:
            problems.append(f"{where}: range must be [low, high] with the default inside it")
    return problems


def load_catalog(path: Path | None = None) -> dict[str, Any]:
    """Read and check a catalog; the built-in one when no path is given."""
    path = DEFAULT_CATALOG if path is None else Path(path).expanduser()
    try:
        catalog = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"Cannot read parameter catalog {path}: {error}") from error
    problems = check_catalog(catalog)
    if problems:
        raise ValueError(f"Invalid parameter catalog {path}: " + "; ".join(problems))
    return catalog


def catalog_fingerprint(catalog: Mapping[str, Any]) -> str:
    """Identity of what the catalog means: IDs, groups, ranges and defaults.

    Labels and descriptions may be reworded without changing it.
    """
    meaning = [[p["id"], p["group"], [float(v) for v in p["range"]], float(p["default"])]
               for p in sorted(catalog["parameters"], key=lambda p: p["id"])]
    payload = json.dumps([catalog["catalog_id"], catalog["version"], meaning],
                         separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
