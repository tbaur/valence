# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""What Valence reads from ``/SyncStatus`` and ``/Status``."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

from app.bluos.xml import attribute, child_text, short_text
from app.endpoints import Endpoint, make_endpoint, parse_endpoint

# Attributes a player shows on SyncStatus while it is in a fixed group from the BluOS app.
# The BluOS API document covers no commands for fixed groups, so Valence leaves them alone.
FIXED_GROUP_ATTRIBUTES = ("zone", "zoneMaster", "zoneSlave")
PLAYING_STATES = frozenset({"play", "stream"})
# Sources that come from outside BluOS. Tidal Connect is not one of them, because it is not
# known how a player reports it.
_OUTSIDE_SERVICES = ("airplay", "raat", "capture")


@dataclass(frozen=True)
class SyncStatus:
    """One player's place in a sync group."""

    endpoint: Endpoint
    name: str
    model: str
    master: Endpoint | None
    followers: tuple[Endpoint, ...] = ()
    fixed_group: bool = False
    # Where the player says it is. Calls go to the address that answered, whatever this says.
    reported: Endpoint | None = None

    @property
    def neighbors(self) -> set[Endpoint]:
        """The players that it says it is grouped with."""
        return {*self.followers} | ({self.master} if self.master is not None else set())

    @property
    def leads(self) -> bool:
        return self.master is None and bool(self.followers)


@dataclass(frozen=True)
class PlayerStatus:
    """The part of ``/Status`` that says what a player is doing."""

    state: str
    service: str
    stream_url: str
    title: str
    subtitle: str = ""
    image: str = ""
    # The play queue's id. A playlist start gives it a new value. A station start keeps it.
    queue_id: str = ""
    # The name BluOS shows for the service, such as "Apple Music" for AppleMusic.
    service_name: str = ""

    @property
    def is_playing(self) -> bool:
        return self.state in PLAYING_STATES

    @property
    def is_outside_bluos(self) -> bool:
        """True for AirPlay, Roon, and capture inputs."""
        source = f"{self.service} {self.stream_url}".lower()
        return any(name in source for name in _OUTSIDE_SERVICES)


def parse_sync_status(root: ET.Element, asked: Endpoint) -> SyncStatus | None:
    if root.tag != "SyncStatus":
        return None
    followers: list[Endpoint] = []
    for slave in root.findall("slave"):
        port = attribute(slave, "port")
        if not port:
            continue
        follower = make_endpoint(attribute(slave, "id"), port)
        if follower is not None:
            followers.append(follower)
    return SyncStatus(
        endpoint=asked,
        name=short_text(root.get("name")),
        model=short_text(root.get("modelName")) or short_text(root.get("model")),
        master=_master(root),
        followers=tuple(sorted(followers)),
        fixed_group=any(name in root.attrib for name in FIXED_GROUP_ATTRIBUTES),
        reported=parse_endpoint(attribute(root, "id"), asked.port),
    )


def parse_status(root: ET.Element) -> PlayerStatus | None:
    if root.tag != "status":
        return None
    return PlayerStatus(
        state=short_text(root.findtext("state")),
        service=short_text(root.findtext("service")),
        stream_url=child_text(root, "streamUrl"),
        title=short_text(root.findtext("title1")),
        subtitle=short_text(root.findtext("title2")),
        image=child_text(root, "image"),
        queue_id=child_text(root, "pid"),
        service_name=short_text(root.findtext("serviceName")),
    )


def _master(root: ET.Element) -> Endpoint | None:
    element = root.find("master")
    if element is None:
        return None
    return make_endpoint((element.text or "").strip(), attribute(element, "port") or None)
