# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Read the rooms that a tap is about to change."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass, replace

from app.bluos.client import BluOSClient, PlayerError
from app.bluos.models import PlayerStatus, SyncStatus
from app.bluos.xml import MAX_TEXT_LENGTH, clean_links
from app.discovery.directory import RoomDirectory
from app.endpoints import Endpoint

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RoomRead:
    """One room as it answered just now. A room that did not answer has no sync or status."""

    name: str
    endpoint: Endpoint | None = None
    sync: SyncStatus | None = None
    status: PlayerStatus | None = None
    excluded: bool = False

    @property
    def answered(self) -> bool:
        return self.sync is not None and self.status is not None

    @property
    def working(self) -> bool:
        """Answered, and still allowed to lead."""
        return self.answered and not self.excluded

    @property
    def address(self) -> Endpoint:
        """The endpoint of a room that answered. Asking for one that did not is a bug."""
        if self.endpoint is None:
            raise ValueError(f"{self.name} has no address")
        return self.endpoint

    def without(self) -> RoomRead:
        """The same room, no longer allowed to lead."""
        return replace(self, excluded=True)


class HouseReader:
    def __init__(self, client: BluOSClient, directory: RoomDirectory) -> None:
        self._client = client
        self._directory = directory
        # One read per room while it is in flight, so two groups that share a room
        # do not query that player twice at the same time.
        self._pending: dict[str, asyncio.Task[RoomRead]] = {}

    async def read(self, names: list[str], *, is_page_read: bool = False) -> dict[str, RoomRead]:
        """Read every room at its cached address. A tap looks again for a room that misses.

        A room that the last scan did not find is most likely unplugged, so nothing waits
        for it: a scan runs in the background. When no room answers at all, they may all
        have moved, for example after a power cut, so the tap waits for a new scan.

        A page read starts no scan, because any website can make a browser ask for a page.
        It also logs each room at DEBUG, so an open page does not fill the log.
        """
        reads = await self._read_all(names)
        missed = [name for name, read in reads.items() if not read.answered]
        if missed:
            level = logging.DEBUG if is_page_read else logging.INFO
            logger.log(level, "rooms_missed", extra={"rooms": missed})
            is_house_silent = len(missed) == len(reads)
            if is_page_read:
                pass
            elif is_house_silent or not all(self._directory.is_missing(name) for name in missed):
                reads.update(await self._look_again(missed, reuse_recent=not is_house_silent))
            else:
                self._directory.scan_soon()
        if not is_page_read:
            await self._directory.learn(_neighbors(reads.values()))
        level = logging.DEBUG if is_page_read else logging.INFO
        for read in reads.values():
            _log_room(read, level)
        return reads

    async def _look_again(self, missed: list[str], *, reuse_recent: bool) -> dict[str, RoomRead]:
        """Scan, then read the rooms that the scan just saw or found at a new address."""
        directory = self._directory
        before = {name: directory.endpoint_for(name) for name in missed}
        scans = directory.scans
        await directory.scan(reuse_recent=reuse_recent)
        return await self._read_all(
            [
                name
                for name in missed
                if directory.endpoint_for(name) != before[name]
                or (directory.scans > scans and not directory.is_missing(name))
            ]
        )

    async def _read_all(self, names: list[str]) -> dict[str, RoomRead]:
        results = await asyncio.gather(*(self._read_one(name) for name in names))
        return {read.name: read for read in results}

    async def _read_one(self, name: str) -> RoomRead:
        pending = self._pending.get(name)
        if pending is None or pending.done():
            pending = asyncio.create_task(self._fetch(name))
            self._pending[name] = pending
        try:
            # Shielded, so a caller that is cancelled does not cancel the read for the others.
            return await asyncio.shield(pending)
        finally:
            if pending.done() and self._pending.get(name) is pending:
                del self._pending[name]

    async def _fetch(self, name: str) -> RoomRead:
        endpoint = self._directory.endpoint_for(name)
        if endpoint is None:
            return RoomRead(name)
        try:
            sync, status = await asyncio.gather(
                self._client.sync_status(endpoint), self._client.status(endpoint)
            )
        except PlayerError as exc:
            logger.info(
                "room_no_answer", extra={"room": name, "outcome": exc.kind, "detail": exc.detail}
            )
            return RoomRead(name, endpoint)
        if sync.name != name:
            logger.info("room_moved", extra={"room": name, "endpoint": str(endpoint)})
            return RoomRead(name, endpoint)
        return RoomRead(name, sync.endpoint, sync, status)


def _neighbors(reads: Iterable[RoomRead]) -> set[Endpoint]:
    """The players that these rooms say they are grouped with."""
    return {ep for read in reads if read.sync is not None for ep in read.sync.neighbors}


def _log_room(read: RoomRead, level: int) -> None:
    if read.status is None:
        return
    logger.log(
        level,
        "room_state",
        extra={
            "room": read.name,
            "outcome": read.status.state,
            "service": read.status.service,
            "stream_url": clean_links(read.status.stream_url)[:MAX_TEXT_LENGTH],
        },
    )
