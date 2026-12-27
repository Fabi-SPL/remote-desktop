"""
Who may talk to the server: only the page it serves itself.

A WebSocket is not covered by the browser's same-origin rule. A website open in
the same browser can open one to this machine, and the browser sends that
website's address along in the Origin header. The server has to read it.

  * Host    must be an address no website can point at this machine: an IP
            address, localhost, this machine's own name, or the name set in
            KELED_REMOTE_HOST. Without this, a website could point its own name
            here after it has loaded (DNS rebinding), and Origin and Host would
            agree. Checked on every request.
  * Origin  must be the address the request was sent to, whenever a browser
            sends one. The signaling socket needs one, because every browser
            sends it there. Without one, /diag still answers, but no other
            website can read the answer.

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
STRANGE_PAGE = (
    "Only the page this server serves may use it.\n"
    "A proxy in front of the server has to pass the Host header on unchanged.\n"
)


def _name(address: str) -> str | None:
    """'My-Host:8080' -> 'my-host'. None when there is no name in it."""
    try:
        name = urlsplit("//" + address).hostname
    except ValueError:
        return None
    return name.rstrip(".") if name else None


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def _as_sent(name: str) -> str:
    """Browsers send 'büro-pc' as 'xn--bro-pc-3ya'."""
    try:
        return name.encode("idna").decode()
    except UnicodeError:
        return name


def own_names() -> set[str]:
    own = _as_sent(socket.gethostname().lower())
    return {"localhost", own, own + ".local"}


def set_name() -> str | None:
    """The name in KELED_REMOTE_HOST. A whole address works too."""
    name = _name(os.environ.get("KELED_REMOTE_HOST", "").strip().split("://")[-1])
    return _as_sent(name) if name else None


def is_known_host(host: str) -> bool:
    name = _name(host)
    return name is not None and (
        _is_ip(name) or name in own_names() or name == set_name())


def is_own_page(origin: str, host: str, scheme: str) -> bool:
    try:
        page = urlsplit(origin)
    except ValueError:
        return False
    if page.netloc.lower() != host.lower():
        return False
    if page.scheme == scheme:
        return True
    # An https page in front of this server on plain http: a proxy that ends
    # TLS. Only under the name set for it. Under localhost or an IP address it
    # could be another server on this machine.
    name = _name(host)
    return (page.scheme == "https" and name == set_name()
            and name not in own_names() and not _is_ip(name))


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
