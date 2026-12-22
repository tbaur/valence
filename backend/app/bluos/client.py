# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Async HTTP calls to BluOS players.

Every call has a time limit and a size cap, and only goes to a home network address. A
compressed answer is refused, because a small one can unpack to gigabytes. A play path
copied from a player's menu must be one of ``PLAY_PATHS``.
"""

from __future__ import annotations

import asyncio
import xml.etree.ElementTree as ET
from collections import OrderedDict
from urllib.parse import quote, urlencode

import httpx

from app.bluos.models import PlayerStatus, SyncStatus, parse_status, parse_sync_status
from app.bluos.xml import XmlLimits, error_message, parse_xml
from app.endpoints import Endpoint, is_player_ip
from app.settings import Settings

PLAY_PATHS = frozenset({"/Add", "/Load", "/Play"})
REPEAT_STATES = {"queue": 0, "track": 1, "off": 2}
_ARTWORK_PATH = "/Artwork"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_PLAIN = {"Accept-Encoding": "identity"}
_MAX_LINK_LENGTH = 2000
# Track artwork changes with every song, so a small cache covers the songs a page shows.
_ARTWORK_CACHE_SIZE = 64
# An error document's text goes into the log, so a long one is cut short.
_MAX_DETAIL_LENGTH = 200
# A menu page comes from Apple through the player, so it may take longer than a status.
_BROWSE_SECONDS = 10.0


class PlayerError(Exception):
    """A player did not answer, or answered with an error.

    ``kind`` names the failure. ``detail`` says more: the HTTP status code and the
    error document's text, or the name of the timeout or transport error.
    """

    def __init__(self, endpoint: Endpoint, path: str, kind: str, detail: str = "") -> None:
        self.endpoint = endpoint
        self.path = path
        self.kind = kind
        self.detail = detail[:_MAX_DETAIL_LENGTH]
        super().__init__(f"{endpoint}{path}: {self.reason}")

    @property
    def reason(self) -> str:
        """The kind and the detail, for a run step: "http_status 500 ..."."""
        return f"{self.kind} {self.detail}".strip()


class BluOSClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None) -> None:
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(
            # Players are on the home network, so a proxy set for the internet is not for them.
            timeout=settings.device_timeout,
            follow_redirects=False,
            trust_env=False,
        )
        self._call_seconds = settings.device_timeout
        self._limits = XmlLimits(
            settings.max_xml_size, settings.max_xml_depth, settings.max_xml_elements
        )
        self._artwork: OrderedDict[tuple[Endpoint, str], str] = OrderedDict()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def read(
        self, endpoint: Endpoint, path: str, query: str = "", seconds: float | None = None
    ) -> ET.Element:
        """GET a document. Raises PlayerError when it is missing or an error document."""
        body = await self._get(endpoint, path, query, seconds)
        root = parse_xml(body, self._limits)
        if root is None:
            raise PlayerError(endpoint, path, "unparsed")
        if root.tag.lower() == "error":
            raise PlayerError(endpoint, path, "bluos_error", error_message(root))
        return root

    async def command(self, endpoint: Endpoint, path: str, query: str = "") -> None:
        """GET a control path. An empty body is a success, an error document is not."""
        body = await self._get(endpoint, path, query)
        if not body.strip():
            return
        root = parse_xml(body, self._limits)
        if root is None:
            raise PlayerError(endpoint, path, "unparsed")
        if root.tag.lower() == "error":
            raise PlayerError(endpoint, path, "bluos_error", error_message(root))

    async def sync_status(self, endpoint: Endpoint) -> SyncStatus:
        parsed = parse_sync_status(await self.read(endpoint, "/SyncStatus"), endpoint)
        if parsed is None:
            raise PlayerError(endpoint, "/SyncStatus", "unparsed")
        return parsed

    async def status(self, endpoint: Endpoint) -> PlayerStatus:
        parsed = parse_status(await self.read(endpoint, "/Status"))
        if parsed is None:
            raise PlayerError(endpoint, "/Status", "unparsed")
        return parsed

    async def add_follower(self, leader: Endpoint, follower: Endpoint) -> None:
        await self.command(leader, "/AddSlave", _follower_query(follower))

    async def remove_follower(self, leader: Endpoint, follower: Endpoint) -> None:
        await self.command(leader, "/RemoveSlave", _follower_query(follower))

    async def stop(self, endpoint: Endpoint) -> None:
        await self.command(endpoint, "/Stop")

    async def repeat(self, endpoint: Endpoint, mode: str) -> None:
        await self.command(endpoint, "/Repeat", f"state={REPEAT_STATES[mode]}")

    async def shuffle(self, endpoint: Endpoint, on: bool) -> None:
        await self.command(endpoint, "/Shuffle", f"state={1 if on else 0}")

    async def play_path(self, endpoint: Endpoint, path_and_query: str) -> None:
        """Send a play link that was copied from the player's own Browse menu."""
        path, _, query = path_and_query.partition("?")
        if not is_play_path(path):
            raise PlayerError(endpoint, path, "rejected", "not a play path")
        await self.command(endpoint, path, query)

    async def artwork_link(self, endpoint: Endpoint, path: str) -> str:
        """The https address that a player's ``/Artwork`` path redirects to, or "".

        ``/Status`` names the track artwork as a path on the player. The player answers it
        with a redirect to the service's own https image, which the page can load directly.
        """
        if not is_artwork_path(path):
            return ""
        key = (endpoint, path)
        if key in self._artwork:
            self._artwork.move_to_end(key)
            return self._artwork[key]
        link = await self._redirect_target(endpoint, path)
        if link:
            self._artwork[key] = link
            if len(self._artwork) > _ARTWORK_CACHE_SIZE:
                self._artwork.popitem(last=False)
        return link

    async def _redirect_target(self, endpoint: Endpoint, path_and_query: str) -> str:
        try:
            url = _url(endpoint, path_and_query)
            # Only the headers count. The body is not read, so its size does not matter.
            async with (
                asyncio.timeout(self._call_seconds),
                self._http.stream("GET", url) as response,
            ):
                if response.status_code not in _REDIRECTS:
                    return ""
                location: str = response.headers.get("location", "").strip()
        except (PlayerError, httpx.HTTPError, httpx.InvalidURL, OSError):
            return ""
        return location if is_https_link(location) else ""

    async def browse(self, endpoint: Endpoint, key: str) -> ET.Element:
        query = f"key={quote(key, safe='')}&withContextMenuItems=1"
        seconds = max(_BROWSE_SECONDS, self._call_seconds)
        return await self.read(endpoint, "/Browse", query, seconds)

    async def _get(
        self, endpoint: Endpoint, path: str, query: str, seconds: float | None = None
    ) -> bytes:
        """The body. httpx limits each read, so a limit on the whole call stops a player
        that sends a byte now and then. A player that is off fails at the connection, so
        that has the shorter limit even when the answer may take longer."""
        limit = seconds or self._call_seconds
        timeout = httpx.Timeout(limit, connect=self._call_seconds)
        url = _url(endpoint, f"{path}?{query}" if query else path)
        try:
            async with (
                asyncio.timeout(limit),
                self._http.stream("GET", url, headers=_PLAIN, timeout=timeout) as response,
            ):
                encoding = response.headers.get("content-encoding", "identity")
                if encoding.strip().lower() != "identity":
                    raise PlayerError(endpoint, path, "compressed", encoding)
                body = await self._capped_body(response)
                if response.status_code != 200:
                    detail = self._status_detail(response.status_code, body)
                    raise PlayerError(endpoint, path, "http_status", detail)
                if body is None:
                    raise PlayerError(endpoint, path, "too_large")
                return body
        except PlayerError:
            raise
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise PlayerError(endpoint, path, "timeout", type(exc).__name__) from exc
        except (httpx.HTTPError, httpx.InvalidURL, OSError) as exc:
            raise PlayerError(endpoint, path, "transport", type(exc).__name__) from exc

    async def _capped_body(self, response: httpx.Response) -> bytes | None:
        """The response body, or None when it is larger than the XML size cap."""
        chunks: list[bytes] = []
        total = 0
        async for chunk in response.aiter_bytes():
            total += len(chunk)
            if total > self._limits.max_size:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    def _status_detail(self, status: int, body: bytes | None) -> str:
        """The status code, then the error document's text when the player sent one.

        Seen live: a library read that Apple Music failed answers 500 with an error
        document that names Apple's own call and status.
        """
        root = parse_xml(body, self._limits) if body is not None else None
        if root is None or root.tag.lower() != "error":
            return str(status)
        return f"{status} {error_message(root)}".strip()


def _url(endpoint: Endpoint, path_and_query: str) -> str:
    """Every request goes through here, so none leaves the home network."""
    if not is_player_ip(endpoint.ip):
        raise PlayerError(endpoint, path_and_query, "rejected", "not a home network address")
    return f"{endpoint.base_url}{path_and_query}"


def is_play_path(path: str) -> bool:
    return path in PLAY_PATHS


def is_artwork_path(path_and_query: str) -> bool:
    path = path_and_query.partition("?")[0]
    return path == _ARTWORK_PATH and len(path_and_query) <= _MAX_LINK_LENGTH


def is_https_link(value: str) -> bool:
    return (
        value.startswith("https://")
        and len(value) <= _MAX_LINK_LENGTH
        and not any(character.isspace() for character in value)
    )


def _follower_query(follower: Endpoint) -> str:
    return urlencode({"slave": follower.ip, "port": str(follower.port)})
