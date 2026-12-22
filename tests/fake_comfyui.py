"""A stand-in for a ComfyUI server, for tests: the calls the adapter makes.

It keeps what it was sent and answers every job with one PNG, of one colour or, with
`grains`, speckled by the amount given for that job (the last one for all after it).
"""
from __future__ import annotations

import json
import random
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def png(width: int, height: int, colour: tuple[int, int, int], grain: int = 0) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    if grain:
        dice = random.Random(4)
        rows = b"".join(b"\x00" + b"".join(
            bytes(min(255, max(0, value + shade)) for value in colour)
            for shade in (dice.randint(-grain, grain) for _ in range(width)))
            for _ in range(height))
    else:
        rows = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                                              0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class FakeComfyUI:
    def __init__(self, *, colour=(0, 255, 0), size=(8, 8), fail_jobs: bool = False,
                 images_per_job: int = 1, grains=(0,), stall: bool = False,
                 lacks: tuple[str, ...] = ()) -> None:
        self.grains, self.stall, self.lacks = grains, stall, lacks
        self.posts: list[tuple[str, dict]] = []
        self.uploads: dict[str, bytes] = {}
        self.prompts: list[dict] = []
        self.colour, self.size = colour, size
        self.fail_jobs, self.images_per_job = fail_jobs, images_per_job
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # keep test output quiet
                pass

            def answer(self, body: bytes, kind: str = "application/json", code: int = 200):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parts = urlsplit(self.path)
                if parts.path == "/system_stats":
                    self.answer(json.dumps({"system": {"comfyui_version": "fake-1"},
                                            "devices": []}).encode())
                elif parts.path.startswith("/object_info/"):
                    kind = parts.path.rsplit("/", 1)[1]
                    files = [] if "checkpoint" in fake.lacks else ["sd_xl_base_1.0.safetensors"]
                    self.answer(json.dumps({} if kind in fake.lacks else {kind: {"input": {
                        "required": {"ckpt_name": [files]}}}}).encode())
                elif parts.path.startswith("/history/") and fake.stall:
                    self.answer(b"{}")
                elif parts.path.startswith("/history/"):
                    prompt_id = parts.path.rsplit("/", 1)[1]
                    status = ({"status_str": "error", "completed": False,
                               "messages": [["execution_error", {"exception_message": "boom"}]]}
                              if fake.fail_jobs else {"status_str": "success", "completed": True})
                    images = [{"filename": f"{prompt_id}_{index}.png", "subfolder": "",
                               "type": "output"} for index in range(fake.images_per_job)]
                    self.answer(json.dumps({prompt_id: {
                        "status": status, "outputs": {"9": {"images": images}}}}).encode())
                elif parts.path == "/view":
                    assert parse_qs(parts.query)["type"] == ["output"]
                    number = int(parse_qs(parts.query)["filename"][0][3:].split("_")[0])
                    grain = fake.grains[min(number, len(fake.grains)) - 1]
                    self.answer(png(*fake.size, fake.colour, grain), "image/png")
                else:
                    self.answer(b"{}", code=404)

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/upload/image":
                    name = body.split(b'filename="', 1)[1].split(b'"', 1)[0].decode()
                    data = body.split(b"\r\n\r\n", 2)[2].rsplit(b"\r\n--", 1)[0]
                    fake.uploads[name] = data
                    self.answer(json.dumps({"name": name, "subfolder": "",
                                            "type": "input"}).encode())
                elif self.path == "/prompt":
                    fake.prompts.append(json.loads(body))
                    self.answer(json.dumps({"prompt_id": f"job{len(fake.prompts)}",
                                            "number": 1, "node_errors": {}}).encode())
                elif self.path in ("/queue", "/interrupt"):
                    fake.posts.append((self.path, json.loads(body)))
                    self.answer(b"{}")
                else:
                    self.answer(b"{}", code=404)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> FakeComfyUI:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
