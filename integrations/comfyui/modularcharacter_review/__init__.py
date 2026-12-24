"""ModularCharacter review panel: a ComfyUI custom node package.

A second way to look at a run of the ModularCharacter pipeline and to answer
what it asks of a person. The pipeline (Core) runs and is tested without
ComfyUI and never imports this package; this package never imports Core, and
calls its commands as a process (docs/COMFYUI_EXTENSION.md in the repository).

The block at the end is the only place that imports ComfyUI. Without ComfyUI
the package imports all the same, which is how its tests run.
"""
from __future__ import annotations

import logging

from .nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web"
__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]

ROUTES_ADDED: list[str] = []

try:
    from aiohttp import web as _web
    from server import PromptServer as _PromptServer
except ImportError:
    _web = _PromptServer = None

if _PromptServer is not None and getattr(_PromptServer, "instance", None) is not None:
    from .routes import register as _register

    ROUTES_ADDED = _register(_PromptServer.instance.routes, _web)
    logging.getLogger(__name__).info("ModularCharacter review: %d routes added under "
                                     "/modularcharacter/review", len(ROUTES_ADDED))
