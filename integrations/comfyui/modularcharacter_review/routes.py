"""The HTTP routes of the review panel, as plain functions.

Each handler takes a `Call` (what of a request matters here) and returns a
`Reply`; neither is an aiohttp object, so all of it runs in tests without
ComfyUI. `register` is the only place that touches a server: it is handed
ComfyUI's route table and aiohttp's `web` module by `__init__.py`.

Who may call (`guard`), decided by the project and not to be loosened here:

- only this computer: the peer address of the connection must be loopback, and
  the `Host` header must name this computer (`localhost`, `127.0.0.1`, `::1`),
  which keeps out a foreign page whose name was made to resolve here;
- no foreign page: an `Origin` header must match `Host`, and `Sec-Fetch-Site`,
  when the browser sends it, must be `same-origin` (or `none`);
- every route but the picture needs the header `X-ModularCharacter-Review`,
  which a page cannot add to a request to another origin without a preflight
  nothing here answers; a decision, a resume and a stop also need a JSON
  content type.

`allow_remote` in the settings lifts the first point only. ComfyUI has no user
identity: whoever reaches a route is whoever can reach the port, and the
reviewer's name is the text they typed.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import service
from .service import Problem
from .settings import Settings, load

PREFIX = "/modularcharacter/review"
HEADER = "x-modularcharacter-review"
BODY_LIMIT = 64 * 1024
LOCAL_NAMES = ("localhost",)


@dataclass(frozen=True)
class Call:
    """What a handler reads of a request. `peer` is the address the connection
    came from; header names are lower case; `text` is the body of a POST."""
    method: str = "GET"
    peer: str | None = None
    headers: Mapping[str, str] = field(default_factory=dict)
    query: Mapping[str, str] = field(default_factory=dict)
    content_type: str = ""
    text: str | None = None


@dataclass(frozen=True)
class Reply:
    """A JSON answer, or a file to send."""
    status: int = 200
    body: dict[str, Any] | None = None
    file: Path | None = None
    headers: Mapping[str, str] = field(default_factory=dict)


def is_loopback(address: str | None) -> bool:
    """Whether an address is this computer's own. A name is not looked up."""
    if not address:
        return False
    try:
        found = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(found, "ipv4_mapped", None)
    return (mapped or found).is_loopback


def _host_name(value: str) -> str | None:
    """The host of a `Host` header or of an origin, without port and brackets."""
    try:
        return urlsplit("//" + value).hostname
    except ValueError:
        return None


def guard(call: Call, settings: Settings, *, header: bool = True, write: bool = False
          ) -> None:
    """Raise `Problem` (`forbidden`, 403) unless this call may be answered."""
    def refuse(why: str) -> Problem:
        return Problem("forbidden", why, 403)

    host = call.headers.get("host", "")
    if not settings.allow_remote:
        if not is_loopback(call.peer):
            raise refuse("Only requests from this computer are answered (`allow_remote` is "
                         "off).")
        name = _host_name(host)
        if name is None or not (name.lower() in LOCAL_NAMES or is_loopback(name)):
            raise refuse("Only requests addressed to this computer by `localhost` or a "
                         "loopback address are answered (`allow_remote` is off).")
    origin = call.headers.get("origin")
    if origin is not None:
        if not host or urlsplit(origin).netloc.lower() != host.lower():
            raise refuse("Requests from another origin are not answered.")
    if call.headers.get("sec-fetch-site", "same-origin").lower() not in ("same-origin", "none"):
        raise refuse("Requests from another site are not answered.")
    if header and not call.headers.get(HEADER):
        raise refuse(f"The header {HEADER} is missing.")
    if write and call.content_type.lower() != "application/json":
        raise refuse("A decision is sent as application/json.")


def body_of(call: Call) -> dict[str, Any]:
    if call.text is None or len(call.text) > BODY_LIMIT:
        raise Problem("bad_input", "The request has no body, or one that is too long.", 400)
    try:
        body = json.loads(call.text)
    except ValueError as error:
        raise Problem("bad_input", f"The body is not JSON: {error}", 400) from error
    if not isinstance(body, dict):
        raise Problem("bad_input", "The body must be a JSON object.", 400)
    return body


class ReviewRoutes:
    """The handlers, over the settings as they are at each call."""

    def __init__(self, settings: Callable[[], Settings] = load,
                 runner: service.Runner = service.run_core,
                 jobs: service.ResumeJobs = service.JOBS,
                 pictures: service.Pictures = service.PICTURES,
                 tails: service.Tails = service.TAILS) -> None:
        self._settings, self._runner, self._jobs, self._pictures, self._tails = (
            settings, runner, jobs, pictures, tails)

    def table(self) -> list[tuple[str, str, Callable[[Call], Reply]]]:
        """Method, path and handler of every route."""
        return [("get", PREFIX + "/runs", self.runs),
                ("get", PREFIX + "/reviews", self.reviews),
                ("get", PREFIX + "/picture", self.picture),
                ("post", PREFIX + "/decision", self.decision),
                ("post", PREFIX + "/resume", self.resume),
                ("get", PREFIX + "/resume", self.resume_status),
                ("post", PREFIX + "/stop", self.stop)]

    def _answer(self, call: Call, action: Callable[[Settings], Reply], *,
                header: bool = True, write: bool = False) -> Reply:
        try:
            settings = self._settings()
            guard(call, settings, header=header, write=write)
            return action(settings)
        except Problem as problem:
            return Reply(problem.status, problem.body())

    def runs(self, call: Call) -> Reply:
        return self._answer(call, lambda settings: Reply(200, service.list_runs(
            settings, self._runner, self._pictures)))

    def reviews(self, call: Call) -> Reply:
        def action(settings: Settings) -> Reply:
            run_dir = service.locate(settings, call.query.get("root"), call.query.get("run"))
            return Reply(200, {
                "root": int(call.query["root"]), "run": run_dir.name,
                "listing": service.reviews(settings, run_dir, self._runner, self._pictures),
                "job": self._jobs.status(run_dir),
                "node": self._tails.status(run_dir)})
        return self._answer(call, action)

    def picture(self, call: Call) -> Reply:
        def action(settings: Settings) -> Reply:
            run_dir = service.locate(settings, call.query.get("root"), call.query.get("run"))
            path = service.picture(settings, run_dir, call.query.get("request"),
                                   call.query.get("name"), self._runner, self._pictures)
            return Reply(200, file=path, headers={
                "Content-Type": "image/png", "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff"})
        return self._answer(call, action, header=False)

    def decision(self, call: Call) -> Reply:
        def action(settings: Settings) -> Reply:
            body = body_of(call)
            run_dir = service.locate(settings, body.get("root"), body.get("run"))
            status, answer = service.decide(
                settings, run_dir, body.get("request_id"), body.get("decision"),
                body.get("reviewer"), body.get("comment"), body.get("reviewed"),
                self._runner, self._pictures)
            return Reply(status, answer)
        return self._answer(call, action, write=True)

    def resume(self, call: Call) -> Reply:
        def action(settings: Settings) -> Reply:
            body = body_of(call)
            run_dir = service.locate(settings, body.get("root"), body.get("run"))
            return Reply(202, {"status": "started",
                               "job": self._jobs.start(settings, run_dir)})
        return self._answer(call, action, write=True)

    def stop(self, call: Call) -> Reply:
        """Ask a run that is going to stop before its next stage. Guarded as a
        decision is: it changes what a run does."""
        def action(settings: Settings) -> Reply:
            body = body_of(call)
            run_dir = service.locate(settings, body.get("root"), body.get("run"))
            status, answer = service.stop(settings, run_dir, body.get("reviewer"),
                                          self._runner)
            return Reply(status, answer)
        return self._answer(call, action, write=True)

    def resume_status(self, call: Call) -> Reply:
        def action(settings: Settings) -> Reply:
            run_dir = service.locate(settings, call.query.get("root"), call.query.get("run"))
            return Reply(200, {"job": self._jobs.status(run_dir)})
        return self._answer(call, action)


# --- the server side: the only part that is handed aiohttp objects ---------------------------

async def call_of(request: Any) -> Call:
    """A `Call` from an aiohttp request. The peer is the address of the socket,
    not a header: a header can be written by whoever sends the request."""
    transport = getattr(request, "transport", None)
    peer = transport.get_extra_info("peername") if transport is not None else None
    text = None
    if request.method == "POST":
        length = getattr(request, "content_length", None)
        if length is None or length <= BODY_LIMIT:
            text = await request.text()
    return Call(method=request.method,
                peer=str(peer[0]) if isinstance(peer, (tuple, list)) and peer else None,
                headers={str(name).lower(): str(value)
                         for name, value in request.headers.items()},
                query=dict(request.query),
                content_type=str(getattr(request, "content_type", "") or ""), text=text)


def register(table: Any, web: Any, routes: ReviewRoutes | None = None) -> list[str]:
    """Add the routes to a server: `table` is ComfyUI's
    `PromptServer.instance.routes` (an aiohttp `RouteTableDef`), `web` is
    `aiohttp.web`. A handler calls Core as a process and waits for it, so each
    runs in a thread and the server's loop is not held up. Returns the paths."""
    routes = routes or ReviewRoutes()

    def endpoint(handler: Callable[[Call], Reply]):
        async def answer(request: Any) -> Any:
            call = await call_of(request)
            reply = await asyncio.get_running_loop().run_in_executor(None, handler, call)
            if reply.file is not None:
                return web.FileResponse(path=reply.file, headers=dict(reply.headers))
            return web.json_response(reply.body, status=reply.status,
                                     headers={"Cache-Control": "no-store",
                                              **dict(reply.headers)})
        return answer

    added = []
    for method, path, handler in routes.table():
        getattr(table, method)(path)(endpoint(handler))
        added.append(f"{method.upper()} {path}")
    return added
