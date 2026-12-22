"""ComfyUI workflow files: fill in what a run supplies, and say what the workflow uses.

A workflow is the JSON ComfyUI exports with "Save (API Format)": node id -> {class_type,
inputs}. The user's file is used as it is, except that string inputs holding one of
the placeholders below are replaced. Which models it loads is the user's choice.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

# Placeholder -> whether a workflow must contain it.
PLACEHOLDERS = {"{{image}}": True, "{{mask}}": True, "{{prompt}}": False,
                "{{negative_prompt}}": False, "{{seed}}": False, "{{denoise}}": False,
                "{{steps}}": False, "{{cfg}}": False}
# Inputs that name a model file, by the names ComfyUI's loader nodes give them.
MODEL_INPUTS = ("ckpt_name", "unet_name", "vae_name", "lora_name", "control_net_name",
                "clip_name", "model_name")


class WorkflowError(ValueError):
    """The workflow file cannot be used."""


def load_workflow(path: Path) -> tuple[dict, str]:
    """The workflow and the SHA-256 of its file."""
    try:
        raw = Path(path).read_bytes()
        workflow = json.loads(raw)
    except (OSError, json.JSONDecodeError) as error:
        raise WorkflowError(f"Cannot read workflow {path}: {error}") from error
    if not isinstance(workflow, dict) or not workflow or not all(
            isinstance(node, dict) and "class_type" in node and isinstance(
                node.get("inputs"), dict) for node in workflow.values()):
        raise WorkflowError(
            f"{path} is not a workflow in ComfyUI's API format (node id -> class_type, "
            "inputs). Export it with \"Save (API Format)\".")
    found = {value for node in workflow.values() for value in node["inputs"].values()
             if isinstance(value, str)}
    missing = [name for name, required in PLACEHOLDERS.items()
               if required and name not in found]
    if missing:
        raise WorkflowError(f"{path} has no input set to " + " or ".join(missing)
                            + ", so the texture and its mask cannot be given to it.")
    return workflow, hashlib.sha256(raw).hexdigest()


def fill_workflow(workflow: dict, values: dict[str, Any]) -> dict:
    """A copy of `workflow` with every placeholder input replaced by its value."""
    filled = copy.deepcopy(workflow)
    for node in filled.values():
        for key, value in node["inputs"].items():
            if isinstance(value, str) and value in PLACEHOLDERS:
                if value not in values:
                    raise WorkflowError(f"The workflow asks for {value}, which was not given.")
                node["inputs"][key] = values[value]
    return filled


def models_used(workflow: dict) -> list[dict[str, str]]:
    """Every model file the workflow names, with the node that loads it."""
    return sorted(
        ({"node": node_id, "class_type": node["class_type"], "input": key, "name": value}
         for node_id, node in workflow.items() for key, value in node["inputs"].items()
         if key in MODEL_INPUTS and isinstance(value, str)),
        key=lambda item: (item["node"], item["input"]))
