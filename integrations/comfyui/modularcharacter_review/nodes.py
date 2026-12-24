"""The one node of this package: a gate that passes a run on only when every
review request of it is approved.

It approves nothing and starts nothing. It asks Core through the adapter, as the
panel does, and fails the workflow with a sentence that says what is open. A run
folder outside the output roots of the settings is refused like any other.
"""
from __future__ import annotations

from typing import Any

from . import service
from .settings import Settings, load
from .texts import text


class ReviewGateClosed(Exception):
    """The run may not be passed on."""


def check_run(run_folder: Any, settings: Settings | None = None,
              runner: service.Runner = service.run_core) -> str:
    """The folder of the run when it may be passed on; `ReviewGateClosed` when
    not, or when that cannot be found out. Not finding out never passes."""
    settings = load() if settings is None else settings
    try:
        run_dir, listing, open_requests = service.gate(settings, run_folder, runner)
    except service.Problem as problem:
        raise ReviewGateClosed(text("node", "problem", reason=problem.reason,
                                    message=str(problem))) from problem
    if service.gate_passes(listing, open_requests):
        return str(run_dir)
    lines = [text("node", "closed", run_id=listing.get("run_id"),
                  state=text("state", str(listing.get("state"))))]
    if open_requests:
        named = ", ".join(
            f"{request.get('check') or request.get('subject')} "
            f"[{text('state', str(request.get('state')))}] {request.get('request_id')}"
            for request in open_requests)
        lines.append(text("node", "open_requests", count=len(open_requests), requests=named))
    lines.append(text("node", "how"))
    raise ReviewGateClosed("\n".join(lines))


class ModularCharacterReviewGate:
    """ComfyUI node: `run_folder` in, the same folder out, or an error."""

    CATEGORY = "ModularCharacter"
    FUNCTION = "check"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("run_folder",)
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"run_folder": ("STRING", {"default": "", "multiline": False})}}

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        # The answer is in files that change without the input changing, so the
        # node is asked every time and never answered from ComfyUI's cache.
        return float("NaN")

    def check(self, run_folder: str) -> tuple[str]:
        return (check_run(run_folder),)


NODE_CLASS_MAPPINGS = {"ModularCharacterReviewGate": ModularCharacterReviewGate}
NODE_DISPLAY_NAME_MAPPINGS = {"ModularCharacterReviewGate": text("node", "display_name")}
