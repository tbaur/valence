# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The room directory: room name to address, served from the state file.

Players keep their addresses for a long time, so a tap uses the cached address. A scan
runs at startup, on a timer, and when a cached address stops matching its room.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import Counter
from collections.abc import Callable, Collection
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.bluos.client import BluOSClient, PlayerError
from app.bluos.models import SyncStatus
from app.discovery.lsdp import discover_lsdp
from app.discovery.mdns import discover_mdns
from app.endpoints import Endpoint
from app.state import RoomRecord, StateStore

logger = logging.getLogger(__name__)

Scanner = Callable[[float], list[Endpoint]]

# A room that is unplugged misses every read. A scan this recent already looked for it.
_RECENT_SCAN_SECONDS = 60.0
# Homes have far fewer players than this. The limits keep a device that announces made-up
# addresses from using up the connections that real players need.
_MAX_PLAYERS = 256
_MAX_PARALLEL_READS = 32
# A player that is not in the config and has been gone this long was probably given away or renamed.
_FORGET_AFTER = timedelta(days=30)


def scan_network(timeout: float) -> list[Endpoint]:
    """Run LSDP and mDNS at the same time and merge what they find. Blocks."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        searches = {
            "lsdp": pool.submit(discover_lsdp, timeout),
            "mdns": pool.submit(discover_mdns, timeout),
        }
        return sorted(set().union(*(_found(name, job) for name, job in searches.items())))


def _found(name: str, search: Future[list[Endpoint]]) -> list[Endpoint]:
    """What one search found. Either can find every player, so one that breaks is logged."""
    try:
        return search.result()
    except Exception:
        logger.exception("discovery_failed", extra={"target": name})
        return []


class RoomDirectory:
    """``fixed`` are the players in ``VALENCE_PLAYERS``. ``configured`` are the rooms in the
    config, which are never forgotten. None means that the config is not known, so no room
    is."""

    def __init__(
        self,
        client: BluOSClient,
        store: StateStore,
        scanner: Scanner,
        scan_timeout: float,
        fixed: Collection[Endpoint],
        configured: Collection[str] | None,
    ) -> None:
        self._client = client
        self._store = store
        self._scanner = scanner
        self._scan_timeout = scan_timeout
        self._fixed = frozenset(fixed)
        self._configured = None if configured is None else frozenset(configured)
        self._scan_task: asyncio.Task[None] | None = None
        self._scanned_at: float | None = None
        self.repeated_names: frozenset[str] = frozenset()
        self.scans = 0

    @property
    def has_rooms(self) -> bool:
        return self._store.has_rooms

    def rooms(self) -> list[RoomRecord]:
        return sorted(self._store.rooms(), key=lambda room: room.name.lower())

    def endpoint_for(self, name: str) -> Endpoint | None:
        """The cached address for a room. A room seen in the last scan wins over a missing one."""
        matches = [room for room in self._store.rooms() if room.name == name]
        matches.sort(key=lambda room: room.missing)
        return matches[0].endpoint if matches else None

    def is_missing(self, name: str) -> bool:
        """True when the last scan did not find the room."""
        return all(room.missing for room in self._store.rooms() if room.name == name)

    @property
    def has_present_rooms(self) -> bool:
        """True when the last scan found a player."""
        return any(not room.missing for room in self._store.rooms())

    def is_known(self, endpoint: Endpoint) -> bool:
        """True for a player that answered a scan. Nothing else gets a command, whatever
        address another player names as its leader or follower."""
        return endpoint in self._known()

    def _known(self) -> set[Endpoint]:
        cached = (room.endpoint for room in self._store.rooms())
        return {endpoint for endpoint in cached if endpoint is not None} | self._fixed

    async def learn(self, endpoints: Collection[Endpoint]) -> None:
        """Scan when a player names one that is not known, because it may be new."""
        if not self._known().issuperset(endpoints):
            await self.scan(reuse_recent=True)

    def name_for(self, endpoint: Endpoint) -> str:
        for room in self._store.rooms():
            if room.endpoint == endpoint:
                return room.name
        return str(endpoint)

    def _scan_is_recent(self) -> bool:
        return (
            self._scanned_at is not None
            and time.monotonic() - self._scanned_at < _RECENT_SCAN_SECONDS
        )

    async def scan(self, *, reuse_recent: bool = False) -> list[RoomRecord]:
        """Find every player and refresh the cache. Callers that arrive during a scan share it.

        With ``reuse_recent``, a scan that finished in the last minute counts as current.
        """
        if not (reuse_recent and self._running_scan() is None and self._scan_is_recent()):
            # Shielded, so a caller that runs out of time does not stop it for the others.
            await asyncio.shield(self._running_scan() or self._start_scan())
        return self.rooms()

    def scan_soon(self) -> None:
        """Look for players in the background, unless a scan just did."""
        if self._running_scan() is None and not self._scan_is_recent():
            self._start_scan()

    async def aclose(self) -> None:
        task = self._running_scan()
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _running_scan(self) -> asyncio.Task[None] | None:
        task = self._scan_task
        return task if task is not None and not task.done() else None

    def _start_scan(self) -> asyncio.Task[None]:
        task = asyncio.create_task(self._scan())
        task.add_done_callback(_log_failed_scan)
        self._scan_task = task
        return task

    async def _scan(self) -> None:
        found = self._in_order(await asyncio.to_thread(self._scanner, self._scan_timeout))
        if len(found) > _MAX_PLAYERS:
            logger.warning("scan_too_many_players", extra={"skipped": len(found) - _MAX_PLAYERS})
        gate = asyncio.Semaphore(_MAX_PARALLEL_READS)
        answers = await asyncio.gather(*(self._identify(ep, gate) for ep in found[:_MAX_PLAYERS]))
        seen = [status for status in answers if status is not None and status.name]
        self._note_repeated_names(seen)
        self._store.replace_rooms(
            _merge(self._store.rooms(), seen, self._configured, datetime.now(UTC))
        )
        self._scanned_at = time.monotonic()
        self.scans += 1
        logger.info("scan_done", extra={"rooms": len(seen)})

    def _in_order(self, announced: Collection[Endpoint]) -> list[Endpoint]:
        """The players to ask, the ones that matter most first, because of the limit.

        Known players are asked too, because an announcement can get lost. Each room in the
        config comes early, at the one address that a tap would use. Other players that the
        last scan missed come after the new ones. So what is left of a device that announced
        made-up players does not hide a room that has a new address.
        """
        rooms = {self.endpoint_for(name) for name in self._configured or ()}
        configured = {endpoint for endpoint in rooms if endpoint is not None}
        present: set[Endpoint] = set()
        missing: set[Endpoint] = set()
        for room in self._store.rooms():
            if room.endpoint is not None:
                (missing if room.missing else present).add(room.endpoint)
        ranks = (self._fixed, configured, present, announced, missing)
        return list(dict.fromkeys(endpoint for rank in ranks for endpoint in sorted(rank)))

    async def _identify(self, endpoint: Endpoint, gate: asyncio.Semaphore) -> SyncStatus | None:
        async with gate:
            try:
                status = await self._client.sync_status(endpoint)
            except PlayerError as exc:
                logger.info(
                    "scan_no_answer",
                    extra={"endpoint": str(endpoint), "outcome": exc.kind, "detail": exc.detail},
                )
                return None
            except Exception:
                # One device with a bad answer must not hide the others.
                logger.exception("scan_bad_answer", extra={"endpoint": str(endpoint)})
                return None
        if status.reported not in (None, endpoint):
            logger.warning(
                "player_reports_another_address",
                extra={
                    "room": status.name,
                    "endpoint": str(endpoint),
                    "reported": str(status.reported),
                },
            )
        return status

    def _note_repeated_names(self, seen: list[SyncStatus]) -> None:
        counts = Counter(status.name for status in seen)
        self.repeated_names = frozenset(name for name, count in counts.items() if count > 1)
        for name in sorted(self.repeated_names):
            logger.warning("room_name_repeated", extra={"room": name})


def _log_failed_scan(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        logger.error("scan_failed", exc_info=error)


def _merge(
    previous: list[RoomRecord],
    seen: list[SyncStatus],
    configured: Collection[str] | None,
    now: datetime,
) -> list[RoomRecord]:
    """Seen players are current. A known player that was not seen is kept and marked missing,
    until it has been gone long enough to forget, or until newer ones fill the list. A room
    in the config is always kept."""
    current = {
        str(status.endpoint): RoomRecord(
            name=status.name,
            ip=status.endpoint.ip,
            port=status.endpoint.port,
            model=status.model,
            last_seen=now.isoformat(timespec="seconds"),
        )
        for status in seen
    }
    seen_names = {record.name for record in current.values()}
    others: list[RoomRecord] = []
    for record in previous:
        key = f"{record.ip}:{record.port}"
        if key in current or record.name in seen_names:
            continue
        gone = record.model_copy(update={"missing": True})
        if configured is None or record.name in configured:
            current[key] = gone
        else:
            others.append(gone)
    others.sort(key=lambda record: record.last_seen, reverse=True)
    space = max(0, _MAX_PLAYERS - len(current))
    for index, record in enumerate(others):
        if index >= space or _is_long_gone(record, now):
            logger.info("room_forgotten", extra={"room": record.name})
        else:
            current[f"{record.ip}:{record.port}"] = record
    return list(current.values())


def _is_long_gone(record: RoomRecord, now: datetime) -> bool:
    try:
        last_seen = datetime.fromisoformat(record.last_seen)
    except ValueError:
        return False
    return last_seen.tzinfo is not None and now - last_seen > _FORGET_AFTER
