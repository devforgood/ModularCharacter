"""The words a person reads, from one file: `web/texts.ko.json`.

The panel loads the same file in the browser, so there is one place to
translate. Korean is the default the project chose for what a user reads.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

TEXTS_FILE = Path(__file__).resolve().parent / "web" / "texts.ko.json"


@lru_cache(maxsize=1)
def texts() -> dict[str, Any]:
    return json.loads(TEXTS_FILE.read_text(encoding="utf-8"))


def text(section: str, key: str, **values: Any) -> str:
    """One sentence with its values put in. A key that is missing gives the key,
    so that a gap in a translation shows and breaks nothing."""
    template = texts().get(section, {}).get(key)
    if not isinstance(template, str):
        return f"{section}.{key}"
    for name, value in values.items():
        template = template.replace("{" + name + "}", str(value))
    return template
