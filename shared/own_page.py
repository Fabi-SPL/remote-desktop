"""
Who may talk to the server: only the page it serves itself.

A WebSocket is not covered by the browser's same-origin rule. A website open in
the same browser can open one to this machine, and the browser sends that
website's address along in the Origin header. The server has to read it.

Two checks, both on every request:

  * Host    must be a name nobody else can point at this machine: an IP
            address, localhost, this machine's own name, or KELED_REMOTE_HOST.
            Without this, a website could point its own name here after it has
            loaded (DNS rebinding), and Origin and Host would agree.
  * Origin  must be the address the request was sent to. The signaling socket
            needs one, because every browser sends it there.

This is not a login. A program that writes its own headers passes both checks,
so who can reach the port still matters.

Used by host/server.py and host_gst/server.py. Runs on Python 3.9.
"""
from __future__ import annotations

import ipaddress
import os
import socket
from urllib.parse import urlsplit

from aiohttp import web

STRANGE_NAME = (
    "This server does not know the name in the address bar.\n"
    "Open it by its IP address, or set KELED_REMOTE_HOST to that name on the "
    "host and start the server again.\n"
)
STRANGE_PAGE = "Only the page this server serves may use it.\n"


def _name(netloc: str) -> str | None:
    """'my-host:8080' -> 'my-host'. None when it is not a plain host[:port]."""
    if not netloc or "@" in netloc or "/" in netloc:
        return None
    try:
        parts = urlsplit("//" + netloc)
        parts.port                       # raises on a port that is no number
        return parts.hostname
    except ValueError:
        return None


def known_names() -> set[str]:
    own = socket.gethostname().lower()
    names = {"localhost", own, own + ".local"}
    extra = _name(os.environ.get("KELED_REMOTE_HOST", "").strip())
    if extra:
        names.add(extra)
    return names


def is_known_host(host: str) -> bool:
    name = _name(host)
    if name is None:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return name in known_names()


def is_own_page(origin: str, host: str, scheme: str) -> bool:
    try:
        page = urlsplit(origin)
    except ValueError:
        return False
    # An https page in front of a plain http server is a proxy that ends TLS.
    # The other way round is a different server on the same machine.
    return page.scheme in (scheme, "https") and page.netloc.lower() == host.lower()


@web.middleware
async def only_own_page(request: web.Request, handler):
    if not is_known_host(request.host):
        return web.Response(status=403, text=STRANGE_NAME)
    origin = request.headers.get("Origin")
    if origin is None:
        allowed = request.path != "/ws"
    else:
        allowed = is_own_page(origin, request.host, request.scheme)
    if not allowed:
        return web.Response(status=403, text=STRANGE_PAGE)
    return await handler(request)


async def no_frames(request: web.Request, response: web.StreamResponse) -> None:
    """Keeps other websites from showing the page in a frame and lending it clicks."""
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
