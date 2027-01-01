# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Scans: who shares one, what a bad device can do, and which rooms are kept."""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.bluos.client import PlayerError
from app.bluos.models import SyncStatus
from app.discovery import directory as directory_module
from app.discovery.directory import RoomDirectory, scan_network
from app.endpoints import Endpoint
from app.play.engine import Engine
from app.state import RoomRecord
from tests.conftest import EngineFactory
from tests.fakes import FakeHouse


async def test_callers_during_a_scan_share_it(engine: Engine, house: FakeHouse) -> None:
    scans: list[float] = []
    release = threading.Event()

    def slow_scan(timeout: float) -> list[Endpoint]:
        scans.append(timeout)
        assert release.wait(5)
        return house.scan(timeout)

    engine.directory._scanner = slow_scan
    waiting = [asyncio.create_task(engine.directory.scan()) for _ in range(10)]
    await asyncio.sleep(0.02)
    # One that gives up does not stop the scan for the others.
    waiting[0].cancel()
    release.set()
    results = await asyncio.gather(*waiting, return_exceptions=True)
    assert isinstance(results[0], asyncio.CancelledError)
    assert all(isinstance(rooms, list) and len(rooms) == 6 for rooms in results[1:])
    assert scans == [0.1]


async def test_one_device_with_a_broken_answer_does_not_hide_the_others(
    engine: Engine,
    house: FakeHouse,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    real = engine.client.sync_status
    broken = house.player("Zone Six").endpoint

    async def sync_status(endpoint: Endpoint) -> object:
        if endpoint == broken:
            raise RuntimeError("not what anybody expected")
        return await real(endpoint)

    monkeypatch.setattr(engine.client, "sync_status", sync_status)
    rooms = {room.name: room.missing for room in await engine.directory.scan()}
    assert rooms.pop("Zone Six") is True
    assert set(rooms.values()) == {False} and len(rooms) == 5
    assert "scan_bad_answer" in caplog.messages


async def test_a_player_that_a_scan_cannot_find_is_asked_when_it_is_listed(
    engine: Engine, house: FakeHouse
) -> None:
    far = house.player("Zone Six").endpoint
    directory = RoomDirectory(
        engine.client, engine.store, lambda _timeout: [], 0.1, fixed=[far], configured=["Zone One"]
    )
    engine.store.replace_rooms([])
    assert [room.name for room in await directory.scan()] == ["Zone Six"]


async def test_an_address_flood_leaves_the_known_players(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    flood = [Endpoint(f"10.0.{i // 250}.{i % 250 + 1}") for i in range(1000)]
    engine.directory._scanner = lambda timeout: flood + house.scan(timeout)
    house.calls.clear()
    rooms = await engine.directory.scan()
    assert not any(room.missing for room in rooms) and len(rooms) == 6
    assert "scan_too_many_players" in caplog.messages


def made_up_players(first_port: int) -> dict[Endpoint, str]:
    """As many as a scan asks. One device can announce them all, on ports of its own."""
    ports = range(first_port, first_port + directory_module._MAX_PLAYERS)
    return {Endpoint("10.0.0.5", port): f"Made Up {port}" for port in ports}


def only_these_answer(
    engine: Engine, there: dict[Endpoint, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def sync_status(endpoint: Endpoint) -> SyncStatus:
        if endpoint not in there:
            raise PlayerError(endpoint, "/SyncStatus", "timeout")
        return SyncStatus(endpoint, there[endpoint], "", None)

    monkeypatch.setattr(engine.client, "sync_status", sync_status)
    monkeypatch.setattr(engine.directory, "_scanner", lambda _timeout: sorted(there))


async def test_made_up_players_that_are_gone_do_not_hide_a_room(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    there = made_up_players(12000)
    only_these_answer(engine, there, monkeypatch)
    await engine.directory.scan()
    there.clear()
    # The room comes back at another address, such as after the router restarted.
    moved = Endpoint("192.168.1.250")
    there[moved] = "Zone One"
    # The first scan may only find out that the made-up ones are gone.
    await engine.directory.scan()
    await engine.directory.scan()
    assert engine.directory.endpoint_for("Zone One") == moved
    assert not engine.directory.is_missing("Zone One")


async def test_a_room_that_comes_back_is_asked_during_a_flood(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = engine.directory.endpoint_for("Zone Four")
    assert home is not None
    there: dict[Endpoint, str] = {}
    only_these_answer(engine, there, monkeypatch)
    await engine.directory.scan()
    assert engine.directory.is_missing("Zone Four")
    there.update(made_up_players(12000))
    there[home] = "Zone Four"
    await engine.directory.scan()
    assert not engine.directory.is_missing("Zone Four")


async def test_made_up_players_do_not_pile_up(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    there: dict[Endpoint, str] = {}
    only_these_answer(engine, there, monkeypatch)
    for burst in range(4):
        there.clear()
        there.update(made_up_players(12000 + 1000 * burst))
        # The second scan asks the new ones, once the old ones are known to be gone.
        await engine.directory.scan()
        await engine.directory.scan()
    names = [room.name for room in engine.directory.rooms()]
    configured = engine.config.room_names()
    assert configured <= set(names)
    assert len(names) <= directory_module._MAX_PLAYERS + len(configured)


async def test_a_player_from_the_settings_is_asked_when_the_list_is_full(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    far = Endpoint("192.168.1.250")
    there = made_up_players(12000)
    engine.store.replace_rooms(
        [RoomRecord(name=name, ip=ep.ip, port=ep.port) for ep, name in there.items()]
    )
    there[far] = "Zone Six"
    only_these_answer(engine, there, monkeypatch)
    directory = RoomDirectory(engine.client, engine.store, lambda _timeout: [], 0.1, [far], [])
    await directory.scan()
    assert directory.endpoint_for("Zone Six") == far


async def test_calls_go_to_the_address_that_answered(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    """A player that claims another address must not send later calls there."""
    house.player("Zone Six").claims = "192.168.1.99:8080"
    with caplog.at_level(logging.WARNING):
        await engine.directory.scan()
    assert engine.directory.endpoint_for("Zone Six") == house.player("Zone Six").endpoint
    [line] = [r for r in caplog.records if r.getMessage() == "player_reports_another_address"]
    assert vars(line)["reported"] == "192.168.1.99:8080"


async def test_a_player_that_was_given_away_is_forgotten(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house)
    now = datetime.now(UTC)

    def record(name: str, last: int, days: int) -> RoomRecord:
        seen = (now - timedelta(days=days)).isoformat(timespec="seconds")
        return RoomRecord(name=name, ip=f"192.168.1.{last}", port=11000, last_seen=seen)

    built.store.replace_rooms(
        [
            record("Old Player", 201, 31),
            record("Away For A While", 202, 29),
            record("Zone Four", 203, 400),
            RoomRecord(name="No Date", ip="192.168.1.204", port=11000),
        ]
    )
    house.player("Zone Four").down = True
    names = {room.name for room in await built.directory.scan()}
    assert "Old Player" not in names
    # A room in the config stays, however long it is gone.
    assert names >= {"Away For A While", "Zone Four", "No Date"}


async def test_a_scan_that_fails_in_the_background_is_logged(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_timeout: float) -> list[Endpoint]:
        raise RuntimeError("no scanner")

    monkeypatch.setattr(engine.directory, "_scanner", broken)
    engine.directory.scan_soon()
    task = engine.directory._scan_task
    assert task is not None
    await asyncio.wait([task])
    await asyncio.sleep(0)
    assert "scan_failed" in caplog.messages


async def test_a_background_scan_does_not_repeat_a_recent_one(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    before = engine.directory._scan_task
    engine.directory.scan_soon()
    assert engine.directory._scan_task is before


async def test_closing_stops_a_running_scan(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def endless(*_args: object) -> list[Endpoint]:
        await asyncio.Event().wait()
        return []

    monkeypatch.setattr(asyncio, "to_thread", endless)
    engine.directory.scan_soon()
    await asyncio.sleep(0)
    await asyncio.wait_for(engine.directory.aclose(), 2)
    assert engine.directory._running_scan() is None


def test_one_search_that_breaks_leaves_the_other(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(_timeout: float) -> list[Endpoint]:
        raise RuntimeError("zeroconf changed")

    found = Endpoint("192.168.1.10")
    monkeypatch.setattr(directory_module, "discover_mdns", broken)
    monkeypatch.setattr(directory_module, "discover_lsdp", lambda _timeout: [found])
    assert scan_network(0.01) == [found]
    [line] = [r for r in caplog.records if r.getMessage() == "discovery_failed"]
    assert vars(line)["target"] == "mdns"


async def test_a_lost_announcement_does_not_make_a_player_missing(engine: Engine) -> None:
    """A scan also asks the players that it knows. They answer, announced or not."""
    engine.directory._scanner = lambda _timeout: []
    rooms = await engine.directory.scan()
    assert len(rooms) == 6 and not any(room.missing for room in rooms)


async def test_a_scan_asks_only_some_players_at_a_time(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    now, most = 0, 0

    async def sync_status(endpoint: Endpoint) -> object:
        nonlocal now, most
        now, most = now + 1, max(most, now + 1)
        await asyncio.sleep(0.001)
        now -= 1
        raise PlayerError(endpoint, "/SyncStatus", "timeout")

    engine.directory._scanner = lambda _timeout: [Endpoint(f"10.0.0.{i}") for i in range(1, 200)]
    monkeypatch.setattr(engine.client, "sync_status", sync_status)
    await engine.directory.scan()
    assert most == directory_module._MAX_PARALLEL_READS


async def test_without_a_config_no_room_is_forgotten(engine: Engine, house: FakeHouse) -> None:
    long_ago = "2020-01-01T00:00:00+00:00"
    gone = RoomRecord(name="Zone Nine", ip="192.168.1.99", port=11000, last_seen=long_ago)
    engine.store.replace_rooms([gone])
    unsure = RoomDirectory(engine.client, engine.store, house.scan, 0.1, (), None)
    assert "Zone Nine" in {room.name for room in await unsure.scan()}
    assert "Zone Nine" not in {room.name for room in await engine.directory.scan()}


async def test_a_room_that_is_there_wins_over_a_missing_one_with_its_name(engine: Engine) -> None:
    gone = RoomRecord(name="Zone One", ip="192.168.1.99", port=11000, missing=True)
    engine.store.replace_rooms([gone, *engine.store.rooms()])
    assert engine.directory.endpoint_for("Zone One") == Endpoint("192.168.1.10", 11000)
    assert not engine.directory.is_missing("Zone One")
