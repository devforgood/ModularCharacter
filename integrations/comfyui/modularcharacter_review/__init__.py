"""ModularCharacter review panel: a ComfyUI custom node package.

A second way to look at a run of the ModularCharacter pipeline and to answer
what it asks of a person. The pipeline (Core) runs and is tested without
ComfyUI and never imports this package; this package never imports Core, and
calls its commands as a process (docs/COMFYUI_EXTENSION.md in the repository).

The two blocks at the end are the only place that imports ComfyUI: one adds
the routes, one gives the nodes ComfyUI's way to stop and to show progress.
Without ComfyUI the package imports all the same, which is how its tests run.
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

try:
    import comfy.model_management as _management
    import comfy.utils as _utils
except ImportError:
    _management = _utils = None

if _management is not None:
    from . import nodes as _nodes
    from .pipeline import Host as _Host

    class _ComfyHost(_Host):
        """ComfyUI's interruption and progress, for the nodes that wait for Core.
        Nothing of ComfyUI's models or devices is touched: one flag is read, and
        one message of progress is sent."""

        def interrupted(self) -> bool:
            return bool(_management.processing_interrupted())

        def raise_interrupted(self) -> None:
            _management.throw_exception_if_processing_interrupted()

        def progress(self, done: int, total: int) -> None:
            _utils.ProgressBar(total).update_absolute(done, total)

    _nodes.HOST = _ComfyHost()
