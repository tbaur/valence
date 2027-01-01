# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Who may call Valence, and a request id for every call.

A client must be in the allowed networks. Behind a reverse proxy the client is the
address in X-Forwarded-For, and that header counts only from a trusted proxy. So a
client from outside is refused even when the proxy's own allow list is wrong. A proxy
that is not listed is refused, because its own address says nothing about its clients.

A browser on the home network can reach Valence, so a web page that someone
opens at home could use that browser to play a scene. Two checks stop it:

* A POST from another website is refused. A browser says where a POST comes from in
  Sec-Fetch-Site, or over plain http only in Origin. Shortcuts and curl send neither,
  and they are allowed.
* A request for an unknown host name is refused. A website can point its own name at
  this address, and the browser then treats its page and Valence as one site.

The two health checks answer any client. They read nothing from the players,
and a monitor in a container does not have an address on the home network.
"""

from __future__ import annotations

import logging
import time
import uuid
from ipaddress import IPv4Address, IPv4Network, ip_address
from typing import cast
from urllib.parse import urlsplit

from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.answers import error_answer
from app.logging import request_id_var

logger = logging.getLogger(__name__)

DENIED_MESSAGE = "Valence only answers on your home network."
HOST_MESSAGE = (
    "Valence does not know this address. Add its name to VALENCE_ALLOWED_HOSTS and restart."
)
PROXY_MESSAGE = (
    "Valence does not know this reverse proxy. "
    "Add its address to VALENCE_TRUSTED_PROXIES and restart."
)
CROSS_SITE_MESSAGE = "Valence ignored this request because it came from another website."
_REQUEST_ID_HEADER = b"x-request-id"
OPEN_PATHS = frozenset({"/v1/healthz", "/v1/readyz"})
# Nobody can register a name with these endings, so they never belong to a website.
_HOME_SUFFIXES = (".local", ".localhost", ".home.arpa", ".internal", ".lan")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_CLIENT_HEADER = b"x-forwarded-for"
# A proxy that sends one of these saw a client, so it must also say which.
_OTHER_PROXY_HEADERS = (b"forwarded", b"x-real-ip", b"x-forwarded-proto", b"x-forwarded-host")
UNKNOWN_CLIENT = "unknown"
_SECURITY_HEADERS = (
    (
        b"content-security-policy",
        # Cover art comes from the music service's own https servers.
        b"default-src 'self'; img-src 'self' https:; object-src 'none'; "
        b"base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    ),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
)
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class AccessMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        allowed: list[IPv4Network],
        trusted_proxies: list[IPv4Network],
        allowed_hosts: frozenset[str] = frozenset(),
    ) -> None:
        self.app = app
        self.allowed = allowed
        self.allowed_hosts = allowed_hosts
        self.trusted_proxies = trusted_proxies

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = uuid.uuid4().hex[:12]
        token = request_id_var.set(request_id)
        try:
            client = client_address(scope, self.trusted_proxies)
            status = 500
            started = time.monotonic()

            async def send_with_id(message: Message) -> None:
                nonlocal status
                if message["type"] == "http.response.start":
                    status = int(message["status"])
                    headers = list(message.get("headers", []))
                    headers.append((_REQUEST_ID_HEADER, request_id.encode()))
                    headers.extend(_SECURITY_HEADERS)
                    message["headers"] = headers
                await send(message)

            refusal = self._refusal(scope, client)
            if refusal is not None:
                event, message = refusal
                logger.warning(event, extra={"client": client, "http_path": scope["path"]})
                await self._answer(scope, message, 403)(scope, receive, send_with_id)
                _log_request(scope, client, status, started)
                return

            has_answered = False

            async def send_and_note(message: Message) -> None:
                nonlocal has_answered
                has_answered = True
                await send_with_id(message)

            try:
                await self.app(scope, receive, send_and_note)
            except Exception:
                # Answered here, inside the request, so the log line and the answer have its id.
                logger.exception("unhandled_error", extra={"http_path": scope["path"]})
                if has_answered:
                    raise
                await self._answer(scope, "Unexpected error.", 500)(scope, receive, send_with_id)
            finally:
                _log_request(scope, client, status, started)
        finally:
            request_id_var.reset(token)

    @staticmethod
    def _answer(scope: Scope, message: str, status: int) -> Response:
        wants_json = "application/json" in _header(scope, b"accept")
        return error_answer(message, status, wants_json=wants_json)

    def _refusal(self, scope: Scope, client: str) -> tuple[str, str] | None:
        """The log event and the answer when this request is refused, otherwise None."""
        if scope["path"] in OPEN_PATHS and scope.get("method") in ("GET", "HEAD"):
            return None
        if not is_allowed(client, self.allowed):
            return "access_denied", DENIED_MESSAGE
        if is_unlisted_proxy(scope, self.trusted_proxies):
            return "proxy_denied", PROXY_MESSAGE
        if not is_known_host(_header(scope, b"host"), self.allowed_hosts):
            return "host_denied", HOST_MESSAGE
        if _is_cross_site(scope):
            return "cross_site_denied", CROSS_SITE_MESSAGE
        return None


def _log_request(scope: Scope, client: str, status: int, started: float) -> None:
    """POSTs change the players, so they log at INFO. Page reads log at DEBUG."""
    method = str(scope.get("method", ""))
    logger.log(
        logging.INFO if method == "POST" else logging.DEBUG,
        "request_done",
        extra={
            "http_method": method,
            "http_path": scope["path"],
            "http_status": status,
            "client": client,
            "duration_ms": int((time.monotonic() - started) * 1000),
        },
    )


def client_address(scope: Scope, trusted_proxies: list[IPv4Network]) -> str:
    """The client: the peer, or the address that a trusted proxy says it saw.

    A proxy adds the address it saw at the end, so only the last entry of the last header
    is its own. The ones before it can come from the client.
    """
    peer = _peer(scope)
    if not _in_networks(peer, trusted_proxies):
        return peer
    forwarded = [value for name, value in scope.get("headers", []) if name == _CLIENT_HEADER]
    if forwarded:
        return cast(bytes, forwarded[-1]).decode("latin-1").split(",")[-1].strip()
    if any(_header(scope, name) for name in _OTHER_PROXY_HEADERS):
        logger.warning("proxy_sent_no_client", extra={"client": peer})
        return UNKNOWN_CLIENT
    return peer


def is_unlisted_proxy(scope: Scope, trusted_proxies: list[IPv4Network]) -> bool:
    """True when a peer passes a request on and is no trusted proxy. Phones and browsers do
    not send these headers."""
    return not _in_networks(_peer(scope), trusted_proxies) and any(
        name == _CLIENT_HEADER or name in _OTHER_PROXY_HEADERS
        for name, _value in scope.get("headers", [])
    )


def _peer(scope: Scope) -> str:
    return str((scope.get("client") or ("", 0))[0])


def _header(scope: Scope, name: bytes) -> str:
    for key, value in scope.get("headers", []):
        if key == name:
            return cast(bytes, value).decode("latin-1").strip()
    return ""


def _is_cross_site(scope: Scope) -> bool:
    """True for a browser POST that does not come from the Valence page.

    Browsers send Sec-Fetch-Site only over https and to this machine itself, so over
    plain http the Origin header decides. same-site is another host on the same
    registrable domain, and it is refused.
    """
    if scope.get("method") not in _UNSAFE_METHODS:
        return False
    site = _header(scope, b"sec-fetch-site").lower()
    if site:
        return site not in ("same-origin", "none")
    origin = _header(scope, b"origin")
    return bool(origin) and not is_same_origin(origin, _header(scope, b"host"))


def is_same_origin(origin: str, host: str) -> bool:
    """True when ``origin`` names the host and port that were asked. Browsers leave the
    default port out of both headers."""
    try:
        page = urlsplit(origin)
        asked = urlsplit(f"//{host}")
        default = _DEFAULT_PORTS.get(page.scheme)
        ports_match = (page.port or default) == (asked.port or default)
    except ValueError:
        return False
    return bool(page.hostname) and page.hostname == asked.hostname and ports_match


def is_known_host(host: str, allowed: frozenset[str]) -> bool:
    """True for an address, a name that only exists at home, or a name in ``allowed``.

    Any other name could belong to a website that points it at this machine.
    """
    try:
        name = (urlsplit(f"//{host}").hostname or "").rstrip(".")
    except ValueError:
        return False
    if not name:
        return False
    if name in allowed or "." not in name or name.endswith(_HOME_SUFFIXES):
        return True
    try:
        ip_address(name)
    except ValueError:
        return False
    return True


def is_allowed(client: str, allowed: list[IPv4Network]) -> bool:
    address = _ipv4(client)
    return address is not None and (
        address.is_loopback or any(address in network for network in allowed)
    )


def _in_networks(value: str, networks: list[IPv4Network]) -> bool:
    address = _ipv4(value)
    return address is not None and any(address in network for network in networks)


def _ipv4(value: str) -> IPv4Address | None:
    """The IPv4 address. ``::1`` is this machine too, and an IPv6 socket writes an IPv4
    peer as ``::ffff:`` and the address."""
    try:
        address = ip_address(value)
    except ValueError:
        return None
    if isinstance(address, IPv4Address):
        return address
    return IPv4Address("127.0.0.1") if address.is_loopback else address.ipv4_mapped
