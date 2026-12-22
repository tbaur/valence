# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol

import httpx
import pytest
import uvicorn

from app.apple_music.catalog import Catalog
from app.bluos.client import BluOSClient
from app.config.loader import parse_config
from app.discovery import directory as directory_module
from app.discovery.directory import RoomDirectory
from app.play import engine as engine_module
from app.play import grouping as grouping_module
from app.play.engine import Engine
from app.runtime import Runtime
from app.settings import Settings
from app.state import StateStore
from tests.fakes import CONFIG, FakeHouse, standard_house


class EngineFactory(Protocol):
    def __call__(self, house: FakeHouse, config_text: str = CONFIG) -> Engine: ...


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that forgets to bring its own house must fail, not search the network it runs on."""

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a test must not reach the real network")

    monkeypatch.setattr(directory_module, "discover_mdns", refuse)
    monkeypatch.setattr(directory_module, "discover_lsdp", refuse)
    monkeypatch.setattr(uvicorn, "run", refuse)


@pytest.fixture(autouse=True)
def fast_confirm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "_CONFIRM_POLL_SECONDS", 0.01)
    monkeypatch.setattr(grouping_module, "_POLL_SECONDS", 0.01)
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 0.0)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        config_path=tmp_path / "config.yaml",
        state_path=tmp_path / "state.json",
        play_confirm_seconds=0.5,
        sync_settle_seconds=0.3,
        run_deadline_seconds=20,
        allowed_networks="198.51.100.0/24",
        allowed_hosts="valence.test",
        static_dir=tmp_path / "dist",
    )


@pytest.fixture
def house() -> FakeHouse:
    return standard_house()


@pytest.fixture
async def make_engine(settings: Settings) -> AsyncIterator[EngineFactory]:
    clients: list[httpx.AsyncClient] = []

    def build(house: FakeHouse, config_text: str = CONFIG) -> Engine:
        http = httpx.AsyncClient(transport=house.transport())
        clients.append(http)
        client = BluOSClient(settings, http)
        store = StateStore(settings.state_path)
        config = parse_config(config_text)
        directory = RoomDirectory(
            client, store, house.scan, 0.1, settings.player_list(), config.room_names()
        )
        catalog = Catalog(client, settings.catalog_ttl_seconds, store)
        return Engine(settings, config, client, directory, catalog, store)

    yield build
    for http in clients:
        await http.aclose()


@pytest.fixture
async def engine(make_engine: EngineFactory, house: FakeHouse) -> Engine:
    built = make_engine(house)
    await built.directory.scan()
    return built


@pytest.fixture
def runtime(engine: Engine, settings: Settings) -> Runtime:
    return Runtime(settings, engine)
