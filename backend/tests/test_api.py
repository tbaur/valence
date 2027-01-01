# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, MutableMapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from starlette.types import Receive, Scope, Send

from app import main as main_module
from app.api.access import (
    CROSS_SITE_MESSAGE,
    DENIED_MESSAGE,
    PROXY_MESSAGE,
    AccessMiddleware,
    client_address,
    is_allowed,
    is_known_host,
    is_same_origin,
)
from app.apple_music.catalog import Snapshot
from app.config.models import SourceRef, ValenceConfig
from app.discovery import directory as directory_module
from app.endpoints import Endpoint
from app.main import create_app
from app.play.errors import RunFailure
from app.runtime import Runtime, open_runtime
from app.settings import Settings
from tests.conftest import EngineFactory
from tests.fakes import SCENE_A, SCENE_GONE, STOP_ALL, FakeHouse

LAN_CLIENT = "198.51.100.20"


@pytest.fixture
def app(runtime: Runtime, settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def factory(_settings: Settings, _config: ValenceConfig) -> AsyncIterator[Runtime]:
        yield runtime

    return create_app(settings, runtime.engine.config, factory)


@pytest.fixture
def nothing_in_the_background(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app also scans and reads the library on its own. Without that, a test can count calls."""

    async def nothing(_runtime: Runtime) -> None:
        return None

    monkeypatch.setattr(main_module, "_background", nothing)


@pytest.fixture
async def api(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=(LAN_CLIENT, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            yield c


async def test_play_success_is_204_with_no_body(
    api: httpx.AsyncClient, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.api.access"):
        response = await api.post(f"/v1/play/{SCENE_A}")
    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["x-request-id"]
    assert house.group("Zone One")
    logged = [r for r in caplog.records if r.getMessage() == "request_done"]
    assert len(logged) == 1
    fields = vars(logged[0])
    assert (fields["http_status"], fields["client"]) == (204, LAN_CLIENT)


async def test_play_failure_is_one_plain_line(api: httpx.AsyncClient) -> None:
    response = await api.post(f"/v1/play/{SCENE_GONE}")
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "Gone is no longer in your library."


async def test_json_when_asked(api: httpx.AsyncClient) -> None:
    ok = await api.post(f"/v1/play/{SCENE_A}", headers={"accept": "application/json"})
    assert ok.status_code == 200 and ok.json()["leader"] == "Zone One"
    bad = await api.post(f"/v1/play/{SCENE_GONE}", headers={"accept": "application/json"})
    assert bad.json()["code"] == 422 and bad.json()["request_id"]


async def test_unknown_and_malformed_ids_are_404(api: httpx.AsyncClient) -> None:
    for item in ("zzzzzzzz", "k7m2q9x", "K7M2Q9XW"):
        response = await api.post(f"/v1/play/{item}")
        assert response.status_code == 404
    assert (await api.post("/v1/actions/zzzzzzzz")).status_code == 404
    assert (await api.post("/v1/scenes/zzzzzzzz/check")).status_code == 404


async def test_get_cannot_play(api: httpx.AsyncClient, house: FakeHouse) -> None:
    for method in ("GET", "HEAD"):
        response = await api.request(method, f"/v1/play/{SCENE_A}")
        assert (response.status_code, response.headers["allow"]) == (405, "POST")
    assert house.commands("/Add") == []


async def test_trying_a_listed_source_plays_it_with_scene_defaults(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    await api.get("/v1/sources")
    response = await api.post(
        "/v1/try/playlist/p.AAAAAAAAAA1", headers={"accept": "application/json"}
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["name"], body["leader"], body["kind"]) == ("Try Playlist A", "Zone One", "try")
    assert (body["source_kind"], body["group"]) == ("playlist", "house")
    assert house.commands("/Add")[0][2]["shuffle"] == ["1"]
    station = await api.post("/v1/try/station/ra.1000000001?group=house")
    assert station.status_code == 204


async def test_try_plays_a_listed_album_and_not_one_that_only_has_a_shape(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    await api.get("/v1/sources")
    missing = await api.post("/v1/try/album/l.0000009")
    assert missing.status_code == 404
    assert house.commands("/Add", "/Load", "/Play") == []
    listed = await api.post("/v1/try/album/l.0000001", headers={"accept": "application/json"})
    assert listed.status_code == 200
    assert listed.json()["source_kind"] == "album"
    assert house.commands("/Add")[-1][2]["albumid"] == ["l.0000001"]
    assert house.commands("/Shuffle")[-1][2]["state"] == ["0"]


async def test_trying_an_unlisted_source_or_group_plays_nothing(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    await api.get("/v1/sources")
    not_listed = "This source is no longer listed. Read the list again."
    for path, message in (
        ("/v1/try/playlist/p.ZZZZZZZZZZ9", not_listed),
        ("/v1/try/album/p.AAAAAAAAAA1", not_listed),
        ("/v1/try/playlist/bad%20id", not_listed),
        (
            "/v1/try/playlist/p.AAAAAAAAAA1?group=nope",
            "The Valence config has no group named nope.",
        ),
    ):
        answer = await api.post(path)
        assert (answer.status_code, answer.text) == (404, message)
    assert (await api.get("/v1/try/playlist/p.AAAAAAAAAA1")).status_code == 405
    assert house.commands("/Add", "/Load", "/Play") == []


async def test_action_route(api: httpx.AsyncClient) -> None:
    assert (await api.post(f"/v1/actions/{STOP_ALL}")).status_code == 204


async def until(is_done: Callable[[], bool]) -> None:
    async with asyncio.timeout(3):
        while not is_done():  # noqa: ASYNC110 - the app sets no event for this
            await asyncio.sleep(0.005)


async def test_a_start_with_cached_rooms_still_scans(app: FastAPI, runtime: Runtime) -> None:
    scans = runtime.engine.directory.scans
    async with app.router.lifespan_context(app):
        await until(lambda: runtime.engine.directory.scans > scans)


async def test_a_start_that_finds_no_rooms_looks_again_soon(
    make_engine: EngineFactory,
    house: FakeHouse,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also with the rule that a scan from the last minute is recent enough."""
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    monkeypatch.setattr(main_module, "_EMPTY_SCAN_RETRY_SECONDS", 0.01)
    for player in house.players.values():
        player.down = True
    runtime = Runtime(settings, make_engine(house))
    directory, catalog = runtime.engine.directory, runtime.engine.catalog

    @asynccontextmanager
    async def factory(_settings: Settings, _config: ValenceConfig) -> AsyncIterator[Runtime]:
        yield runtime

    app = create_app(settings, runtime.engine.config, factory)
    async with app.router.lifespan_context(app):
        await until(lambda: directory.scans >= 3)
        assert not directory.has_rooms
        for player in house.players.values():
            player.down = False
        await until(lambda: directory.has_present_rooms)
        # The first list of music comes with the players, not ten minutes later.
        await until(lambda: bool(catalog.snapshot.sources))
    assert main_module._next_scan_seconds(runtime) == settings.scan_interval_seconds


async def test_a_house_that_went_silent_is_looked_for_soon(runtime: Runtime) -> None:
    rooms = runtime.engine.store.rooms()
    runtime.engine.store.replace_rooms([r.model_copy(update={"missing": True}) for r in rooms])
    assert main_module._next_scan_seconds(runtime) == main_module._EMPTY_SCAN_RETRY_SECONDS == 30


async def test_the_first_answer_waits_for_the_first_scan(
    make_engine: EngineFactory, house: FakeHouse, settings: Settings
) -> None:
    runtime = Runtime(settings, make_engine(house))

    @asynccontextmanager
    async def factory(_settings: Settings, _config: ValenceConfig) -> AsyncIterator[Runtime]:
        yield runtime

    app = create_app(settings, runtime.engine.config, factory)
    async with app.router.lifespan_context(app):
        assert runtime.engine.directory.has_present_rooms


async def test_closing_the_runtime_ends_a_scan(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def endless(*_args: object) -> list[Endpoint]:
        await asyncio.Event().wait()
        return []

    monkeypatch.setattr(asyncio, "to_thread", endless)
    async with open_runtime(settings, ValenceConfig()) as opened:
        opened.engine.directory.scan_soon()
        task = opened.engine.directory._scan_task
        await asyncio.sleep(0)
    assert task is not None and task.cancelled()


async def test_opening_a_play_link_in_a_browser_explains_and_plays_nothing(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    for path in (f"/v1/play/{SCENE_A}", f"/v1/actions/{STOP_ALL}"):
        response = await api.get(path)
        assert response.status_code == 405
        assert response.headers["allow"] == "POST"
        assert "POST" in response.text
    assert house.commands("/Add", "/Play", "/Stop", "/AddSlave", "/RemoveSlave") == []


async def test_a_wrong_method_or_path_answers_one_plain_line(api: httpx.AsyncClient) -> None:
    unknown = await api.post("/v1/")
    assert (unknown.status_code, unknown.text) == (404, "Not found")
    wrong_method = await api.put(f"/v1/play/{SCENE_A}")
    assert wrong_method.status_code == 405
    assert wrong_method.headers["allow"] == "POST"
    assert "POST" in wrong_method.text
    # A Shortcut whose link is cut short does send a POST, so it must not be told to.
    for cut_short in ("/v1/play/", "/v1/play", f"/v1/play/{SCENE_A}/"):
        answer = await api.post(cut_short)
        assert (answer.status_code, answer.text) == (404, "Not found")


async def test_the_first_scenes_read_has_source_names(api: httpx.AsyncClient) -> None:
    scenes = {scene["id"]: scene for scene in (await api.get("/v1/scenes")).json()}
    assert scenes[SCENE_A]["source_name"] == "Playlist A"
    assert scenes[SCENE_A]["catalog_loaded"] is True


async def test_read_routes(api: httpx.AsyncClient) -> None:
    scenes = (await api.get("/v1/scenes")).json()
    assert {scene["id"] for scene in scenes} >= {SCENE_A, SCENE_GONE}
    sources = (await api.get("/v1/sources", params={"kind": "playlist", "q": "playlist a"})).json()
    assert [s["id"] for s in sources["sources"]] == ["p.AAAAAAAAAA1"]
    rooms = (await api.get("/v1/rooms")).json()["rooms"]
    assert "Zone One" in {room["name"] for room in rooms}
    groups = (await api.get("/v1/groups")).json()
    assert (groups[0]["key"], groups[0]["leaders"]) == ("house", ["Zone One", "Zone Two"])
    actions = (await api.get("/v1/actions")).json()
    assert {a["do"] for a in actions} == {"stop-all", "break-all", "add-rooms", "remove-rooms"}
    check = (await api.post(f"/v1/scenes/{SCENE_A}/check")).json()
    assert check["ok"] and check["problems"] == check["notes"] == []
    await api.post(f"/v1/play/{SCENE_A}")
    assert (await api.get("/v1/runs")).json()[0]["target_id"] == SCENE_A
    assert (await api.get("/v1/healthz")).json()["status"] == "ok"
    assert (await api.get("/v1/readyz")).status_code == 200


async def test_a_cross_site_post_plays_nothing(api: httpx.AsyncClient, house: FakeHouse) -> None:
    response = await api.post(f"/v1/play/{SCENE_A}", headers={"sec-fetch-site": "cross-site"})
    assert response.status_code == 403
    assert response.text == "Valence ignored this request because it came from another website."
    assert house.commands("/Add", "/Load", "/Play") == []
    assert (
        await api.get("/v1/scenes", headers={"sec-fetch-site": "cross-site"})
    ).status_code == 200
    assert (
        await api.post(f"/v1/play/{SCENE_A}", headers={"sec-fetch-site": "same-origin"})
    ).status_code == 204
    same_site = await api.post(f"/v1/play/{SCENE_A}", headers={"sec-fetch-site": "same-site"})
    assert same_site.status_code == 403


async def test_a_post_from_another_origin_plays_nothing(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    """Over plain http a browser sends Origin and leaves Sec-Fetch-Site out."""
    for origin in ("http://evil.example.com", "http://valence.test:8080", "null"):
        response = await api.post(f"/v1/play/{SCENE_A}", headers={"origin": origin})
        assert response.status_code == 403, origin
        assert response.text == CROSS_SITE_MESSAGE
    assert house.commands("/Add", "/Load", "/Play", "/AddSlave") == []
    own = await api.post(f"/v1/play/{SCENE_A}", headers={"origin": "http://valence.test"})
    assert own.status_code == 204


@pytest.mark.parametrize(
    ("origin", "host", "is_same"),
    [
        ("https://valence.example.com", "valence.example.com", True),
        ("https://VALENCE.example.com", "valence.example.com:443", True),
        ("http://192.168.1.5:8785", "192.168.1.5:8785", True),
        ("http://[2001:db8::1]:8785", "[2001:db8::1]:8785", True),
        ("https://valence.example.com:8443", "valence.example.com:8443", True),
        ("https://valence.example.com:8443", "valence.example.com", False),
        ("http://192.168.1.5:9000", "192.168.1.5", False),
        ("http://192.168.1.5:9000", "192.168.1.5:8785", False),
        ("https://valence.example.com.evil.example.net", "valence.example.com", False),
        ("null", "valence.example.com", False),
        ("https://valence.example.com:port", "valence.example.com", False),
        ("https://valence.example.com", "", False),
    ],
)
def test_same_origin(origin: str, host: str, is_same: bool) -> None:
    assert is_same_origin(origin, host) is is_same


async def test_a_name_that_is_not_allowed_reads_and_plays_nothing(
    api: httpx.AsyncClient, house: FakeHouse
) -> None:
    """A website can point its own name at this address, and then it is "same-origin"."""
    headers = {"host": "evil.example.com", "sec-fetch-site": "same-origin"}
    read = await api.get("/v1/rooms", headers=headers)
    assert read.status_code == 403
    assert "VALENCE_ALLOWED_HOSTS" in read.text and "Zone One" not in read.text
    assert (await api.post(f"/v1/play/{SCENE_A}", headers=headers)).status_code == 403
    assert (await api.get("/", headers=headers)).status_code == 403
    assert house.commands("/Add", "/Load", "/Play") == []
    # A monitor may reach the health checks under any name.
    assert (await api.get("/v1/healthz", headers=headers)).status_code == 200


@pytest.mark.parametrize(
    ("host", "is_allowed_name"),
    [
        ("127.0.0.1:8785", True),
        ("192.168.1.5", True),
        ("[2001:db8::1]:8785", True),
        ("localhost:8785", True),
        ("server", True),
        ("player-1.local", True),
        ("Player-1.LOCAL.:8785", True),
        ("server.home.arpa", True),
        ("server.lan", True),
        ("server.internal", True),
        ("server.localhost", True),
        ("valence.example.com", True),
        ("Valence.Example.com:443", True),
        ("other.example.com", False),
        ("local.example.com", False),
        ("notlocal", True),
        ("evil-local.example.net", False),
        ("", False),
        ("[broken", False),
    ],
)
def test_host_names(host: str, is_allowed_name: bool) -> None:
    assert is_known_host(host, frozenset({"valence.example.com"})) is is_allowed_name


def test_allowed_hosts_are_names_without_a_scheme_or_port() -> None:
    settings = Settings(allowed_hosts=" Valence.example.com, music.example.net ")
    assert settings.allowed_host_names() == {"valence.example.com", "music.example.net"}
    for bad in ("https://valence.example.com", "valence.example.com:443", "*.example.com", "a b"):
        with pytest.raises(ValidationError, match="allowed_hosts"):
            Settings(allowed_hosts=bad)


async def test_clients_outside_the_lan_are_refused(app: FastAPI) -> None:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=("203.0.113.50", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            response = await c.post(f"/v1/play/{SCENE_A}")
    assert response.status_code == 403
    assert response.text == "Valence only answers on your home network."


async def test_a_monitor_outside_the_lan_can_read_only_the_health_checks(app: FastAPI) -> None:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=("203.0.113.50", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            assert (await c.get("/v1/healthz")).status_code == 200
            assert (await c.get("/v1/readyz")).status_code == 200
            assert (await c.get("/v1/groups")).status_code == 403
            assert (await c.post("/v1/healthz")).status_code == 403


def test_an_ipv6_network_is_refused_at_start(settings: Settings) -> None:
    with pytest.raises(ValidationError, match="not an IPv4 network"):
        Settings(allowed_networks="2001:db8::/32")


def test_forwarded_for_counts_only_from_a_trusted_proxy(settings: Settings) -> None:
    trusted = settings.trusted_proxy_list()
    via_nginx = {
        "client": ("127.0.0.1", 1),
        "headers": [(b"x-forwarded-for", b"203.0.113.50, 198.51.100.20")],
    }
    assert client_address(via_nginx, trusted) == "198.51.100.20"
    spoofed = {"client": ("203.0.113.50", 1), "headers": [(b"x-forwarded-for", b"127.0.0.1")]}
    assert client_address(spoofed, trusted) == "203.0.113.50"
    allowed = settings.allowed_network_list()
    assert is_allowed("127.0.0.1", allowed)
    assert is_allowed("198.51.100.20", allowed)
    assert not is_allowed("203.0.113.50", allowed)
    assert not is_allowed("not an address", allowed)


def test_ipv6_and_proxy_headers_do_not_open_the_door(settings: Settings) -> None:
    trusted, allowed = settings.trusted_proxy_list(), settings.allowed_network_list()

    def client(peer: str, *headers: tuple[bytes, bytes]) -> str:
        scope = {"type": "http", "client": (peer, 1), "headers": list(headers)}
        return client_address(scope, trusted)

    outside = b"203.0.113.50"
    # Some proxies add a header of their own after the one that the client sent.
    two = client("127.0.0.1", (b"x-forwarded-for", b"127.0.0.1"), (b"x-forwarded-for", outside))
    assert two == "203.0.113.50"
    # The proxy may connect over IPv6, or through an IPv6 socket.
    for peer in ("::1", "::ffff:127.0.0.1"):
        assert client(peer, (b"x-forwarded-for", outside)) == "203.0.113.50"
    # A proxy that hides the client must not make everybody look like this machine.
    for name in (b"forwarded", b"x-real-ip", b"x-forwarded-proto", b"x-forwarded-host"):
        hidden = client("127.0.0.1", (name, outside))
        assert hidden == "unknown" and not is_allowed(hidden, allowed)
    assert is_allowed(client("127.0.0.1"), allowed)
    assert is_allowed("::ffff:198.51.100.20", allowed)
    assert not is_allowed("2001:db8::1", allowed)


async def test_the_app_uses_the_address_that_the_proxy_saw(app: FastAPI) -> None:
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            for client, status in (("203.0.113.50", 403), (LAN_CLIENT, 200)):
                answer = await c.get("/v1/rooms", headers={"x-forwarded-for": client})
                assert answer.status_code == status


async def test_a_proxy_that_is_not_listed_is_refused(app: FastAPI, house: FakeHouse) -> None:
    """It has an address at home, so a client from anywhere would look like a device at home."""
    names = ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-proto", "x-forwarded-host")
    async with app.router.lifespan_context(app):
        for peer, message in ((LAN_CLIENT, PROXY_MESSAGE), ("203.0.113.50", DENIED_MESSAGE)):
            transport = httpx.ASGITransport(app=app, client=(peer, 50000))
            async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
                for name in names:
                    sent = {name: LAN_CLIENT}
                    answer = await c.post(f"/v1/play/{SCENE_A}", headers=sent)
                    assert (answer.status_code, answer.text) == (403, message), name
                    assert (await c.get("/v1/healthz", headers=sent)).status_code == 200
    assert house.commands("/Add", "/Load", "/Play", "/AddSlave") == []


async def test_every_answer_has_the_security_headers(api: httpx.AsyncClient) -> None:
    for path in ("/v1/rooms", "/v1/nothing", "/", f"/v1/play/{SCENE_A}"):
        headers = (await api.get(path)).headers
        assert "frame-ancestors 'none'" in headers["content-security-policy"], path
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["referrer-policy"] == "no-referrer"
        assert headers["x-request-id"]


async def test_an_unexpected_error_names_its_request_and_nothing_else(
    app: FastAPI,
    runtime: Runtime,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken() -> None:
        raise RuntimeError("internal detail")

    monkeypatch.setattr(runtime.engine.runs, "recent", broken)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=(LAN_CLIENT, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            plain = await c.get("/v1/runs")
            as_json = await c.get("/v1/runs", headers={"accept": "application/json"})
    assert (plain.status_code, plain.text) == (500, "Unexpected error.")
    body = as_json.json()
    assert body == {
        "message": "Unexpected error.",
        "code": 500,
        "request_id": as_json.headers["x-request-id"],
    }
    assert caplog.messages.count("unhandled_error") == 2


async def test_a_bad_parameter_is_one_line_too(api: httpx.AsyncClient) -> None:
    long = await api.get("/v1/sources", params={"q": "x" * 101})
    assert (long.status_code, long.text) == (422, "The value of q is not valid.")
    kind = await api.get(
        "/v1/sources", params={"kind": "mixtape"}, headers={"accept": "application/json"}
    )
    assert (kind.status_code, kind.json()["message"]) == (422, "The value of kind is not valid.")
    group = await api.post("/v1/try/playlist/p.AAAAAAAAAA1", params={"group": "x" * 101})
    assert (group.status_code, group.text) == (422, "The value of group is not valid.")


async def test_a_monitor_can_ask_with_head(api: httpx.AsyncClient, house: FakeHouse) -> None:
    for path in ("/v1/healthz", "/v1/readyz"):
        answer = await api.head(path)
        assert (answer.status_code, answer.content) == (200, b""), path


@pytest.mark.usefixtures("nothing_in_the_background")
async def test_not_ready_until_a_room_is_known(api: httpx.AsyncClient, runtime: Runtime) -> None:
    assert (await api.get("/v1/readyz")).json() == {"status": "ready"}
    runtime.engine.store.replace_rooms([])
    answer = await api.get("/v1/readyz")
    assert (answer.status_code, answer.json()) == (503, {"status": "no rooms found yet"})


@pytest.mark.usefixtures("nothing_in_the_background")
async def test_only_a_post_scans_or_reads_the_library_again(
    api: httpx.AsyncClient, runtime: Runtime, house: FakeHouse
) -> None:
    """Any web page can make a browser send a GET, so a GET must not start work."""
    await api.get("/v1/sources")
    house.calls.clear()
    scans = runtime.engine.directory.scans
    await api.get("/v1/rooms?scan=1")
    await api.get("/v1/sources?refresh=1")
    assert runtime.engine.directory.scans == scans and house.commands("/Browse") == []
    house.player("Zone Six").down = True
    scanned = (await api.post("/v1/rooms/scan")).json()
    assert {room["name"] for room in scanned["rooms"] if room["missing"]} == {"Zone Six"}
    read = (await api.post("/v1/sources/refresh")).json()
    assert read["sources"] and house.commands("/Browse")
    for path in ("/v1/rooms/scan", "/v1/sources/refresh", f"/v1/scenes/{SCENE_A}/check"):
        answer = await api.post(path, headers={"origin": "http://evil.example.com"})
        assert answer.status_code == 403, path


async def test_an_empty_source_list_says_when_nobody_was_there_to_ask(
    make_engine: EngineFactory, house: FakeHouse, settings: Settings
) -> None:
    empty = Runtime(settings, make_engine(FakeHouse([])))

    @asynccontextmanager
    async def factory(_settings: Settings, _config: ValenceConfig) -> AsyncIterator[Runtime]:
        yield empty

    app = create_app(settings, empty.engine.config, factory)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, client=(LAN_CLIENT, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://valence.test") as c:
            answer = (await c.get("/v1/sources")).json()
    assert (answer["sources"], answer["has_players"]) == ([], False)


@pytest.mark.usefixtures("nothing_in_the_background")
async def test_the_config_route_asks_no_player(api: httpx.AsyncClient, house: FakeHouse) -> None:
    await api.get("/v1/scenes")
    house.calls.clear()
    config = (await api.get("/v1/config")).json()
    assert house.calls == []
    assert config["groups"] == [
        {
            "key": "house",
            "leaders": ["Zone One", "Zone Two"],
            "rooms": ["Zone One", "Zone Three", "Zone Two", "Zone Four"],
        }
    ]
    assert config["scenes"][0] == {
        "id": SCENE_A,
        "name": "Playlist A",
        "group": "house",
        "source": {"kind": "playlist", "id": "p.AAAAAAAAAA1"},
        "shuffle": True,
        "repeat": "queue",
        "stop_first": "never",
    }
    assert config["actions"] == (await api.get("/v1/actions")).json()


# The built page and its files.


@pytest.fixture
def dist(settings: Settings) -> Path:
    folder = settings.static_dir
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<p>page</p>", encoding="utf-8")
    (folder / "favicon.svg").write_text("<svg/>", encoding="utf-8")
    (folder / "assets" / "app-1a2b.js").write_text("1" * 5000, encoding="utf-8")
    return folder


async def test_ui_routes_without_a_build(api: httpx.AsyncClient) -> None:
    missing = await api.get("/scenes")
    assert missing.status_code == 503 and "make build" in missing.text
    for path in ("/v1/nothing-here", "/assets/app-1a2b.js", "/favicon.svg"):
        answer = await api.get(path)
        assert (answer.status_code, answer.text) == (404, "Not found"), path


async def test_a_build_while_the_service_runs_shows_the_page(
    api: httpx.AsyncClient, settings: Settings, request: pytest.FixtureRequest
) -> None:
    assert (await api.get("/")).status_code == 503
    request.getfixturevalue("dist")
    assert (await api.get("/")).text == "<p>page</p>"
    script = await api.get("/assets/app-1a2b.js")
    assert (script.status_code, len(script.text)) == (200, 5000)


async def test_built_files_are_cached_and_the_page_is_always_checked(
    dist: Path, api: httpx.AsyncClient
) -> None:
    """A built file's name holds a hash of its content. The page names the current ones."""
    script = await api.get("/assets/app-1a2b.js")
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert script.headers["content-encoding"] == "gzip"
    check = {"if-none-match": script.headers["etag"]}
    same = await api.get("/assets/app-1a2b.js", headers=check)
    assert same.status_code == 304 and "immutable" in same.headers["cache-control"]
    gone = await api.get("/assets/app-old.js")
    assert gone.status_code == 404 and "cache-control" not in gone.headers
    for path, body in (
        ("/", "<p>page</p>"),
        ("/groups/house", "<p>page</p>"),
        ("/favicon.svg", "<svg/>"),
    ):
        page = await api.get(path)
        assert (page.status_code, page.text) == (200, body)
        assert page.headers["cache-control"] == "no-cache"
        unchanged = await api.get(path, headers={"if-none-match": page.headers["etag"]})
        assert (unchanged.status_code, unchanged.content) == (304, b"")
        assert (await api.head(path)).status_code == 200


async def test_a_file_outside_the_build_is_never_sent(
    dist: Path, api: httpx.AsyncClient, tmp_path: Path
) -> None:
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    for path in (
        "/assets/../../secret.txt",
        "/assets/%2e%2e/%2e%2e/secret.txt",
        "/..%2fsecret.txt",
    ):
        assert "secret" not in (await api.get(path)).text, path


@pytest.mark.usefixtures("nothing_in_the_background")
async def test_a_page_read_starts_no_scan(
    api: httpx.AsyncClient, runtime: Runtime, house: FakeHouse
) -> None:
    house.player("Zone Four").down = True
    scans = runtime.engine.directory.scans
    group = (await api.get("/v1/groups")).json()[0]
    assert group["down"] == ["Zone Four"]
    assert runtime.engine.directory.scans == scans
    assert runtime.engine.directory._running_scan() is None


async def test_a_refusal_is_json_when_asked(api: httpx.AsyncClient) -> None:
    answer = await api.post(
        f"/v1/play/{SCENE_A}",
        headers={"accept": "application/json", "origin": "http://evil.example.com"},
    )
    assert answer.status_code == 403
    assert answer.json() == {
        "message": CROSS_SITE_MESSAGE,
        "code": 403,
        "request_id": answer.headers["x-request-id"],
    }


async def test_the_server_can_start_and_stop_the_app(app: FastAPI) -> None:
    """The server talks to the app about more than requests, and that must pass the checks."""
    asked = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    answered: list[str] = []

    async def receive() -> dict[str, str]:
        return next(asked)

    async def send(message: MutableMapping[str, Any]) -> None:
        answered.append(message["type"])

    await app({"type": "lifespan", "app": app}, receive, send)
    assert answered == ["lifespan.startup.complete", "lifespan.shutdown.complete"]


async def test_an_error_after_the_answer_began_is_not_answered_twice() -> None:
    async def half(_scope: Scope, _receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise RuntimeError("too late")

    sent: list[str] = []

    async def receive() -> dict[str, str]:
        raise AssertionError("nothing reads the request")

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message["type"])

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "client": ("127.0.0.1", 1),
        "headers": [(b"host", b"127.0.0.1")],
    }
    with pytest.raises(RuntimeError, match="too late"):
        await AccessMiddleware(half, [], [])(scope, receive, send)
    assert sent == ["http.response.start"]


@pytest.mark.usefixtures("nothing_in_the_background")
async def test_reading_the_library_again_looks_for_players_first(
    api: httpx.AsyncClient, runtime: Runtime
) -> None:
    runtime.engine.store.replace_rooms([])
    assert (await api.get("/v1/sources")).json()["has_players"] is False
    answer = (await api.post("/v1/sources/refresh")).json()
    assert answer["has_players"] is True and answer["sources"]


async def test_trying_music_without_any_group_says_so(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house, "")
    with pytest.raises(RunFailure, match=r"^The Valence config has no groups\.$"):
        await built.try_source(SourceRef(kind="playlist", id="p.AAAAAAAAAA1"), "")


async def test_the_background_work_goes_on_after_an_error(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real, calls = runtime.refresh_catalog, 0

    async def breaks_once() -> Snapshot:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("once")
        return await real()

    monkeypatch.setattr(runtime, "refresh_catalog", breaks_once)
    monkeypatch.setattr(main_module, "_next_scan_seconds", lambda _runtime: 0.0)
    task = asyncio.create_task(main_module._background(runtime))
    await until(lambda: calls >= 4)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert caplog.messages.count("background_refresh_failed") == 1


def test_the_app_for_development_reads_the_same_settings(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.config_path.write_text("groups:\n  house: { rooms: [Zone One] }\n")
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "configure_logging", lambda _level: None)
    assert isinstance(main_module.build_app(), FastAPI)


@pytest.mark.parametrize("host", ["localhost", "192.168.1.5", "::1"])
def test_a_host_setting(host: str) -> None:
    assert Settings(host=f" {host} ").host == host


@pytest.mark.parametrize(("name", "value"), [("host", "server"), ("log_level", "loud")])
def test_a_setting_with_another_value_is_refused(name: str, value: str) -> None:
    with pytest.raises(ValidationError, match=name):
        Settings.model_validate({name: value})
