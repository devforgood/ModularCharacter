"""Talk to a ComfyUI server over its HTTP API: upload, queue a workflow, fetch the result.

ComfyUI is not part of this package and is not started by it. The server is
expected on this machine; another host is refused unless the caller allows it,
because textures of the user's asset are sent to it.
"""
from __future__ import annotations

import ipaddress
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8188"


class ComfyUIError(RuntimeError):
    """ComfyUI answered, and the answer means the job cannot be done."""


class ComfyUIUnavailable(ComfyUIError):
    """No ComfyUI server answered at the address."""


def is_local(url: str) -> bool:
    """Whether `url` names this machine."""
    host = urllib.parse.urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class ComfyUIClient:
    def __init__(self, url: str = DEFAULT_URL, *, allow_remote: bool = False,
                 timeout_seconds: float = 30.0) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(f"Not an http address: {url}")
        if not allow_remote and not is_local(url):
            raise ValueError(
                f"{url} is not this machine. Textures of the asset would be sent there; "
                "pass --allow-remote-comfyui if that is intended.")
        self.url = url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.client_id = uuid.uuid4().hex

    def _open(self, path: str, *, data: bytes | None = None,
              headers: dict[str, str] | None = None) -> bytes:
        request = urllib.request.Request(self.url + path, data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")[:2000]
            raise ComfyUIError(f"ComfyUI refused {path} ({error.code}): {body}") from error
        except (TimeoutError, urllib.error.URLError, ConnectionError, OSError) as error:
            raise ComfyUIUnavailable(
                f"No ComfyUI server answered at {self.url}: {error}") from error

    def _json(self, path: str, payload: dict | None = None) -> Any:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        raw = self._open(path, data=data,
                         headers={"Content-Type": "application/json"} if data else None)
        try:
            return json.loads(raw)
        except json.JSONDecodeError as error:
            raise ComfyUIError(f"ComfyUI answered {path} with something that is not JSON."
                               ) from error

    def system_stats(self) -> dict:
        """What the server says about itself; raises ComfyUIUnavailable when none answers."""
        stats = self._json("/system_stats")
        if not isinstance(stats, dict):
            raise ComfyUIError("ComfyUI answered /system_stats with something unexpected.")
        return stats

    def upload_image(self, path: Path, name: str) -> str:
        """Put an image into the server's input folder; return the name to load it by."""
        boundary = uuid.uuid4().hex
        body = b"".join([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\n"
            "true\r\n".encode(),
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; "
            f"filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n".encode(),
            Path(path).read_bytes(),
            f"\r\n--{boundary}--\r\n".encode(),
        ])
        raw = self._open("/upload/image", data=body, headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}"})
        stored = json.loads(raw)
        folder = stored.get("subfolder") or ""
        return f"{folder}/{stored['name']}" if folder else stored["name"]

    def queue(self, workflow: dict) -> str:
        answer = self._json("/prompt", {"prompt": workflow, "client_id": self.client_id})
        if answer.get("node_errors"):
            raise ComfyUIError("ComfyUI rejected the workflow: "
                               + json.dumps(answer["node_errors"])[:2000])
        if not answer.get("prompt_id"):
            raise ComfyUIError("ComfyUI did not return a prompt id.")
        return answer["prompt_id"]

    def cancel(self, prompt_id: str) -> None:
        """Take a job off the queue, or stop it when it runs. Best effort: the caller is
        already giving up on it."""
        try:
            self._open("/queue", data=json.dumps({"delete": [prompt_id]}).encode(),
                       headers={"Content-Type": "application/json"})
            self._open("/interrupt", data=json.dumps({"prompt_id": prompt_id}).encode(),
                       headers={"Content-Type": "application/json"})
        except ComfyUIError:
            pass

    def lacking(self, workflow: dict) -> list[str]:
        """Node types and files the workflow names that this server does not have."""
        found = []
        for kind in sorted({node["class_type"] for node in workflow.values()}):
            known = self._json("/object_info/" + urllib.parse.quote(kind))
            if not isinstance(known, dict) or kind not in known:
                found.append(f"node type {kind}")
                continue
            inputs = (known[kind].get("input") or {}).get("required") or {}
            for node in workflow.values():
                if node["class_type"] != kind:
                    continue
                for key, value in node["inputs"].items():
                    choices = (inputs.get(key) or [None])[0]
                    if (key.endswith("_name") and isinstance(value, str)
                            and isinstance(choices, list) and value not in choices):
                        found.append(f"{key} {value}")
        return found

    def wait(self, prompt_id: str, *, timeout_seconds: float = 1800.0,
             poll_seconds: float = 1.0) -> dict:
        """The history entry of a finished job; raises if it failed or did not finish."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            history = self._json("/history/" + urllib.parse.quote(prompt_id))
            entry = history.get(prompt_id) if isinstance(history, dict) else None
            if entry:
                status = entry.get("status") or {}
                if status.get("status_str") == "error":
                    raise ComfyUIError("The ComfyUI job failed: "
                                       + json.dumps(status.get("messages", []))[:2000])
                if status.get("completed", True):
                    return entry
            if time.monotonic() >= deadline:
                self.cancel(prompt_id)
                raise ComfyUIError(
                    f"The ComfyUI job did not finish within {timeout_seconds:g} seconds.")
            time.sleep(poll_seconds)

    def output_images(self, entry: dict) -> list[dict]:
        return [image for output in (entry.get("outputs") or {}).values()
                for image in output.get("images", []) if image.get("type") == "output"]

    def download(self, image: dict, target: Path) -> Path:
        query = urllib.parse.urlencode({"filename": image["filename"],
                                        "subfolder": image.get("subfolder", ""),
                                        "type": image.get("type", "output")})
        data = self._open("/view?" + query)
        if not data:
            raise ComfyUIError(f"ComfyUI returned an empty file for {image['filename']}.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target
