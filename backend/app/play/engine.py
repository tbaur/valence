# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Play a scene: the group, the source, and the fallback to the next leader."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager

from app.apple_music.catalog import Catalog, Source
from app.bluos.client import BluOSClient, PlayerError
from app.bluos.models import PlayerStatus
from app.config.models import MAX_LABEL, SceneConfig, SourceRef, ValenceConfig
from app.discovery.directory import RoomDirectory
from app.endpoints import Endpoint
from app.play.errors import RunFailure, group_not_found, not_found, source_not_listed
from app.play.grouping import GroupApplier
from app.play.house import HouseReader, RoomRead
from app.play.plan import (
    choose_leader,
    fixed_group_rooms,
    follows_stranger,
    plan_group,
    stuck_under,
)
from app.play.runs import Run, RunLog
from app.settings import Settings
from app.state import StateStore

logger = logging.getLogger(__name__)

_CONFIRM_POLL_SECONDS = 0.5
_LEADER_ATTEMPTS = 2
_STATUS_ATTEMPTS = 3


class Engine:
    def __init__(
        self,
        settings: Settings,
        config: ValenceConfig,
        client: BluOSClient,
        directory: RoomDirectory,
        catalog: Catalog,
        store: StateStore,
    ) -> None:
        self.settings = settings
        self.config = config
        self.client = client
        self.directory = directory
        self.catalog = catalog
        self.store = store
        self.runs = RunLog(store)
        self.reader = HouseReader(client, directory)
        self.applier = GroupApplier(client, directory, settings.sync_settle_seconds)
        self._locks = {key: asyncio.Lock() for key in config.groups}

    def group_rooms(self, group_key: str) -> list[str]:
        group = self.config.groups[group_key]
        extras = self.store.extra_rooms(group_key)
        return group.rooms + [room for room in extras if room not in group.rooms]

    def leader_order(self, group_key: str) -> list[str]:
        return self.config.groups[group_key].leader_order(self.store.extra_rooms(group_key))

    def catalog_readers(self, group_key: str | None = None) -> list[Endpoint]:
        """Players to read Apple Music from, this group's leaders first. A player that the
        last scan missed comes last, because waiting for it can use up the time."""
        keys = list(self.config.groups)
        if group_key is not None and group_key in keys:
            keys.remove(group_key)
            keys.insert(0, group_key)
        names: list[str] = []
        for key in keys:
            names += [name for name in self.leader_order(key) if name not in names]
        names += [room.name for room in self.directory.rooms() if room.name not in names]
        names.sort(key=self.directory.is_missing)
        found: list[Endpoint] = []
        for name in names:
            endpoint = self.directory.endpoint_for(name)
            if endpoint is not None and endpoint not in found:
                found.append(endpoint)
        return found

    def groups_touching(self, names: set[str]) -> list[str]:
        """Groups whose rooms include any of ``names``, in lock order."""
        return sorted(key for key in self.config.groups if set(self.group_rooms(key)) & names)

    @asynccontextmanager
    async def hold(self, keys: list[str]) -> AsyncIterator[None]:
        """Take these group locks, and give the work inside the tap's time limit. A lock
        that is already held refuses the tap."""
        async with AsyncExitStack() as stack:
            for key in sorted(set(keys)):
                lock = self._locks[key]
                if lock.locked():
                    raise RunFailure(409, "Another tap is using one of these rooms.")
                await stack.enter_async_context(lock)
            async with asyncio.timeout(self.settings.run_deadline_seconds):
                yield

    async def play_scene(self, scene_id: str, request_id: str = "-") -> Run:
        scene = self.config.scenes.get(scene_id)
        if scene is None:
            raise not_found()
        run = Run("scene", scene_id, scene.name, request_id)
        return await self.finish(run, lambda: self._play(scene, run))

    async def try_source(self, ref: SourceRef, group_key: str, request_id: str = "-") -> Run:
        """Play a source from the last Apple Music read, with scene defaults."""
        if group_key not in self.config.groups:
            raise group_not_found(group_key)
        source = self.catalog.snapshot.find(ref)
        if source is None:
            raise source_not_listed()
        name = source.name[:MAX_LABEL].strip()
        scene = SceneConfig(name=name, group=group_key, source=ref)
        run = Run(
            "try",
            source.id,
            f"Try {name}",
            request_id,
            group=group_key,
            source_kind=ref.kind,
        )
        return await self.finish(run, lambda: self._play(scene, run))

    async def finish(self, run: Run, work: Callable[[], Awaitable[str]]) -> Run:
        """Do the work, record the outcome, and log it. ``hold`` sets the time limit."""
        try:
            message = await work()
        except RunFailure as failure:
            run.finish(False, failure.message)
            raise
        except TimeoutError as exc:
            run.finish(False, "Valence ran out of time talking to the players.")
            raise RunFailure(504, run.message) from exc
        except asyncio.CancelledError:
            run.finish(False, "Valence was stopped during this tap.")
            raise
        except Exception as exc:
            logger.exception("run_crashed", extra={"target": run.target_id})
            run.finish(False, "Valence hit an unexpected error. The log has the details.")
            raise RunFailure(500, run.message) from exc
        else:
            run.finish(True, message)
        finally:
            self.runs.add(run)
            _log_run(run)
        return run

    async def _play(self, scene: SceneConfig, run: Run) -> str:
        # Read Apple Music before the group lock. A browse can take many player calls,
        # and another tap on this group should not wait for it.
        source = await self._find_source(scene, self.catalog_readers(scene.group))
        names = set(self.group_rooms(scene.group))
        async with self.hold(self.groups_touching(names)):
            return await self._play_locked(scene, run, source)

    async def _play_locked(self, scene: SceneConfig, run: Run, source: Source | None) -> str:
        reads = await self.reader.read(self.group_rooms(scene.group))
        _refuse_fixed_groups(reads)
        leader = self._pick_leader(scene.group, reads, run)
        if source is None:
            # No player could read the list before. This leader may have a new address since.
            source = await self._find_source(scene, [leader.address])
        if source is None:
            raise self._unread_library(scene)
        await self._stop_first(scene, reads, run)
        for attempt in range(_LEADER_ATTEMPTS):
            if attempt > 0:
                reads = await self.reader.read(self.group_rooms(scene.group))
                tried = reads[leader.name]
                reads[leader.name] = tried.without()
                order, is_known = self.leader_order(scene.group), self.directory.is_known
                if tried.answered and choose_leader(order, reads, is_known) is None:
                    break
                leader = self._pick_leader(scene.group, reads, run)
            left_out = await self.applier.apply(
                plan_group(leader, reads, self.directory.is_known), run
            )
            run.down = [name for name, read in reads.items() if not read.answered]
            strangers = [
                n for n, r in reads.items() if follows_stranger(r, self.directory.is_known)
            ]
            for name in strangers:
                run.step(f"{name} follows a player that Valence does not know, so it stays there")
            run.left_out = [name for name in left_out + strangers if name not in run.down]
            before = await self._status_before_play(leader.address)
            if before is None:
                # Without the old queue, the new music cannot be told from the old.
                logger.warning("leader_status_unread", extra={"leader": leader.name})
                run.step(f"{leader.name} did not say what it plays, so it cannot lead")
                continue
            failed = await self._start(scene, source, leader, run)
            if failed is None:
                playing, failed = await self._confirm_playing(leader.address, scene, before)
                if playing:
                    run.leader = leader.name
                    absent = set(run.down) | set(run.left_out)
                    others = sum(1 for name in reads if name != leader.name and name not in absent)
                    return f"Playing {scene.name} in {leader.name} +{others}"
            logger.warning("leader_did_not_play", extra=_did_not_play(leader.name, failed))
            run.step(f"{leader.name} did not start playing")
        raise RunFailure(502, f"{scene.name} did not start playing.")

    def _pick_leader(self, group_key: str, reads: dict[str, RoomRead], run: Run) -> RoomRead:
        order = self.leader_order(group_key)
        leader = choose_leader(order, reads, self.directory.is_known)
        if leader is None:
            held_by = sorted(
                {name for read in reads.values() if (name := stuck_under(read, reads))}
            )
            if held_by:
                message = f"The rooms still follow {held_by[0]}, which is not answering."
                raise RunFailure(503, message)
            raise RunFailure(503, "No room in the group answered.")
        if leader.name != order[0]:
            logger.warning("leader_fallback", extra={"leader": leader.name, "room": order[0]})
            run.step(f"{order[0]} is not working, so {leader.name} leads")
        return leader

    async def _stop_first(self, scene: SceneConfig, reads: dict[str, RoomRead], run: Run) -> None:
        if scene.stop_first == "never":
            return
        # A Stop sent to a follower stops its whole group. A room that follows a room outside
        # this scene only leaves that group, and the music there goes on.
        rooms = {read.endpoint for read in reads.values()}
        targets = [
            read
            for read in reads.values()
            if read.working
            and read.status is not None
            and read.sync is not None
            and (read.sync.master is None or read.sync.master in rooms)
            and (scene.stop_first == "always" or read.status.is_outside_bluos)
        ]
        await asyncio.gather(*(self._stop(read, run) for read in targets))

    async def _stop(self, read: RoomRead, run: Run) -> None:
        try:
            await self.client.stop(read.address)
            source = read.status.service if read.status is not None else ""
            run.step(f"Stopped {read.name} ({source or 'unknown source'})")
        except PlayerError as exc:
            run.step(f"Stop {read.name} failed: {exc.reason}")

    async def _start(
        self, scene: SceneConfig, source: Source, leader: RoomRead, run: Run
    ) -> PlayerError | None:
        """Send the play link. The player's error when the leader refused it, otherwise None."""
        queue = _plays_queue(scene.source.kind)
        use_shuffle_link = queue and scene.shuffle and source.shuffle_path
        path = source.shuffle_path if use_shuffle_link else source.play_path
        try:
            await self.client.play_path(leader.address, path)
        except PlayerError as exc:
            run.step(f"Play call failed: {exc.reason}")
            return exc
        run.step(f"Sent {source.name or scene.name}")
        if queue:
            try:
                if not use_shuffle_link:
                    await self.client.shuffle(leader.address, scene.shuffle)
                await self.client.repeat(leader.address, scene.repeat)
            except PlayerError as exc:
                logger.warning(
                    "shuffle_repeat_failed",
                    extra={
                        "leader": leader.name,
                        "outcome": exc.kind,
                        "path": exc.path,
                        "detail": exc.detail,
                    },
                )
                run.leader = leader.name
                run.step(f"Shuffle or repeat call failed: {exc.reason}")
                raise RunFailure(
                    502, f"{scene.name} started, but shuffle or repeat did not change."
                ) from exc
        return None

    async def _status_before_play(self, leader: Endpoint) -> PlayerStatus | None:
        """The status before the play link. A missed read is tried again, so the old
        queue is known before the new music is accepted."""
        for _ in range(_STATUS_ATTEMPTS):
            found = await self._status_or_none(leader)
            if found is not None:
                return found
            await asyncio.sleep(_CONFIRM_POLL_SECONDS)
        return None

    async def _find_source(self, scene: SceneConfig, readers: list[Endpoint]) -> Source | None:
        """The play link from the cache or a read, or None when no player could read the
        list. A whole list without the source fails here, before the group changes."""
        source = await self.catalog.search(readers, scene.source)
        if source is None and self.catalog.snapshot.is_whole(scene.source.kind):
            raise _source_gone(scene)
        return source

    def _unread_library(self, scene: SceneConfig) -> RunFailure:
        if self.catalog.snapshot.is_cut(scene.source.kind):
            return RunFailure(502, f"{scene.name} is not in the part of the list that was read.")
        return RunFailure(502, "Valence could not read Apple Music from the players.")

    async def _status_or_none(self, leader: Endpoint) -> PlayerStatus | None:
        try:
            return await self.client.status(leader)
        except PlayerError:
            return None

    async def _confirm_playing(
        self, leader: Endpoint, scene: SceneConfig, before: PlayerStatus
    ) -> tuple[bool, PlayerError | None]:
        """Wait for the leader to play this scene's source. The old music does not count.

        Returns whether it plays, and when it does not, the error from the last status
        read if that read failed.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.settings.play_confirm_seconds
        while True:
            status: PlayerStatus | None = None
            unread: PlayerError | None = None
            try:
                status = await self.client.status(leader)
            except PlayerError as exc:
                unread = exc
            if status is not None and plays_scene(status, scene, before):
                return True, None
            if loop.time() >= deadline:
                return False, unread
            await asyncio.sleep(_CONFIRM_POLL_SECONDS)


def _plays_queue(kind: str) -> bool:
    """Playlists and albums start a queue. Stations do not."""
    return kind in {"playlist", "album"}


def _did_not_play(leader: str, failed: PlayerError | None) -> dict[str, str]:
    """Log fields for a leader that did not play: the failed call (the play link, or the
    last status read), or "not_playing" when the player answered and did not play."""
    if failed is None:
        return {"leader": leader, "outcome": "not_playing", "detail": ""}
    return {
        "leader": leader,
        "outcome": failed.kind,
        "path": failed.path,
        "detail": failed.detail,
    }


def _source_gone(scene: SceneConfig) -> RunFailure:
    if scene.source.kind == "album":
        return RunFailure(
            422, f"No album play link has been read yet, so {scene.name} cannot play."
        )
    if scene.source.kind == "playlist":
        return RunFailure(422, f"{scene.name} is no longer in your library.")
    return RunFailure(422, f"{scene.name} is no longer in Apple Music radio.")


def plays_scene(status: PlayerStatus, scene: SceneConfig, before: PlayerStatus) -> bool:
    """True when ``status`` shows the scene's source playing, not what played ``before``."""
    if not status.is_playing:
        return False
    if scene.source.kind == "station":
        return _station_id(status.stream_url) == scene.source.id
    # A playlist or album starts a new queue. Music from outside BluOS has none.
    return bool(status.queue_id) and status.queue_id != before.queue_id


def _station_id(stream_url: str) -> str:
    return stream_url.rsplit(":", 1)[-1]


def _refuse_fixed_groups(reads: dict[str, RoomRead]) -> None:
    fixed = fixed_group_rooms(reads)
    if fixed:
        raise RunFailure(409, f"{fixed[0]} is in a fixed group. Release it in the BluOS app first.")


def _log_run(run: Run) -> None:
    level = logging.INFO if run.ok else logging.WARNING
    logger.log(
        level,
        "run_done",
        extra={
            "kind": run.kind,
            "target": run.target_id,
            "outcome": "ok" if run.ok else "failed",
            "detail": run.message,
            "leader": run.leader,
            "down": run.down,
            "left_out": run.left_out,
            "duration_ms": run.duration_ms,
        },
    )
