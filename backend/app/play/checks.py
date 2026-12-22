# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Read-only checks for the web UI, the API, and `valence check --live`."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from app.bluos.client import is_https_link
from app.bluos.models import PlayerStatus
from app.config.models import SceneConfig
from app.endpoints import Endpoint
from app.play.engine import Engine
from app.play.house import RoomRead
from app.play.plan import choose_leader, current_leader, fixed_group_rooms, plan_group

_UNREAD = "Apple Music could not be read, so the source was not checked."
GroupState = Literal["right", "wrong", "fallback", "fixed", "down"]
# leads: leads this group now. follows: follows this group's leader. elsewhere: in
# another sync group. alone: in no group. down: did not answer.
MemberRole = Literal["leads", "follows", "elsewhere", "alone", "down"]


@dataclass
class MemberReport:
    """What one room of a group is doing right now."""

    name: str
    role: MemberRole
    detail: str = ""


@dataclass
class NowPlaying:
    state: str
    title: str
    subtitle: str
    service: str
    # Only an https address, so the page can show it without mixed content.
    image: str = ""


@dataclass
class GroupReport:
    key: str
    state: GroupState
    # The room that leads now, or "" while the rooms are not grouped.
    leader: str = ""
    # The room that the next scene makes the leader, or "" when none can lead.
    next_leader: str = ""
    playing: bool = False
    rooms: list[str] = field(default_factory=list)
    # The configured leaders, in order. Empty means the first room that answers leads.
    leaders: list[str] = field(default_factory=list)
    extra_rooms: list[str] = field(default_factory=list)
    down: list[str] = field(default_factory=list)
    detail: str = ""
    members: list[MemberReport] = field(default_factory=list)
    now_playing: NowPlaying | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


async def group_report(engine: Engine, group_key: str) -> GroupReport:
    reads = await engine.reader.read(engine.group_rooms(group_key), is_page_read=True)
    order = engine.leader_order(group_key)
    config = engine.config.groups[group_key]
    report = GroupReport(
        key=group_key,
        state="wrong",
        rooms=list(config.rooms),
        leaders=list(config.leaders),
        extra_rooms=[
            room for room in engine.store.extra_rooms(group_key) if room not in config.rooms
        ],
        down=[name for name, read in reads.items() if not read.working],
    )
    fixed = fixed_group_rooms(reads)
    leader = current_leader(order, reads)
    is_known = engine.directory.is_known
    next_leader = choose_leader(order, reads, is_known)
    if leader is not None and leader.status is not None:
        report.leader = leader.name
        report.playing = leader.status.is_playing
        report.now_playing = await _now_playing(engine, leader, leader.status)
    report.next_leader = next_leader.name if next_leader is not None else ""
    if fixed:
        report.state, report.detail = "fixed", f"{fixed[0]} is in a fixed group"
    elif next_leader is None:
        report.state, report.detail = "down", "No room in the group answered"
    elif not plan_group(next_leader, reads, is_known).is_right:
        report.detail = "The next scene will set the group"
    elif next_leader.name != order[0]:
        report.state = "fallback"
        report.detail = f"{order[0]} is not working, so {next_leader.name} leads"
    else:
        report.state = "right"
    names = _names_by_endpoint(engine, reads)
    report.members = [_member(read, leader, names) for read in reads.values()]
    return report


def _names_by_endpoint(engine: Engine, reads: dict[str, RoomRead]) -> dict[Endpoint, str]:
    names = {room.endpoint: room.name for room in engine.directory.rooms() if room.endpoint}
    names.update({read.endpoint: read.name for read in reads.values() if read.endpoint})
    return names


def _member(read: RoomRead, leader: RoomRead | None, names: dict[Endpoint, str]) -> MemberReport:
    if read.sync is None or read.status is None:
        return MemberReport(read.name, "down", "Not answering")
    sync = read.sync
    if leader is not None and read.name == leader.name:
        return MemberReport(read.name, "leads", "Leads the group")
    if sync.master is not None:
        if leader is not None and sync.master == leader.endpoint:
            return MemberReport(read.name, "follows", f"Follows {leader.name}")
        master = names.get(sync.master, str(sync.master))
        return MemberReport(read.name, "elsewhere", f"Follows {master}")
    if sync.followers:
        return MemberReport(read.name, "elsewhere", "Leads another group")
    is_playing = read.status.is_playing
    return MemberReport(read.name, "alone", "Playing on its own" if is_playing else "Idle")


async def _now_playing(engine: Engine, leader: RoomRead, status: PlayerStatus) -> NowPlaying:
    image = status.image if is_https_link(status.image) else ""
    if not image and leader.endpoint is not None:
        image = await engine.client.artwork_link(leader.endpoint, status.image)
    service = status.service_name or status.service
    return NowPlaying(status.state, status.title, status.subtitle, service, image)


def scene_health(engine: Engine, scene_id: str, scene: SceneConfig) -> dict[str, Any]:
    """Health from the room cache and the cached catalog. Makes no player calls."""
    snapshot = engine.catalog.snapshot
    source = snapshot.resolve(scene.source)
    problems = [] if source is not None else [_missing_source(engine, scene)]
    for room in engine.group_rooms(scene.group):
        if engine.directory.endpoint_for(room) is None:
            problems.append(f"{room} has not been found on the network.")
        elif engine.directory.is_missing(room):
            problems.append(f"{room} was missing from the last scan.")
        if room in engine.directory.repeated_names:
            problems.append(f"Two players are named {room}. Rename one in the BluOS app.")
    return {
        "id": scene_id,
        "name": scene.name,
        "group": scene.group,
        "source": scene.source.model_dump(),
        "source_name": source.name if source else "",
        "source_image": source.image if source else "",
        "shuffle": scene.shuffle,
        "repeat": scene.repeat,
        "stop_first": scene.stop_first,
        "healthy": not problems,
        "problems": problems,
        # Found, or the menus of its kind were read to the end. An empty library counts.
        "catalog_loaded": source is not None or snapshot.is_whole(scene.source.kind),
    }


def _missing_source(engine: Engine, scene: SceneConfig) -> str:
    """Why a source that was not found is not there."""
    kind = scene.source.kind
    if not engine.catalog.snapshot.is_whole(kind):
        return _UNREAD
    if kind == "album":
        return "No album play link has been read yet."
    where = "library" if kind == "playlist" else "Apple Music radio list"
    return f"The {kind} {scene.source.id} is not in the {where}."


async def check_scene(engine: Engine, scene_id: str, *, is_new_read: bool = True) -> dict[str, Any]:
    """Whether a scene would play, from the live players and a new read of Apple Music.
    ``problems`` say why it would not. ``notes`` name the rooms that it would leave out.
    Without ``is_new_read``, a caller that checks many scenes has just read it."""
    scene = engine.config.scenes[scene_id]
    report, source = await asyncio.gather(
        group_report(engine, scene.group),
        engine.catalog.search(
            engine.catalog_readers(scene.group), scene.source, is_new_read=is_new_read
        ),
    )
    problems = [report.detail] if report.state in ("fixed", "down") else []
    if source is None:
        problems.append(_missing_source(engine, scene))
    elif engine.catalog.snapshot.is_stale(scene.source):
        problems.append(_UNREAD)
    return {
        "ok": not problems,
        "problems": problems,
        "notes": [f"{room} does not answer, so it would be left out." for room in report.down],
        "group": report.to_dict(),
    }
