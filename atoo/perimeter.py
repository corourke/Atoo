"""The web UI's perimeter: default-deny, before any handler runs.

`atoo ui` binds the laptop's loopback interface by default, and `--host`
may put it on the venue LAN so a phone can watch the show. Two things are
checked on every request, HTTP and WebSocket alike, by one ASGI middleware:

1. **The `Host` header** names this machine by a loopback name or address,
   or is an IP address. A page that reached the server under any other DNS
   name is DNS rebinding -- a site that pointed its own name at this
   laptop -- and is refused on every route, GETs included. A phone on the
   LAN opens the page by the laptop's IP address, which passes.
2. **The client** is this laptop (a loopback address), or, from anywhere
   else, the request is one the read-only Watch page needs (`LAN_ALLOWED`):
   the page, its static files, the status and watch-conditions reads, the
   findings so far as a file (Save findings), and the live findings
   WebSocket. 
   read-only Watch for the LAN. Nothing else answers a LAN client: no
   Start or Stop, no console change, no Back out, no show files, no
   journal index.

A WebSocket also states its `Origin`; one from another site is refused, so
a page the operator has open elsewhere cannot read the live findings feed.

**A request body is capped** (`MAX_BODY`): every body the page
sends is JSON, the largest a sheet Save of a few hundred rows, so a body
over the cap is refused (413) before a handler reads it into memory. A
declared `Content-Length` over the cap is refused unread; a body sent in
chunks is read up to the cap, and refused there.

Each handler that writes keeps its own `_setup_only`/`_local_only` check as
well (`webui`): the perimeter is the default, and the handler's check is the
second wall.
"""

from __future__ import annotations

import ipaddress
import json

from atoo import fsbrowse

#: The largest request body any route takes, in bytes: 4 MB, far over any
#: sheet, plan or watch-conditions file the page sends.
MAX_BODY = 4 * 1024 * 1024

#: (method, path) a LAN client may use; a path ending in "/" is a prefix.
LAN_ALLOWED = (
    ("GET", "/"),
    ("HEAD", "/"),
    ("GET", "/static/"),
    ("HEAD", "/static/"),
    ("GET", "/favicon.ico"),
    ("GET", "/api/status"),
    ("GET", "/api/watch-conditions"),
    # Save findings: the live feed's findings so far, as a file.
    ("GET", "/api/watch/findings-log"),
    ("WS", "/ws/watch"),
)


def _host_name(host_header: "str | None") -> str:
    host = (host_header or "").strip()
    if host.startswith("["):
        return host[1:host.find("]")] if "]" in host else host[1:]
    if host.count(":") == 1:
        host = host.split(":", 1)[0]
    return host.lower().rstrip(".")


def host_allowed(host_header: "str | None") -> bool:
    """A loopback name or address, or any IP address: never another DNS
    name, which is how a rebinding page arrives."""
    if fsbrowse.host_is_local(host_header):
        return True
    name = _host_name(host_header)
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def lan_allowed(kind: str, path: str) -> bool:
    """Whether a client that is not this laptop may make this request."""
    for method, allowed in LAN_ALLOWED:
        if method != kind:
            continue
        if path == allowed or (allowed.endswith("/") and allowed != "/"
                               and path.startswith(allowed)):
            return True
    return False


def origin_allowed(origin: "str | None", host_header: "str | None") -> bool:
    """A WebSocket's `Origin` is this page's own, or absent (a script, not a
    browser)."""
    if origin is None:
        return True
    host = (host_header or "").strip()
    return origin.rstrip("/") in (f"http://{host}", f"https://{host}")


def refusal(scope: dict) -> "str | None":
    """Why the perimeter refuses this request, in words, or None."""
    headers = {k.decode("latin-1").lower(): v.decode("latin-1")
               for k, v in scope.get("headers") or []}
    host = headers.get("host")
    if not host_allowed(host):
        return (f"Atoo answers only when the page is opened by this machine's address "
                f"(http://127.0.0.1, http://localhost, or its IP address on the network) -- "
                f"this request named {host or 'no host'}")
    kind = "WS" if scope["type"] == "websocket" else scope.get("method", "GET")
    client = (scope.get("client") or (None,))[0]
    if not fsbrowse.client_is_local(client) and not lan_allowed(kind, scope.get("path", "")):
        return (f"from another machine ({client or 'an unknown address'}), Atoo answers only "
                "the Watch page, read-only -- open Atoo on the laptop it is running on to "
                "change anything")
    if kind == "WS" and not origin_allowed(headers.get("origin"), host):
        return f"a live feed opened from another web page ({headers.get('origin')})"
    return None


class Perimeter:
    """ASGI middleware: `refusal` on every HTTP request and WebSocket."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        why = refusal(scope)
        if why is not None:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008, "reason": why[:120]})
                return
            return await _refuse(send, 403, f"refused: {why}. Nothing was read or written.")
        if scope["type"] == "http":
            receive = await _capped(scope, receive, send)
            if receive is None:
                return
        return await self.app(scope, receive, send)


TOO_LARGE = (f"refused: the request is larger than the {MAX_BODY // (1024 * 1024)} MB any "
             "of Atoo's pages sends. Nothing was read or written.")


async def _refuse(send, status: int, message: str) -> None:
    body = json.dumps({"error": message}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


async def _capped(scope, receive, send):
    """`receive`, or a replay of a body read up to `MAX_BODY`; None when the
    request was too large and has been refused (413)."""
    headers = {k.decode("latin-1").lower(): v.decode("latin-1")
               for k, v in scope.get("headers") or []}
    length = headers.get("content-length")
    if length is not None:
        try:
            declared = int(length)
        except ValueError:
            declared = MAX_BODY + 1
        if declared > MAX_BODY:
            await _refuse(send, 413, TOO_LARGE)
            return None
        return receive  # the server holds the body to its declared length
    if "chunked" not in headers.get("transfer-encoding", "").lower():
        return receive  # no body at all
    chunks, size = [], 0
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return lambda: _once(message)
        chunks.append(message.get("body", b""))
        size += len(chunks[-1])
        if size > MAX_BODY:
            await _refuse(send, 413, TOO_LARGE)
            return None
        if not message.get("more_body"):
            break
    whole = b"".join(chunks)
    sent = []

    async def replay():
        if not sent:
            sent.append(True)
            return {"type": "http.request", "body": whole, "more_body": False}
        return await receive()

    return replay


async def _once(message):
    return message
