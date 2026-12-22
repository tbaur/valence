# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Choose the leader and work out which sync calls turn the rooms into one group.

Pure functions over what the rooms reported, so every case is testable without players.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.endpoints import Endpoint
from app.play.house import RoomRead


@dataclass(frozen=True)
class GroupPlan:
    leader: RoomRead
    wanted: tuple[Endpoint, ...]
    # (leader, follower) pairs to send RemoveSlave to, in order.
    removals: tuple[tuple[Endpoint, Endpoint], ...] = ()
    additions: tuple[Endpoint, ...] = field(default=())

    @property
    def is_right(self) -> bool:
        return not self.removals and not self.additions


def current_leader(order: list[str], reads: dict[str, RoomRead]) -> RoomRead | None:
    """The room that leads this group right now, or None when the rooms are not grouped.

    That is the room with the most group rooms as followers, whoever should lead next. A
    room that is the only one to answer is the whole group.
    """
    rooms = {read.endpoint for read in reads.values() if read.endpoint is not None}
    answered = [reads[name] for name in order if name in reads and reads[name].answered]
    if len(answered) == 1 and answered[0].sync is not None and answered[0].sync.master is None:
        return answered[0]
    leads = [(len(rooms & set(read.sync.followers)), read) for read in answered if read.sync]
    most = max((count for count, _read in leads), default=0)
    return next((read for count, read in leads if count == most), None) if most else None


def choose_leader(
    order: list[str], reads: dict[str, RoomRead], is_known: Callable[[Endpoint], bool]
) -> RoomRead | None:
    """The first room in the leader order that is working and free to lead."""
    for name in order:
        read = reads.get(name)
        if (
            read is not None
            and read.working
            and stuck_under(read, reads) is None
            and not follows_stranger(read, is_known)
        ):
            return read
    return None


def stuck_under(read: RoomRead, reads: dict[str, RoomRead]) -> str | None:
    """The group room that ``read`` follows when that room did not answer.

    Only the leader can release a follower, so such a room cannot be moved or lead.
    """
    master = read.sync.master if read.sync is not None else None
    for other in reads.values():
        if master is not None and other.endpoint == master and other.sync is None:
            return other.name
    return None


def follows_stranger(read: RoomRead, is_known: Callable[[Endpoint], bool]) -> bool:
    """True when the room follows a player that no scan found. Only that player could let
    the room go, and Valence sends it nothing."""
    master = read.sync.master if read.sync is not None else None
    return master is not None and not is_known(master)


def fixed_group_rooms(reads: dict[str, RoomRead]) -> list[str]:
    return [read.name for read in reads.values() if read.sync is not None and read.sync.fixed_group]


def plan_group(
    leader: RoomRead,
    reads: dict[str, RoomRead],
    is_known: Callable[[Endpoint], bool],
    *,
    keep_others: bool = False,
) -> GroupPlan:
    """Calls that make ``leader`` lead every other room that answered, and nothing else.
    With ``keep_others``, its other followers stay too, so rooms can be added to a group.
    The commands go to leaders, and only to one that ``is_known``.

    A room that may not lead, such as a leader that did not start playing, still
    follows. A room that is down but still listed as a follower stays. It is part
    of the group, and it rejoins the music when it comes back.
    """
    address = leader.address
    followers = leader.sync.followers if leader.sync is not None else ()
    mine = {read.endpoint for read in reads.values() if read.endpoint is not None}
    wanted = sorted(
        read.endpoint
        for read in reads.values()
        if read.answered
        and read.endpoint is not None
        and read.name != leader.name
        and not follows_stranger(read, is_known)
    )
    removals: list[tuple[Endpoint, Endpoint]] = []
    for read in reads.values():
        if not follows_stranger(read, is_known):
            removals.extend(_removals_for(read, leader))
    if not keep_others:
        removals.extend((address, follower) for follower in followers if follower not in mine)
    additions = [endpoint for endpoint in wanted if endpoint not in followers]
    return GroupPlan(
        leader=leader,
        wanted=tuple(wanted),
        removals=tuple(dict.fromkeys(removals)),
        additions=tuple(additions),
    )


def _removals_for(read: RoomRead, leader: RoomRead) -> list[tuple[Endpoint, Endpoint]]:
    """Take a room out of a group that is not this one, and empty any group it leads.

    A room that answered but may not lead, such as a leader that did not start
    playing, still gets its group emptied. A room that did not answer cannot be changed.
    """
    sync, endpoint = read.sync, read.endpoint
    if sync is None or endpoint is None:
        return []
    found: list[tuple[Endpoint, Endpoint]] = []
    if sync.master is not None and sync.master != leader.endpoint:
        found.append((sync.master, endpoint))
    if read.name != leader.name:
        found.extend((endpoint, follower) for follower in sync.followers)
    return found
