"""The setup check: whether what the settings name is there and works.

One function, `run`, answers with a list of checks. Each has an `id`, a
`status` (`ok`, `warning`, `problem`, `not_checked`), a Korean sentence
(`message`), what to do about it (`action`, Korean, or null) and the words of
the program that failed (`detail`, as it gave them, or null). The route
`GET /check`, the panel's settings view and `check.py` all show this list.

It examines only what the settings file and the documented variables name:
there is no path in a request, so the check cannot be used to ask about a file
of somebody's choosing. It changes no setting. What it does to the machine:

- it starts the Python of the settings twice (its version; `-m modularcharacter
  versions`) and the Blender it finds once (`--version`), each for a short
  time, and ends what does not answer in time;
- it makes one empty file in every output root and removes it again, because
  that is the only honest way to learn whether a folder can be written to;
- it lists every input root far enough to learn whether it can be read.

It does not check the optional models of the pipeline, and says so.

Standard library only. No import of ComfyUI or `modularcharacter`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from . import pipeline, service
from .network import is_loopback
from .settings import KEYS, PREFIX, Settings, expanded, given_roots, load, read_file
from .texts import text
from .version import COMMANDS, NEEDS, VERSION

CHECK_VERSION = "1.0"
STATUSES = ("ok", "warning", "problem", "not_checked")
PYTHON_SECONDS = 30
BLENDER_SECONDS = 20
DETAIL_LENGTH = 600
# Where this package lies as it was imported: through a link in
# `ComfyUI/custom_nodes` when that is how it was installed. `settings.PACKAGE_DIR`
# follows the link and so cannot tell.
INSTALLED_DIR = Path(os.path.abspath(__file__)).parent

# (exit code or None, standard output, standard error, why it did not end: None, "timeout",
# or the error of starting it)
Probe = Callable[[Sequence[str], int, Mapping[str, str] | None, str | None],
                 tuple[int | None, str, str, str | None]]


def probe(command: Sequence[str], seconds: int, environment: Mapping[str, str] | None = None,
          cwd: str | None = None) -> tuple[int | None, str, str, str | None]:
    """Run a command to its end or for `seconds`, whichever comes first. What
    does not end in time is ended, with everything it started."""
    try:
        process = subprocess.Popen(
            list(command), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
            env=dict(environment) if environment is not None else None, cwd=cwd or None,
            **pipeline._own_group())
    except (OSError, ValueError) as error:
        return None, "", "", str(error)
    try:
        out, err = process.communicate(timeout=seconds)
        return process.returncode, out, err, None
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            pipeline.stop_tree(process)
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                process.kill()
        try:
            process.communicate(timeout=pipeline.STOP_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        return None, "", "", "timeout"


def comfy_folder_of(installed: Path = INSTALLED_DIR) -> Path | None:
    """ComfyUI's folder, when this package lies in its `custom_nodes`."""
    return installed.parent.parent if installed.parent.name == "custom_nodes" else None


def _entry(identity: str, status: str, key: str, action: str | None = None,
           detail: Any = None, **values: Any) -> dict[str, Any]:
    words = None
    if detail is not None:
        words = str(detail).strip()[:DETAIL_LENGTH] or None
    return {"id": identity, "status": status, "message": text("check", key, **values),
            "action": text("check", action, **values) if action else None, "detail": words}


def _last_line(*outputs: str) -> str | None:
    for output in outputs:
        lines = [line for line in (output or "").strip().splitlines() if line.strip()]
        if lines:
            return lines[-1]
    return None


def _numbers(version: Any) -> tuple[int, int] | None:
    found = re.fullmatch(r"(\d+)\.(\d+)", version) if isinstance(version, str) else None
    return (int(found.group(1)), int(found.group(2))) if found else None


# --- the checks ----------------------------------------------------------------------------

def _file(environ: Mapping[str, str], settings: Settings) -> list[dict[str, Any]]:
    path, data, unreadable = read_file(environ)
    variables = sorted(name for name in environ
                       if name.startswith(PREFIX) and name[len(PREFIX):].lower() in KEYS)
    found: list[dict[str, Any]] = []
    if unreadable is not None:
        found.append(_entry("settings_file", "problem", "file_broken", "file_broken_do",
                            unreadable, path=path))
    elif data is None and variables:
        found.append(_entry("settings_file", "ok", "file_variables_only", path=path,
                            names=", ".join(variables)))
    elif data is None:
        found.append(_entry("settings_file", "problem", "file_missing", "file_missing_do",
                            path=path, example=path.with_name("settings.example.json")))
    else:
        found.append(_entry("settings_file", "ok", "file_ok", path=path))
        unknown = sorted(str(key) for key in data if key not in KEYS)
        if unknown:
            found.append(_entry("settings_keys", "warning", "file_unknown_keys",
                                "file_unknown_keys_do", keys=", ".join(unknown),
                                known=", ".join(KEYS)))
    if variables and data is not None:
        found.append(_entry("settings_variables", "ok", "file_variables",
                            names=", ".join(variables)))
    # What `load` could not use of single values; the roots have checks of their own.
    values = [problem for problem in settings.problems
              if " root " not in problem and "cannot be read" not in problem]
    if values:
        found.append(_entry("settings_values", "warning", "values_unusable",
                            "values_unusable_do", "\n".join(values)))
    return found


def _python(settings: Settings, which: Callable[[str], str | None], call: Probe
            ) -> tuple[list[dict[str, Any]], str | None]:
    """The check of `python`, and its version when it runs."""
    given = settings.python
    if not given:
        return [_entry("python", "problem", "python_missing", "python_missing_do")], None
    bare = not Path(given).is_absolute() and os.sep not in given and "/" not in given
    if (which(given) is None) if bare else (not Path(given).is_file()):
        return [_entry("python", "problem", "python_not_found", "python_missing_do",
                       path=given)], None
    code, out, err, ended = call(
        [given, "-c", "import sys; print('.'.join(str(n) for n in sys.version_info[:3]))"],
        PYTHON_SECONDS, service.core_environment(settings), None)
    version = out.strip()
    if code != 0 or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return [_entry("python", "problem", "python_not_run", "python_missing_do",
                       _why(code, out, err, ended, PYTHON_SECONDS), path=given)], None
    return [_entry("python", "ok", "python_ok", version=version, path=given)], version


def _why(code: int | None, out: str, err: str, ended: str | None, seconds: int) -> str:
    if ended == "timeout":
        return f"no answer within {seconds} seconds"
    if ended is not None:
        return ended
    return f"exit code {code}: {_last_line(err, out) or 'no output'}"


def _core(settings: Settings, python: str | None, call: Probe
          ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Whether `python -m modularcharacter` runs there and is new enough for
    this extension, and what it says of itself."""
    if python is None:
        return [_entry("core", "not_checked", "core_not_checked")], None
    environment = service.core_environment(settings)
    command = service.core_command(settings, ["versions"])
    code, out, err, ended = call(command, PYTHON_SECONDS, environment, settings.cwd)
    said: dict[str, Any] | None = None
    if code == 0:
        try:
            said = json.loads(out)
        except ValueError:
            said = None
    if not isinstance(said, dict) or not isinstance(said.get("interfaces"), dict):
        # A pipeline from before `versions` still prints its version.
        old_code, old_out, _, _ = call(service.core_command(settings, ["--version"]),
                                       PYTHON_SECONDS, environment, settings.cwd)
        if old_code == 0 and re.fullmatch(r"\d+(\.\d+)+\S*", old_out.strip()):
            return [_entry("core", "problem", "core_no_versions", "core_outdated_do",
                           version=old_out.strip())], {"version": old_out.strip(),
                                                       "interfaces": None}
        return [_entry("core", "problem", "core_not_run", "core_not_run_do",
                       _why(code, out, err, ended, PYTHON_SECONDS))], None
    version = str((said.get("tool") or {}).get("version"))
    interfaces = said["interfaces"]
    about = {"version": version, "interfaces": interfaces}
    older, other = [], []
    for name, needed in NEEDS.items():
        has, wants = _numbers(interfaces.get(name)), _numbers(needed)
        shown = f"{name} {interfaces.get(name)} ({needed})"
        if has is None or has[0] < wants[0] or (has[0] == wants[0] and has[1] < wants[1]):
            older.append(shown)
        elif has[0] > wants[0]:
            other.append(shown)
    commands = said.get("commands") if isinstance(said.get("commands"), list) else []
    older += [f"{name} (-)" for name in COMMANDS if name not in commands]
    if older:
        return [_entry("core", "problem", "core_outdated", "core_outdated_do",
                       version=version, lacking=", ".join(older))], about
    if other:
        return [_entry("core", "problem", "core_too_new", "core_too_new_do",
                       version=version, differing=", ".join(other))], about
    return [_entry("core", "ok", "core_ok", version=version,
                   reviews=interfaces.get("reviews_version"),
                   result=interfaces.get("result_version"))], about


def blender_of(settings: Settings, environ: Mapping[str, str],
               which: Callable[[str], str | None]) -> tuple[str | None, str]:
    """The Blender a command started by the extension would use, and where
    that is said: as the pipeline looks for it (the configured one, then
    `BLENDER_BIN`, then `PATH`). A run's own configuration file or recorded
    `--blender` can still name another."""
    if settings.blender:
        return settings.blender, "settings"
    if environ.get("BLENDER_BIN"):
        return environ["BLENDER_BIN"], "BLENDER_BIN"
    return which("blender"), "PATH"


def _blender(settings: Settings, environ: Mapping[str, str],
             which: Callable[[str], str | None], call: Probe
             ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path, source = blender_of(settings, environ, which)
    about = {"path": path, "from": source if path else None, "version": None}
    where = text("check", f"blender_from_{source}")
    if path is None:
        return [_entry("blender", "problem", "blender_missing", "blender_missing_do")], about
    if not Path(path).is_file():
        return [_entry("blender", "problem", "blender_not_file", "blender_missing_do",
                       path=path, where=where)], about
    code, out, err, ended = call([path, "--version"], BLENDER_SECONDS, None, None)
    if ended == "timeout":
        return [_entry("blender", "ok", "blender_no_answer", path=path, where=where,
                       seconds=BLENDER_SECONDS)], about
    found = re.search(r"^Blender\s+(\d+\.\d+(?:\.\d+)?)", out or "", re.MULTILINE)
    if code != 0 or not found:
        return [_entry("blender", "warning", "blender_odd", "blender_missing_do",
                       _why(code, out, err, ended, BLENDER_SECONDS), path=path,
                       where=where)], about
    about["version"] = found.group(1)
    return [_entry("blender", "ok", "blender_ok", version=found.group(1), path=path,
                   where=where)], about


def _inside(inner: Path, outer: Path) -> bool:
    return inner == outer or outer in inner.parents


def _root(kind: str, index: int, given: str, used: Sequence[Path]
          ) -> tuple[dict[str, Any], Path | None]:
    """One folder of `output_roots` or `input_roots` as it was written: the
    check of it, and where it really is when it can be used. `used` are the
    folders the settings keep, in their order: a node names an output root by
    its number among those."""
    identity, name = f"{kind}_root.{index}", f"{kind}_roots[{index}]"
    if not given.strip() or "\x00" in given:
        return _entry(identity, "problem", "root_not_text", "root_do", name=name), None
    folder = expanded(given)
    # As written, before the file system is asked anything.
    if not folder.is_absolute():
        return _entry(identity, "problem", "root_not_absolute", "root_do", name=name,
                      path=given), None
    try:
        if not folder.exists():
            return _entry(identity, "problem", "root_missing", "root_do", name=name,
                          path=given), None
        if not folder.is_dir():
            return _entry(identity, "problem", "root_not_folder", "root_do", name=name,
                          path=given), None
        real = folder.resolve()
        if kind == "output":
            handle, made = tempfile.mkstemp(prefix=".modularcharacter-review-check-",
                                            suffix=".tmp", dir=real)
            os.close(handle)
            os.unlink(made)
        else:
            with os.scandir(real) as listed:
                next(iter(listed), None)
    except OSError as error:
        return _entry(identity, "problem", f"{kind}_root_unusable", "root_do", error,
                      name=name, path=given), None
    return _entry(identity, "ok", f"{kind}_root_ok", name=name, path=given,
                  real="" if str(real) == str(folder) else f" → {real}",
                  number=used.index(real) if real in used else "-"), real


def _roots(settings: Settings, environ: Mapping[str, str], comfy_folder: Path | None
           ) -> list[dict[str, Any]]:
    _, data, _ = read_file(environ)
    found: list[dict[str, Any]] = []
    real: dict[str, list[tuple[int, Path]]] = {"output": [], "input": []}
    for kind in ("output", "input"):
        given = given_roots(data or {}, environ, f"{kind}_roots")
        if not all(isinstance(root, str) for root in given):
            # As `load` does: a list that holds something else is not used at all.
            found.append(_entry(f"{kind}_roots", "problem", "roots_not_text", "root_do",
                                name=f"{kind}_roots"))
            continue
        if not given:
            found.append(_entry(f"{kind}_roots", "problem" if kind == "output" else "warning",
                                f"{kind}_roots_none", f"{kind}_roots_none_do"))
        used = settings.output_roots if kind == "output" else settings.input_roots
        for index, root in enumerate(given):
            entry, folder = _root(kind, index, root, used)
            found.append(entry)
            if folder is not None:
                real[kind].append((index, folder))
    try:
        comfy = comfy_folder.resolve() if comfy_folder is not None else None
    except OSError:
        comfy = None
    for index, folder in real["output"]:
        for other_index, other in real["input"]:
            if _inside(folder, other):
                found.append(_entry(f"output_root.{index}.in_input", "warning",
                                    "output_in_input", "output_in_input_do", path=folder,
                                    other=other, index=index, other_index=other_index))
        if comfy is not None and _inside(folder, comfy):
            found.append(_entry(f"output_root.{index}.in_comfyui", "warning",
                                "output_in_comfyui", "output_in_comfyui_do", path=folder,
                                comfy=comfy))
    if comfy is None and real["output"]:
        found.append(_entry("comfyui_folder", "not_checked", "comfyui_folder_unknown"))
    return found


def _places(settings: Settings) -> list[dict[str, Any]]:
    """`cwd` and `pythonpath`, when they are set."""
    found = []
    if settings.cwd:
        folder = Path(settings.cwd)
        good = folder.is_absolute() and folder.is_dir()
        found.append(_entry("cwd", "ok" if good else "problem",
                            "cwd_ok" if good else "cwd_missing",
                            None if good else "cwd_missing_do", path=settings.cwd))
    if settings.pythonpath:
        missing = [part for part in settings.pythonpath.split(os.pathsep)
                   if part and not (Path(part).is_absolute() and Path(part).is_dir())]
        found.append(_entry("pythonpath", "warning" if missing else "ok",
                            "pythonpath_missing" if missing else "pythonpath_ok",
                            "pythonpath_missing_do" if missing else None,
                            path=settings.pythonpath, missing=", ".join(missing)))
    return found


def _reach(settings: Settings, comfy: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Who can reach the routes: `allow_remote`, and the addresses ComfyUI
    listens on when ComfyUI said them."""
    found = [_entry("allow_remote", "warning", "allow_remote_on", "allow_remote_on_do")
             if settings.allow_remote else _entry("allow_remote", "ok", "allow_remote_off")]
    listen = (comfy or {}).get("listen")
    if not isinstance(listen, str) or not listen.strip():
        found.append(_entry("listen", "not_checked", "listen_unknown"))
        return found
    port = (comfy or {}).get("port") or 8188
    wide = [part.strip() for part in listen.split(",")
            if part.strip() and not is_loopback(part.strip())]
    if not wide:
        found.append(_entry("listen", "ok", "listen_local", listen=listen, port=port))
    elif settings.allow_remote:
        found.append(_entry("listen", "warning", "listen_wide_open", "allow_remote_on_do",
                            listen=listen, port=port))
    else:
        found.append(_entry("listen", "ok", "listen_wide_closed", listen=listen, port=port))
    return found


# --- all of it -----------------------------------------------------------------------------

def run(settings: Settings | None = None, environ: Mapping[str, str] | None = None, *,
        comfy: Mapping[str, Any] | None = None,
        which: Callable[[str], str | None] = shutil.which, call: Probe = probe,
        installed: Path = INSTALLED_DIR) -> dict[str, Any]:
    """Every check, the settings as they are in effect, and the versions found.

    `comfy` is what ComfyUI said of itself (`version`, `listen`, `port`), or
    None outside ComfyUI. `which` and `call` find and start programs; tests give
    their own."""
    environ = os.environ if environ is None else environ
    settings = load(environ) if settings is None else settings
    comfy_folder = comfy_folder_of(installed)
    path, data, _ = read_file(environ)
    checks = _file(environ, settings)
    python_checks, python_version = _python(settings, which, call)
    core_checks, core = _core(settings, python_version, call)
    blender_checks, blender = _blender(settings, environ, which, call)
    checks += python_checks + core_checks + blender_checks
    checks += _roots(settings, environ, comfy_folder) + _places(settings)
    checks += _reach(settings, comfy)
    checks.append(_entry("models", "not_checked", "models_not_checked"))
    counts = {status: sum(1 for check in checks if check["status"] == status)
              for status in STATUSES}
    return {
        "check_version": CHECK_VERSION,
        "checked_at": service.now(),
        "ok": counts["problem"] == 0,
        "configured": bool(settings.output_roots) and bool(settings.python),
        "counts": counts,
        "checks": checks,
        "settings": {
            "file": str(path), "file_found": data is not None,
            "example": str(path.with_name("settings.example.json")),
            "variables": sorted(name for name in environ if name.startswith(PREFIX)
                                and name[len(PREFIX):].lower() in (*KEYS, "settings")),
            "output_roots": [str(root) for root in given_roots(data or {}, environ,
                                                               "output_roots")],
            "input_roots": [str(root) for root in given_roots(data or {}, environ,
                                                              "input_roots")],
            "python": settings.python, "pythonpath": settings.pythonpath,
            "blender": blender["path"], "blender_from": blender["from"],
            "cwd": settings.cwd, "run_timeout_seconds": settings.run_timeout_seconds,
            "allow_remote": settings.allow_remote,
        },
        "versions": {
            "extension": VERSION, "needs": dict(NEEDS),
            "python": python_version,
            "core": core["version"] if core else None,
            "core_interfaces": core["interfaces"] if core else None,
            "blender": blender["version"],
            "comfyui": (comfy or {}).get("version"),
        },
        "comfyui": {"folder": str(comfy_folder) if comfy_folder else None,
                    "listen": (comfy or {}).get("listen"), "port": (comfy or {}).get("port")},
    }


def lines(result: Mapping[str, Any]) -> list[str]:
    """The result as lines of text, for a terminal."""
    versions = result["versions"]
    shown = [text("check", "title", version=versions["extension"]), ""]
    for check in result["checks"]:
        shown.append(f"[{text('check_status', check['status'])}] {check['message']}")
        if check["action"]:
            shown.append(f"    {text('check', 'action')}: {check['action']}")
        for line in (check["detail"] or "").splitlines():
            shown.append(f"    {text('check', 'detail')}: {line}")
    counts = result["counts"]
    shown += ["", text("check", "summary_ok" if result["ok"] else "summary_problems",
                       problems=counts["problem"], warnings=counts["warning"],
                       not_checked=counts["not_checked"])]
    return shown
