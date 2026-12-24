"""SAM 2 run locally, in a Python environment of its own, to draw the masks.

Neither PyTorch nor SAM 2 nor a checkpoint is a dependency of this package. The
model runs in `scripts/sam2_masks.py`, started with the Python of an environment
that has them; this module checks what goes in and what comes out. SAM 2 is told
where to look by points and boxes per view, by faces someone has labelled, or by
words that a local Grounding DINO model (in the same environment, also optional)
turns into boxes.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from modularcharacter.adapters.process_log import write_log
from modularcharacter.core.segmentation.labels import SEMANTIC_LABELS

ADAPTER = "sam2"
PYTHON_VARIABLE = "SAM2_PYTHON"
CHECKPOINT_VARIABLE = "SAM2_CHECKPOINT"
DEVICES = ("auto", "cuda", "cpu")
MASK_DIR = "masks"
GROUNDING_ADAPTER = "grounding_dino"
GROUNDING_VARIABLE = "GROUNDING_DINO_MODEL"
HAIR_VARIABLE = "CLIPSEG_MODEL"
GROUNDING_THRESHOLD = 0.35      # score a box needs; uncalibrated
MAX_FIGURE_FRACTION = 0.8       # a box over this much of the figure's box names no part
PHRASE = re.compile(r"[a-z0-9]+(?: [a-z0-9]+)*")
# Checkpoint file name without extension -> the model configuration SAM 2 ships for it.
CONFIGS = {
    "sam2.1_hiera_tiny": "configs/sam2.1/sam2.1_hiera_t.yaml",
    "sam2.1_hiera_small": "configs/sam2.1/sam2.1_hiera_s.yaml",
    "sam2.1_hiera_base_plus": "configs/sam2.1/sam2.1_hiera_b+.yaml",
    "sam2.1_hiera_large": "configs/sam2.1/sam2.1_hiera_l.yaml",
    "sam2_hiera_tiny": "configs/sam2/sam2_hiera_t.yaml",
    "sam2_hiera_small": "configs/sam2/sam2_hiera_s.yaml",
    "sam2_hiera_base_plus": "configs/sam2/sam2_hiera_b+.yaml",
    "sam2_hiera_large": "configs/sam2/sam2_hiera_l.yaml",
}


class Sam2Error(ValueError):
    """SAM 2 cannot be run as asked, or did not give what was asked for."""


def find_file(given: Path | None, variable: str, what: str, option: str) -> Path:
    """A file named by an option or, failing that, by an environment variable."""
    chosen = given or (Path(os.environ[variable]) if os.environ.get(variable) else None)
    if chosen is None:
        raise Sam2Error(f"SAM 2 needs {what}: give {option} or set {variable}.")
    chosen = chosen.expanduser().resolve()
    if not chosen.is_file():
        raise Sam2Error(f"{what[0].upper() + what[1:]} not found: {chosen}")
    return chosen


def config_for(checkpoint: Path, given: str | None) -> str:
    if given:
        return given
    if checkpoint.stem not in CONFIGS:
        raise Sam2Error(f"No model configuration is known for {checkpoint.name}; "
                        "give it with --sam2-config.")
    return CONFIGS[checkpoint.stem]


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_prompts(data: Any, views: Sequence[str], size: int) -> dict[str, list[dict]]:
    """Check prompts given per view.

    `{"<view>": [{"label": "clothing", "points": [[x, y, 1], [x, y, 0]],
    "box": [x0, y0, x1, y1]}]}` in pixels of the render from its top left corner;
    the third number of a point is 1 for "this is it" and 0 for "this is not".
    A prompt needs a point of the first kind or a box.
    """
    if not isinstance(data, dict) or not data:
        raise Sam2Error("The prompts must be an object of views, each with a list of prompts.")
    unknown = sorted(set(data) - set(views))
    if unknown:
        raise Sam2Error(f"Prompts for views that are not rendered: {', '.join(unknown)}. "
                        f"Views: {', '.join(views)}.")
    checked: dict[str, list[dict]] = {}
    for view, prompts in data.items():
        if not isinstance(prompts, list):
            raise Sam2Error(f"{view}: the prompts of a view are a list.")
        checked[view] = []
        for number, prompt in enumerate(prompts):
            where = f"{view}, prompt {number + 1}"
            if not isinstance(prompt, dict) or prompt.get("label") not in SEMANTIC_LABELS:
                raise Sam2Error(f"{where}: needs a label, one of {', '.join(SEMANTIC_LABELS)}.")
            points, box = prompt.get("points") or [], prompt.get("box")
            if not isinstance(points, list) or any(
                    not isinstance(point, list) or len(point) != 3
                    or not _number(point[0]) or not _number(point[1])
                    or point[2] not in (0, 1) or isinstance(point[2], bool)
                    or not 0 <= point[0] < size or not 0 <= point[1] < size
                    for point in points):
                raise Sam2Error(f"{where}: a point is [x, y, 1 or 0] inside the "
                                f"{size}x{size} render.")
            if box is not None and (
                    not isinstance(box, list) or len(box) != 4 or not all(map(_number, box))
                    or not 0 <= box[0] < box[2] <= size or not 0 <= box[1] < box[3] <= size):
                raise Sam2Error(f"{where}: a box is [x0, y0, x1, y1] inside the render.")
            if box is None and not any(point[2] == 1 for point in points):
                raise Sam2Error(f"{where}: needs a point on the thing, or a box.")
            checked[view].append({"label": prompt["label"], "points": points, "box": box})
    if not any(checked.values()):
        raise Sam2Error("The prompts name no region in any view.")
    return checked


def find_model_directory(given: Path | None, variable: str = GROUNDING_VARIABLE,
                         purpose: str = "Finding things by words needs a Grounding DINO",
                         option: str = "--grounding-model") -> Path:
    """The folder of a model as Hugging Face stores one."""
    chosen = given or (Path(os.environ[variable]) if os.environ.get(variable) else None)
    if chosen is None:
        raise Sam2Error(f"{purpose} model folder: give {option} or set {variable}.")
    chosen = chosen.expanduser().resolve()
    if not (chosen / "config.json").is_file():
        raise Sam2Error(f"No model (config.json) in {chosen}")
    return chosen


def parse_phrases(data: Any) -> dict[str, str]:
    """Check words given per label and return the label of each phrase.

    `{"clothing": ["boots", "gloves"], "body": ["face", "hair"]}`: lower-case
    words, each under one label only. The detector matches words to places in
    a picture; which label a word stands for is the decision of whoever wrote
    the file.
    """
    if not isinstance(data, dict) or not data:
        raise Sam2Error("The words must be an object of labels, each with a list of phrases.")
    phrases: dict[str, str] = {}
    for label, given in data.items():
        if label not in SEMANTIC_LABELS:
            raise Sam2Error(f"Unknown label {label!r}; labels: {', '.join(SEMANTIC_LABELS)}.")
        if not isinstance(given, list):
            raise Sam2Error(f"{label}: the phrases of a label are a list.")
        for phrase in given:
            if not isinstance(phrase, str) or not PHRASE.fullmatch(phrase) or len(phrase) > 40:
                raise Sam2Error(f"{label}: a phrase is lower-case words and digits, "
                                f"at most 40 characters; got {phrase!r}.")
            if phrase in phrases:
                raise Sam2Error(f"The phrase {phrase!r} is given twice.")
            phrases[phrase] = label
    if not phrases:
        raise Sam2Error("The words name nothing to look for.")
    return phrases


RULES_VERSION = "1.0"
RULE_KEYS = ("max_box", "zone", "single")


def parse_rules(data: Any, phrases: Mapping[str, str]) -> dict[str, Any]:
    """Check rules a person wrote for the boxes of each phrase and return them.

    ```json
    {"schema_version": "1.0", "name": "humanoid gear", "query_each_phrase": false,
     "skin_adjacent": false,
     "phrases": {"face": {"max_box": [0.5, 0.25], "zone": [0.0, 0.3], "single": true}}}
    ```

    `max_box` is the widest and the tallest a box of the phrase may be, as shares
    of the box around the figure in that view; `zone` is where the middle of the
    box may lie between the top of the figure (0) and its bottom (1); `single`
    keeps only the best box of the phrase in a view. The detector finds boxes;
    which of them can be a face is the decision of whoever wrote the file. No
    value is supplied here: a phrase without a rule is judged as without the file.
    """
    def share(value: Any) -> bool:
        return _number(value) and 0 < value <= 1

    if not isinstance(data, dict) or data.get("schema_version") != RULES_VERSION:
        raise Sam2Error(f"The rules must be an object with schema_version {RULES_VERSION!r}.")
    unknown = sorted(set(data) - {"schema_version", "name", "query_each_phrase",
                                  "skin_adjacent", "phrases"})
    if unknown:
        raise Sam2Error("Unknown entries in the rules: " + ", ".join(unknown) + ".")
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise Sam2Error("The rules need a name.")
    for flag in ("query_each_phrase", "skin_adjacent"):
        if not isinstance(data.get(flag, False), bool):
            raise Sam2Error(f"{flag} is true or false.")
    given = data.get("phrases", {})
    if not isinstance(given, dict):
        raise Sam2Error("The rules' phrases are an object, a rule set per phrase.")
    checked: dict[str, dict[str, Any]] = {}
    for phrase, rule in given.items():
        if phrase not in phrases:
            raise Sam2Error(f"The rules name {phrase!r}, which is not one of the words asked for.")
        if not isinstance(rule, dict) or not rule or set(rule) - set(RULE_KEYS):
            raise Sam2Error(f"{phrase}: a rule set holds some of {', '.join(RULE_KEYS)}.")
        box, zone = rule.get("max_box"), rule.get("zone")
        if "max_box" in rule and not (isinstance(box, list) and len(box) == 2
                                      and all(map(share, box))):
            raise Sam2Error(f"{phrase}: max_box is [width, height], each above 0 and at most 1.")
        if "zone" in rule and not (isinstance(zone, list) and len(zone) == 2
                                   and all(map(_number, zone)) and 0 <= zone[0] < zone[1] <= 1):
            raise Sam2Error(f"{phrase}: zone is [top, bottom] with 0 <= top < bottom <= 1.")
        if not isinstance(rule.get("single", False), bool):
            raise Sam2Error(f"{phrase}: single is true or false.")
        checked[phrase] = {key: rule[key] for key in RULE_KEYS if key in rule}
    return {"schema_version": RULES_VERSION, "name": name.strip(),
            "query_each_phrase": bool(data.get("query_each_phrase", False)),
            "skin_adjacent": bool(data.get("skin_adjacent", False)), "phrases": checked}


def seeds_from_labels(labels: Sequence[str]) -> dict[str, list[int]]:
    """Faces someone labelled, by label. Unlabelled faces are what SAM 2 is asked about."""
    seeds = {label: [face for face, found in enumerate(labels) if found == label]
             for label in SEMANTIC_LABELS}
    seeds = {label: faces for label, faces in seeds.items() if faces}
    if not seeds:
        raise Sam2Error("The seed labels label no face.")
    return seeds


def run_sam2(python: Path, script: Path, job: Mapping[str, Any], job_path: Path,
             result_path: Path, timeout_seconds: int = 3600, *,
             log_path: Path | None = None,
             redact: Sequence[tuple[Path, str]] = ()) -> dict[str, Any]:
    """Run the model and return what it reports. Raises Sam2Error when it fails."""
    job_path.write_text(json.dumps(job), encoding="utf-8")
    result_path.unlink(missing_ok=True)
    if log_path is not None:
        log_path.unlink(missing_ok=True)  # an earlier log does not describe this run
    kept = ""
    try:
        completed = subprocess.run(
            [str(python), str(script), "--job", str(job_path), "--result", str(result_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_seconds, check=False,
            # A Python whose output is not a console writes the code page of the system.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if log_path is not None:
            kept = " " + write_log(log_path, script.name, completed.returncode,
                                   completed.stdout, completed.stderr, redact)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Sam2Error(f"SAM 2 could not be run: {error}") from error
    finally:
        job_path.unlink(missing_ok=True)
    try:
        if completed.returncode != 0:
            tail = (completed.stderr or completed.stdout).strip().splitlines()[-3:]
            raise Sam2Error(f"SAM 2 failed (exit {completed.returncode}): " + " | ".join(tail) + kept)
        result = json.loads(result_path.read_text(encoding="utf-8"))
        for key in ("checkpoint", "versions", "device", "masks", "views_without_prompts"):
            if key not in result:
                raise Sam2Error(f"SAM 2 reported no {key}.")
        if job.get("grounding") and not isinstance(result.get("grounding"), dict):
            raise Sam2Error("The detector reported nothing.")
    except (OSError, json.JSONDecodeError) as error:
        raise Sam2Error(f"SAM 2 left no readable result: {error}") from error
    finally:
        result_path.unlink(missing_ok=True)
    return result
