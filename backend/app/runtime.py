# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Build the objects that the server and the command line share."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from app.apple_music.catalog import Catalog, Snapshot
from app.bluos.client import BluOSClient
from app.config.models import ValenceConfig
from app.discovery.directory import RoomDirectory, Scanner, scan_network
from app.play.engine import Engine
from app.settings import Settings
from app.state import StateStore


@dataclass
class Runtime:
    settings: Settings
    engine: Engine

    async def ensure_rooms(self) -> None:
        """Scan before the first tap when the cache is empty."""
        if not self.engine.directory.has_rooms:
            await self.engine.directory.scan()

    async def refresh_catalog(self, *, force: bool = False) -> Snapshot:
        """Read Apple Music through the players, in leader order."""
        return await self.engine.catalog.refresh(self.engine.catalog_readers(), force=force)


@asynccontextmanager
async def open_runtime(
    settings: Settings,
    config: ValenceConfig | None,
    *,
    read_only: bool = False,
    scanner: Scanner = scan_network,
) -> AsyncIterator[Runtime]:
    """``read_only`` leaves the state file alone, for a command beside the service. Without
    a ``config`` there are no groups and scenes, only players."""
    client = BluOSClient(settings)
    store = StateStore(settings.state_path, read_only=read_only)
    directory = RoomDirectory(
        client,
        store,
        scanner,
        settings.discovery_timeout,
        fixed=settings.player_list(),
        configured=None if config is None else config.room_names(),
    )
    catalog = Catalog(client, settings.catalog_ttl_seconds, store)
    engine = Engine(settings, config or ValenceConfig(), client, directory, catalog, store)
    try:
        yield Runtime(settings, engine)
    finally:
        await directory.aclose()
        await client.aclose()
