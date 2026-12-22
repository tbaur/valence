# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Carry out a group plan, then check what the leader reports."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from app.bluos.client import BluOSClient, PlayerError
from app.discovery.directory import RoomDirectory
from app.endpoints import Endpoint
from app.play.plan import GroupPlan
from app.play.runs import Run

logger = logging.getLogger(__name__)

_POLL_SECONDS = 0.5


async def poll_until(is_done: Callable[[], Awaitable[bool]], seconds: float) -> float | None:
    """How long it took until ``is_done``, or None when ``seconds`` were not enough."""
    loop = asyncio.get_running_loop()
    started = loop.time()
    while not await is_done():
        if loop.time() >= started + seconds:
            return None
        await asyncio.sleep(_POLL_SECONDS)
    return loop.time() - started


class GroupApplier:
    """Sends the sync calls. AddSlave answers before the join is done, so the
    leader's list is polled for ``join_seconds`` before a room gets a second try."""

    def __init__(self, client: BluOSClient, directory: RoomDirectory, join_seconds: float) -> None:
        self._client = client
        self._directory = directory
        self._join_seconds = join_seconds

    async def apply(self, plan: GroupPlan, run: Run) -> list[str]:
        """Make the group. Returns the rooms that did not join. A room that will not join
        is reported, not fatal, so the others still play."""
        if plan.is_right:
            run.step(f"Group already right under {plan.leader.name}")
            return []
        removed: list[Endpoint] = []
        for master, follower in plan.removals:
            await self.remove(run, master, follower)
            removed.append(follower)
        await self._wait_until_free(removed, run)
        for follower in plan.additions:
            await self._send(run, "AddSlave", plan.leader.address, follower)
        return await self._confirm(plan, run)

    async def _confirm(self, plan: GroupPlan, run: Run) -> list[str]:
        leader = plan.leader.address
        wanted = set(plan.wanted)
        joined = await self._wait_for(leader, wanted, self._join_seconds, run)
        missing = [follower for follower in plan.wanted if follower not in joined]
        for follower in missing:
            await self._send(run, "AddSlave", leader, follower)
        if missing:
            joined = await self._wait_for(leader, wanted, self._join_seconds / 2, run)
        left_out = [self._directory.name_for(f) for f in plan.wanted if f not in joined]
        for name in left_out:
            run.step(f"{name} did not join")
        if not left_out:
            run.step(f"Group set under {plan.leader.name} with {len(plan.wanted)} followers")
        return left_out

    async def _wait_for(
        self, leader: Endpoint, wanted: set[Endpoint], seconds: float, run: Run
    ) -> set[Endpoint]:
        """The leader's followers once ``wanted`` have all joined, or the last answer when
        time is up. A read that fails is retried, since a join is when a leader answers late."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + seconds
        joined: set[Endpoint] = set()
        failure = ""
        while True:
            try:
                joined = set((await self._client.sync_status(leader)).followers)
            except PlayerError as exc:
                failure = exc.reason
            if wanted <= joined or loop.time() >= deadline:
                break
            await asyncio.sleep(_POLL_SECONDS)
        if failure and not wanted <= joined:
            run.step(f"Could not confirm the group: {failure}")
        return joined

    async def _wait_until_free(self, followers: list[Endpoint], run: Run) -> None:
        """AddSlave waits until the rooms have left their old leaders."""
        # Only known players are asked, whatever addresses a leader lists.
        waiting = [ep for ep in dict.fromkeys(followers) if self._directory.is_known(ep)]
        waited = await asyncio.gather(*(self.seconds_until_free(ep) for ep in waiting))
        for follower, seconds in zip(waiting, waited, strict=True):
            if seconds is None:
                run.step(f"{self._directory.name_for(follower)} has not left its leader yet")

    async def seconds_until_free(self, follower: Endpoint) -> float | None:
        """How long the room took to leave its group, or None when it did not. RemoveSlave
        answers before the room has left."""
        return await poll_until(lambda: self._is_free(follower), self._join_seconds)

    async def _is_free(self, follower: Endpoint) -> bool:
        try:
            return (await self._client.sync_status(follower)).master is None
        except PlayerError:
            return False

    async def remove(self, run: Run, leader: Endpoint, follower: Endpoint) -> bool:
        """Take a follower from its leader. False when the leader refused or did not answer."""
        return await self._send(run, "RemoveSlave", leader, follower)

    async def _send(self, run: Run, verb: str, leader: Endpoint, follower: Endpoint) -> bool:
        name = self._directory.name_for(follower)
        try:
            if verb == "AddSlave":
                await self._client.add_follower(leader, follower)
            else:
                await self._client.remove_follower(leader, follower)
        except PlayerError as exc:
            logger.warning(
                "sync_call_failed",
                extra={
                    "path": verb,
                    "room": name,
                    "leader": str(leader),
                    "outcome": exc.kind,
                    "detail": exc.detail,
                },
            )
            run.step(f"{verb} {name} failed: {exc.reason}")
            return False
        run.step(f"{verb} {name} on {self._directory.name_for(leader)}")
        return True
