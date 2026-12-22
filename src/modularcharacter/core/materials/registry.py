"""Which model files an image model workflow may load, and on whose word.

A model that is not in the registry, or not approved in it, is refused: a license nobody
looked at is not a license. `status` is `approved` (with who and when), `pending` or
`disallowed`. Approving is the project owner's decision, made in the file.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path

STATUSES = ("approved", "pending", "disallowed")
FIELDS = ("id", "file_name", "sha256", "source", "revision", "license", "license_url",
          "permitted_use", "redistribution", "status", "approved_by", "approved_on")


class RegistryError(ValueError):
    """The registry cannot be used, or does not allow a model."""


def load_registry(path: Path) -> dict[str, dict]:
    """The registry's entries by file name."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        entries = data["models"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise RegistryError(f"Cannot read the model registry {path}: {error}") from error
    found = {}
    for entry in entries:
        missing = [field for field in FIELDS if field not in entry]
        if missing:
            raise RegistryError(f"{entry.get('id', 'a model')} lacks {', '.join(missing)}.")
        if entry["status"] not in STATUSES:
            raise RegistryError(f"{entry['id']}: unknown status {entry['status']!r}.")
        if entry["status"] == "approved" and not (entry["approved_by"] and entry["approved_on"]):
            raise RegistryError(f"{entry['id']} is approved without who and when.")
        found[entry["file_name"]] = entry
    return found


def check_models(used: Iterable[Mapping], registry: Mapping[str, Mapping],
                 hashes: Mapping[str, str | None], *, allow_pending: bool = False) -> list[dict]:
    """What the registry says of every model file a workflow loads. Raises RegistryError
    for one that is unknown, disallowed, pending (unless allowed for a trial), or whose
    file is not the one registered. `hashes`: SHA-256 by name, None when the file could
    not be read; then the entry says `file_verified: false`."""
    found = []
    for name in sorted({entry["name"] for entry in used}):
        base = name.replace("\\", "/").rsplit("/", 1)[-1]
        entry = registry.get(base)
        if entry is None:
            raise RegistryError(f"{name} is not in the model registry: its license is unknown.")
        if entry["status"] == "disallowed":
            raise RegistryError(f"{entry['id']} is disallowed in the model registry.")
        if entry["status"] == "pending" and not allow_pending:
            raise RegistryError(
                f"{entry['id']} ({entry['license']}) is not approved yet. Its owner approves it "
                "in the model registry; --allow-unapproved-model runs it for a trial.")
        known = hashes.get(name)
        if known is not None and known != entry["sha256"]:
            raise RegistryError(f"{name} is not the registered file: SHA-256 {known}.")
        found.append({key: entry[key] for key in (
            "id", "file_name", "sha256", "revision", "license", "license_url", "status")}
            | {"file_verified": known is not None})
    return found
