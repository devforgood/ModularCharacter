"""A stand-in for a ComfyUI server, for tests: the five calls the adapter makes.

It keeps what it was sent and answers every job with one flat-coloured PNG.
"""
from __future__ import annotations

import json
import struct
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def png(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    rows = b"".join(b"\x00" + bytes(colour) * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                                              0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class FakeComfyUI:
    def __init__(self, *, colour=(0, 255, 0), size=(8, 8), fail_jobs: bool = False,
                 images_per_job: int = 1) -> None:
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
                    self.answer(png(*fake.size, fake.colour), "image/png")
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
