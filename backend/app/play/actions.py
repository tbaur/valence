# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Actions: stop all, break all, and adding rooms to a group or removing them."""

from __future__ import annotations

import asyncio

from app.bluos.client import PlayerError
from app.bluos.models import SyncStatus
from app.config.models import (
    AddRoomsAction,
    BreakAllAction,
    RemoveRoomsAction,
    StopAllAction,
)
from app.endpoints import Endpoint
from app.play.engine import Engine
from app.play.errors import RunFailure, not_found
from app.play.grouping import poll_until
from app.play.house import RoomRead
from app.play.plan import current_leader, follows_stranger, plan_group
from app.play.runs import Run

_STOP_ATTEMPTS = 2


async def run_action(engine: Engine, action_id: str, request_id: str = "-") -> Run:
    action = engine.config.actions.get(action_id)
    if action is None:
        raise not_found()
    run = Run("action", action_id, action.name, request_id)
    if isinstance(action, StopAllAction | BreakAllAction):
        stop_leaders = isinstance(action, StopAllAction)
        return await engine.finish(run, lambda: _break_everything(engine, run, stop_leaders))
    if isinstance(action, AddRoomsAction):
        return await engine.finish(run, lambda: _add_rooms(engine, action, run))
    return await engine.finish(run, lambda: _remove_rooms(engine, action, run))


async def _break_everything(engine: Engine, run: Run, stop_leaders: bool) -> str:
    """Break every sync group. Stop the freed players once they have left it, and the leaders
    too for stop all. Every known room is asked, also one that the last scan missed, because
    it may be back and playing. Clear the added rooms only when every player is free and
    stopped. When no player answers, nothing was stopped or ungrouped, so the tap fails."""
    async with engine.hold(list(engine.config.groups)):
        directory = engine.directory
        syncs = await _ask_everyone(engine, run)
        if not syncs:
            raise RunFailure(503, "No player answered.")
        leaders = [sync for sync in syncs if sync.leads and not sync.fixed_group]
        refused = await asyncio.gather(*(_release(engine, sync, run) for sync in leaders))
        followers = {follower for sync in leaders for follower in sync.followers}
        there = {sync.endpoint for sync in syncs}
        others = [sync.endpoint for sync in syncs if sync.endpoint not in followers]
        # The leaders do not wait, so the music stops at once.
        failures = await asyncio.gather(
            *(_stop_once_free(engine, ep, run) for ep in sorted(followers & there)),
            *(_stop_or_say(engine, ep, run) for ep in (others if stop_leaders else [])),
        )
        # A follower that is off cannot say whether it is free, so its leader's answer counts.
        # Only a leader can let its followers go, and some leaders did not answer.
        stuck = [directory.name_for(ep) for held in refused for ep in held if ep not in there]
        stuck += [s.name for s in syncs if s.master and s.master not in there and not s.fixed_group]
        problems = [f"{name} did not leave its group." for name in stuck]
        problems += [failure for failure in failures if failure]
        if problems:
            raise RunFailure(502, problems[0])
        engine.store.clear_extra_rooms()
    if stop_leaders:
        return f"Stopped {_players(len(syncs))}"
    grouped = len(followers) + len(leaders)
    return f"Ungrouped {_players(grouped)}" if grouped else "No players were grouped"


async def _stop_once_free(engine: Engine, endpoint: Endpoint, run: Run) -> str:
    """Let a room leave its group, then stop it. Why that failed, or ""."""
    if not await _has_left(engine, endpoint, run):
        return f"{engine.directory.name_for(endpoint)} did not leave its group."
    return await _stop_or_say(engine, endpoint, run)


async def _stop_or_say(engine: Engine, endpoint: Endpoint, run: Run) -> str:
    is_stopped = await _stop(engine, endpoint, run)
    return "" if is_stopped else f"{engine.directory.name_for(endpoint)} did not stop."


def _players(count: int) -> str:
    return f"{count} {'player' if count == 1 else 'players'}"


async def _ask_everyone(engine: Engine, run: Run) -> list[SyncStatus]:
    """What every known player says about its group. A player that is grouped with one that
    is not known may have a new neighbor, so a scan looks for it and all are asked again."""
    answers = await _ask_known(engine)
    neighbors = {ep for sync in answers.values() if sync is not None for ep in sync.neighbors}
    if not all(engine.directory.is_known(endpoint) for endpoint in neighbors):
        await engine.directory.learn(neighbors)
        answers = await _ask_known(engine)
    run.down = [engine.directory.name_for(ep) for ep, sync in answers.items() if sync is None]
    return [sync for sync in answers.values() if sync is not None]


async def _ask_known(engine: Engine) -> dict[Endpoint, SyncStatus | None]:
    endpoints = [ep for ep in (room.endpoint for room in engine.directory.rooms()) if ep]
    syncs = await asyncio.gather(*(_sync_or_none(engine, ep) for ep in endpoints))
    return dict(zip(endpoints, syncs, strict=True))


async def _release(engine: Engine, leader: SyncStatus, run: Run) -> list[Endpoint]:
    """Remove every follower from one leader. Returns the ones that it did not confirm.
    Calls to one leader go one at a time."""
    return [
        follower
        for follower in leader.followers
        if not await engine.applier.remove(run, leader.endpoint, follower)
    ]


async def _add_rooms(engine: Engine, action: AddRoomsAction, run: Run) -> str:
    """Save the rooms as added. If the group is playing, they join now."""
    names = set(engine.group_rooms(action.group)) | set(action.rooms)
    async with engine.hold(engine.groups_touching(names)):
        return await _add_rooms_locked(engine, action, run)


async def _add_rooms_locked(engine: Engine, action: AddRoomsAction, run: Run) -> str:
    names = engine.group_rooms(action.group)
    reads = await engine.reader.read(names + [r for r in action.rooms if r not in names])
    run.down = [name for name, read in reads.items() if not read.working]
    if any(read.sync is not None and read.sync.fixed_group for read in reads.values()):
        raise RunFailure(409, "A room is in a fixed group. Release it in the BluOS app first.")
    is_saved = engine.store.add_extra_rooms(action.group, action.rooms)
    leader = _playing_leader(engine, action, reads)
    if leader is None:
        message = f"{', '.join(action.rooms)} will join on the next scene"
        run.step(message)
    else:
        message = await _join(engine, action, leader, reads, run)
    if not is_saved:
        raise RunFailure(500, f"{message}, but Valence could not save that for a restart.")
    return message


async def _join(
    engine: Engine,
    action: AddRoomsAction,
    leader: RoomRead,
    reads: dict[str, RoomRead],
    run: Run,
) -> str:
    """Put the rooms under the leader that plays. Only these rooms move. The next scene
    fixes the rest of the group."""
    joining = [name for name in action.rooms if name != leader.name]
    plan = plan_group(
        leader,
        {name: reads[name] for name in (leader.name, *joining)},
        engine.directory.is_known,
        keep_others=True,
    )
    left_out = await engine.applier.apply(plan, run)
    run.leader = leader.name
    run.left_out = [name for name in left_out if name not in run.down]
    strangers = [n for n in joining if follows_stranger(reads[n], engine.directory.is_known)]
    missed = [n for n in joining if n in run.down or n in run.left_out or n in strangers]
    if missed:
        raise RunFailure(502, f"{missed[0]} did not join the group.")
    if not joining:
        return f"{leader.name} already leads the group"
    return f"Added {', '.join(joining)} to {leader.name}"


def _playing_leader(
    engine: Engine, action: AddRoomsAction, reads: dict[str, RoomRead]
) -> RoomRead | None:
    """The room that leads this group and plays, or None when the group is not playing.

    One room that plays on its own is not the group, unless the group has no other. That
    also keeps a new room that already plays from pulling the group onto its music.
    """
    order = engine.leader_order(action.group)
    own = [name for name in order if name not in action.rooms]
    leader = current_leader(order, {name: reads[name] for name in order})
    if leader is None and len(own) == 1:
        only = reads[own[0]]
        leader = only if only.sync is not None and only.sync.master is None else None
    if leader is None or leader.status is None or not leader.status.is_playing:
        return None
    followers = leader.sync.followers if leader.sync is not None else ()
    has_company = any(reads[name].endpoint in followers for name in own if name != leader.name)
    return leader if has_company or own == [leader.name] else None


async def _remove_rooms(engine: Engine, action: RemoveRoomsAction, run: Run) -> str:
    """Take the rooms out of the group and stop them. A room that did not answer, or
    that will not leave, stays added, so the next scene still includes it. A room that
    was never added and does not play with the group is left alone."""
    names = set(engine.group_rooms(action.group)) | set(action.rooms)
    async with engine.hold(engine.groups_touching(names)):
        return await _remove_rooms_locked(engine, action, run)


async def _remove_rooms_locked(engine: Engine, action: RemoveRoomsAction, run: Run) -> str:
    added = engine.store.extra_rooms(action.group)
    group = {engine.directory.endpoint_for(name) for name in engine.group_rooms(action.group)}
    reads = await engine.reader.read(action.rooms)
    missed: list[str] = []
    stuck: list[str] = []
    playing: list[str] = []
    removed: list[str] = []
    for name, read in reads.items():
        master = read.sync.master if read.sync is not None else None
        if read.sync is None or read.endpoint is None:
            run.down.append(name)
            missed.append(name)
        elif name not in added and (master is None or master not in group):
            run.step(f"{name} was not in the group, so nothing changed for it")
        elif not await _stand_alone(engine, read, run):
            stuck.append(name)
        elif not await _stop(engine, read.address, run):
            playing.append(name)
        else:
            removed.append(name)
    stayed = missed + stuck + playing
    engine.store.remove_extra_rooms(
        action.group, [name for name in action.rooms if name not in stayed]
    )
    if missed:
        where = ", so it is still in the group" if missed[0] in added else ""
        raise RunFailure(503, f"{missed[0]} did not answer{where}.")
    if stuck:
        raise RunFailure(502, f"{stuck[0]} did not leave the group.")
    if playing:
        raise RunFailure(502, f"{playing[0]} did not stop.")
    if not removed:
        return f"{', '.join(action.rooms)} {_were(action.rooms)} not in the group"
    return f"Removed {', '.join(removed)}"


def _were(names: list[str]) -> str:
    return "was" if len(names) == 1 else "were"


async def _stand_alone(engine: Engine, read: RoomRead, run: Run) -> bool:
    """Take one room out of its group, or its group away from it. False when that failed."""
    if read.sync is not None and read.sync.master is not None:
        if not engine.directory.is_known(read.sync.master):
            run.step(f"{read.name} follows a player that Valence does not know")
            return False
        return await _leave(engine, read, read.sync.master, run)
    return await _free_followers(engine, read, run)


async def _free_followers(engine: Engine, read: RoomRead, run: Run) -> bool:
    """Release the rooms that follow this one, so a Stop does not reach them. False when
    one is still held."""
    for follower in read.sync.followers if read.sync is not None else ():
        is_free = await engine.applier.remove(run, read.address, follower)
        if engine.directory.is_known(follower):
            is_free = await engine.applier.seconds_until_free(follower) is not None
        if not is_free:
            run.step(f"{read.name} is still leading, so it was not stopped")
            return False
    return True


async def _leave(engine: Engine, read: RoomRead, leader: Endpoint, run: Run) -> bool:
    """Send RemoveSlave for one room and wait until it is free. False if it stayed."""
    await engine.applier.remove(run, leader, read.address)
    return await _has_left(engine, read.address, run)


async def _has_left(engine: Engine, endpoint: Endpoint, run: Run) -> bool:
    """Wait for a room to leave its group. A Stop sent to a follower stops the whole
    group, and RemoveSlave answers before the room has left. False if it never left."""
    name = engine.directory.name_for(endpoint)
    waited = await engine.applier.seconds_until_free(endpoint)
    if waited is None:
        run.step(f"{name} still follows a leader, so it was not stopped")
        return False
    run.step(f"{name} left the group after {waited:.1f} s")
    return True


async def _sync_or_none(engine: Engine, endpoint: Endpoint) -> SyncStatus | None:
    try:
        return await engine.client.sync_status(endpoint)
    except PlayerError:
        return None


async def _stop(engine: Engine, endpoint: Endpoint, run: Run) -> bool:
    """Stop one player. The call can fail although the player goes quiet, so then what it
    plays decides. When it still plays, the call may have been lost and is sent once more."""
    name = engine.directory.name_for(endpoint)
    for _ in range(_STOP_ATTEMPTS):
        try:
            await engine.client.stop(endpoint)
            run.step(f"Stopped {name}")
            return True
        except PlayerError as exc:
            run.step(f"Stop {name} failed: {exc.reason}")
        seconds = engine.settings.sync_settle_seconds / _STOP_ATTEMPTS
        if await poll_until(lambda: _is_quiet(engine, endpoint), seconds) is not None:
            run.step(f"{name} is not playing")
            return True
    return False


async def _is_quiet(engine: Engine, endpoint: Endpoint) -> bool:
    try:
        return not (await engine.client.status(endpoint)).is_playing
    except PlayerError:
        return False
