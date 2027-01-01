# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import asyncio
import gzip
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest

from app.bluos.client import BluOSClient, PlayerError
from app.bluos.xml import clean_links
from app.endpoints import Endpoint
from app.play.engine import Engine
from app.settings import Settings
from tests.fakes import APPLE_MUSIC_ERROR, FakeHouse

PLAYER = Endpoint("192.168.1.10")
APPLE_MESSAGE = "Apple Music API /v1/me/library/playlists: HTTP 500"


async def _error_from(settings: Settings, status: int, body: bytes) -> PlayerError:
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        client = BluOSClient(settings, http)
        with pytest.raises(PlayerError) as caught:
            await client.read(PLAYER, "/Browse")
    return caught.value


@pytest.mark.parametrize(
    ("status", "body", "kind", "detail"),
    [
        (500, APPLE_MUSIC_ERROR, "http_status", f"500 {APPLE_MESSAGE}"),
        (503, "", "http_status", "503"),
        (502, "<html><body>Bad gateway</body></html>", "http_status", "502"),
        (404, "not xml", "http_status", "404"),
        (200, APPLE_MUSIC_ERROR, "bluos_error", APPLE_MESSAGE),
        (200, "<error>Unable to play</error>", "bluos_error", "Unable to play"),
        (
            500,
            '<?xml version="1.0" encoding="bogus"?><error>x</error>',
            "http_status",
            "500",
        ),
        (
            200,
            "<error><code>42</code><message>Rate limited</message></error>",
            "bluos_error",
            "42 Rate limited",
        ),
        (
            500,
            "<error>Failed to open https://example.com/stream?token=test-token now</error>",
            "http_status",
            "500 Failed to open https://example.com/stream now",
        ),
        (
            200,
            "<error>Failed: https://user:test-token@example.com/a/b#part</error>",
            "bluos_error",
            "Failed: https://example.com/a/b",
        ),
    ],
)
async def test_a_player_error_carries_the_status_and_the_error_text(
    settings: Settings, status: int, body: str, kind: str, detail: str
) -> None:
    error = await _error_from(settings, status, body.encode())
    assert (error.kind, error.detail) == (kind, detail)
    assert error.reason == f"{kind} {detail}"


async def test_an_oversized_error_body_keeps_only_the_status(settings: Settings) -> None:
    body = b"<error>" + b"x" * settings.max_xml_size + b"</error>"
    error = await _error_from(settings, 500, body)
    assert (error.kind, error.detail) == ("http_status", "500")


async def test_an_oversized_document_is_still_refused(settings: Settings) -> None:
    body = b"<browse>" + b"x" * settings.max_xml_size + b"</browse>"
    error = await _error_from(settings, 200, body)
    assert error.kind == "too_large"


# What a player can send, and what must not get through.


class Body(httpx.AsyncByteStream):
    """A body that arrives in the given pieces, with a pause before each."""

    def __init__(self, *pieces: bytes, pause: float = 0.0) -> None:
        self.pieces = pieces
        self.pause = pause
        self.sent = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for piece in self.pieces:
            await asyncio.sleep(self.pause)
            self.sent += 1
            yield piece


@asynccontextmanager
async def answering(
    settings: Settings, response: Callable[[], httpx.Response]
) -> AsyncIterator[BluOSClient]:
    transport = httpx.MockTransport(lambda _request: response())
    async with httpx.AsyncClient(transport=transport) as http:
        yield BluOSClient(settings, http)


async def test_a_player_that_answers_drop_by_drop_runs_out_of_time(settings: Settings) -> None:
    """Each read is quick, so only a limit on the whole call ends it."""
    slow = settings.model_copy(update={"device_timeout": 0.1})
    body = Body(*([b"<status>"] * 200), pause=0.02)
    async with answering(slow, lambda: httpx.Response(200, stream=body)) as client:
        with pytest.raises(PlayerError) as caught:
            await asyncio.wait_for(client.status(PLAYER), 2)
    assert caught.value.kind == "timeout"


@pytest.mark.parametrize("encoding", ["gzip", "gzip, gzip", "br"])
async def test_a_compressed_answer_is_refused_unread(settings: Settings, encoding: str) -> None:
    """A few kilobytes can unpack to gigabytes before a limit on the size sees them."""
    body = Body(gzip.compress(b"<SyncStatus/>"))

    def compressed() -> httpx.Response:
        return httpx.Response(200, headers={"content-encoding": encoding}, stream=body)

    async with answering(settings, compressed) as client:
        with pytest.raises(PlayerError) as caught:
            await client.sync_status(PLAYER)
    assert (caught.value.kind, caught.value.detail) == ("compressed", encoding)
    assert body.sent == 0


async def test_players_are_asked_for_plain_answers_and_given_time_to_send_them(
    settings: Settings,
) -> None:
    asked: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return httpx.Response(200, headers={"content-encoding": "identity"}, content=b"<browse/>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        await BluOSClient(settings, http).browse(PLAYER, "key")
    assert asked[0].headers["accept-encoding"] == "identity"
    # A menu may take long to come. A player that is off does not get that time.
    assert asked[0].extensions["timeout"] == {
        "connect": settings.device_timeout,
        "read": 10.0,
        "write": 10.0,
        "pool": 10.0,
    }


async def test_artwork_that_is_not_a_redirect_has_no_link(settings: Settings) -> None:
    async with answering(settings, lambda: httpx.Response(200, content=b"x")) as client:
        assert await client.artwork_link(PLAYER, "/Artwork?x=1") == ""


async def test_only_its_own_connections_are_closed(settings: Settings) -> None:
    async with httpx.AsyncClient() as shared:
        await BluOSClient(settings, shared).aclose()
        assert not shared.is_closed
    own = BluOSClient(settings)
    await own.aclose()
    assert own._http.is_closed


async def test_artwork_reads_only_the_headers(settings: Settings) -> None:
    body = Body(*([b"x" * 1024] * 100))

    def redirect() -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://example.com/a.jpg"}, stream=body)

    async with answering(settings, redirect) as client:
        assert await client.artwork_link(PLAYER, "/Artwork?x=1") == "https://example.com/a.jpg"
    assert body.sent == 0


async def test_artwork_only_comes_from_a_player_and_an_https_link(settings: Settings) -> None:
    asked: list[str] = []

    def to(link: str) -> Callable[[], httpx.Response]:
        def answer() -> httpx.Response:
            asked.append(link)
            return httpx.Response(301, headers={"location": link})

        return answer

    async with answering(settings, to("https://example.com/a.jpg")) as client:
        assert await client.artwork_link(Endpoint("127.0.0.1"), "/Artwork?x=1") == ""
        assert await client.artwork_link(PLAYER, "/Reboot?x=1") == ""
    assert asked == []
    for link in ("http://example.com/a.jpg", "https://example.com/a b", "/relative"):
        async with answering(settings, to(link)) as client:
            assert await client.artwork_link(PLAYER, "/Artwork?x=1") == ""


async def test_player_calls_ignore_a_proxy_for_the_internet(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://192.168.1.250:3128")
    client = BluOSClient(settings)
    try:
        assert client._http._mounts == {}
        assert client._http.follow_redirects is False
    finally:
        await client.aclose()


async def test_only_play_links_are_sent(engine: Engine, house: FakeHouse) -> None:
    house.calls.clear()
    for path in (
        "/Reboot",
        "/AddSlave?slave=192.168.1.11",
        "//evil.example.com/Play",
        "/Play/../x",
    ):
        with pytest.raises(PlayerError, match="not a play path"):
            await engine.client.play_path(PLAYER, path)
    assert house.calls == []


async def test_a_menu_page_gets_more_time_than_a_status(settings: Settings) -> None:
    """Apple Music answers through the player, and httpx has a limit of its own for each read."""
    limits: dict[str, dict[str, float]] = {}

    def answer(request: httpx.Request) -> httpx.Response:
        limits[request.url.path] = request.extensions["timeout"]
        return httpx.Response(200, content=b"<browse/>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        client = BluOSClient(settings, http)
        await client.browse(PLAYER, "AppleMusic:x")
        await client.command(PLAYER, "/Stop")
    assert limits["/Browse"]["read"] == 10.0
    assert limits["/Stop"]["read"] == settings.device_timeout


@pytest.mark.parametrize(
    ("link", "logged"),
    [
        ("https://user:p@ss@example.com/x?token=1", "https://example.com/x"),
        ("https://example.com/a@b", "https://example.com/a@b"),
        ("https://example.com?mail=a@b", "https://example.com"),
        ("no link, a@b", "no link, a@b"),
    ],
)
def test_a_logged_link_has_no_password(link: str, logged: str) -> None:
    assert clean_links(link) == logged


def test_a_long_text_is_cleaned_at_once() -> None:
    """Any device can answer with a long error, and nothing else runs while it is cleaned."""
    text = "a." * 50_000
    started = time.process_time()
    assert clean_links(text) == text
    # It takes a few milliseconds. A pattern that starts over at each word takes over 10 s.
    assert time.process_time() - started < 2


@pytest.mark.parametrize(
    ("body", "kind", "detail"),
    [
        (b"not xml", "unparsed", ""),
        (b"<error>Not now</error>", "bluos_error", "Not now"),
    ],
)
async def test_an_answer_that_is_no_success(
    settings: Settings, body: bytes, kind: str, detail: str
) -> None:
    async with answering(settings, lambda: httpx.Response(200, content=body)) as client:
        for call in (client.stop(PLAYER), client.status(PLAYER)):
            with pytest.raises(PlayerError) as caught:
                await call
            assert (caught.value.kind, caught.value.detail) == (kind, detail)


async def test_a_command_may_answer_nothing_and_a_read_may_not(settings: Settings) -> None:
    async with answering(settings, lambda: httpx.Response(200, content=b" ")) as client:
        await client.stop(PLAYER)
        with pytest.raises(PlayerError, match="unparsed"):
            await client.status(PLAYER)


async def test_a_document_of_another_kind_is_refused(settings: Settings) -> None:
    async with answering(settings, lambda: httpx.Response(200, content=b"<browse/>")) as client:
        for call in (client.sync_status(PLAYER), client.status(PLAYER)):
            with pytest.raises(PlayerError, match="unparsed"):
                await call


async def test_artwork_links_are_remembered_and_the_oldest_forgotten(settings: Settings) -> None:
    asked = 0

    def redirect() -> httpx.Response:
        nonlocal asked
        asked += 1
        return httpx.Response(301, headers={"location": "https://example.com/a.jpg"})

    async with answering(settings, redirect) as client:
        for number in [*range(64), 0, 64]:
            await client.artwork_link(PLAYER, f"/Artwork?id={number}")
        assert asked == 65
        # 1 was the oldest when 64 came, because 0 had just been used.
        await client.artwork_link(PLAYER, "/Artwork?id=0")
        assert asked == 65
        await client.artwork_link(PLAYER, "/Artwork?id=1")
        assert asked == 66
