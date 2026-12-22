# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""A simulated house of BluOS players behind httpx.MockTransport.

The fake follows what the players were seen to do: a leader lists its
followers, a follower names its master and proxies Status to it, and a play
call on a leader makes the whole group play.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs
from xml.sax.saxutils import escape, quoteattr

import httpx

from app.endpoints import Endpoint

FIXTURES = Path(__file__).parent / "fixtures"
LIBRARY_KEY = "AppleMusic:Playlist/%2FPlaylists%3Fcategory=library&service=AppleMusic"
MADE_FOR_YOU_KEY = "AppleMusic:Playlist/%2FPlaylists%3Fcategory=made-for-you&service=AppleMusic"
LIBRARY_PAGE_TWO = "AppleMusic:Playlist/%2FPlaylists%3Fservice=AppleMusic&offset=25"
FEATURED_KEY = "AppleMusic:BrowseMenu/%2FRadioBrowse%3Fservice=AppleMusic&url=radio%253Afeatured"
ALBUM_KEY = "AppleMusic:Album/%2FAlbums%3Fcategory=recently-added&service=AppleMusic"
EMPTY_BROWSE = '<browse type="items"></browse>'
# Seen live: a library read that Apple Music failed answers HTTP 500 with this document.
APPLE_MUSIC_ERROR = """<?xml version="1.0" encoding="UTF-8"?>
<error service="AppleMusic">
  <message>Apple Music API /v1/me/library/playlists: HTTP 500</message>
</error>"""
PAGE_TWO = """<browse type="playlists">
  <item playURL="/Load?service=AppleMusic&amp;name=Playlist+D&amp;id=p.DDDDDDDDDD4" text="Playlist D" type="playlist">
    <contextMenu><item actionURL="/Add?playlistid=p.DDDDDDDDDD4&amp;playnow=1&amp;service=AppleMusic&amp;shuffle=1" type="add-shuffle" text="Shuffle"/></contextMenu>
  </item>
</browse>"""


@dataclass
class FakePlayer:
    name: str
    endpoint: Endpoint
    master: Endpoint | None = None
    followers: list[Endpoint] = field(default_factory=list)
    state: str = "stop"
    service: str = ""
    service_name: str = ""
    stream_url: str = ""
    image: str = ""
    # Seen live: /Artwork answers with a 301 to the service's https image.
    artwork_redirect: str = ""
    # Seen live: /Add gives the queue a new pid, and a station /Play keeps it.
    queue_id: int = 1
    # Seen live: a station shows "connecting" for some seconds before it plays.
    # This many Status reads after a play link show "connecting".
    connecting_reads: int = 0
    pending_connecting_reads: int = 0
    down: bool = False
    # False for a player that is not signed in to Apple Music: its menus are empty.
    has_music: bool = True
    # The address that the room says it has, when that is not the real one.
    claims: str = ""
    fixed: bool = False
    plays: bool = True
    # Answers a play link with an error document.
    rejects_play: bool = False
    # AddSlave calls for this room that answer OK but change nothing.
    ignored_joins: int = 0
    # Seen live: the leader lists a new follower only some seconds after AddSlave answers.
    # This many SyncStatus reads of the leader pass before the join shows.
    join_lag_reads: int = 0
    # The same for RemoveSlave: this many of the room's own SyncStatus reads pass before it is free.
    leave_lag_reads: int = 0
    # This many SyncStatus reads of the room time out.
    failed_sync_reads: int = 0
    # A Stop that arrives while the room is still leaving its group fails.
    refuses_stop_while_leaving: bool = False
    # Paths whose call works and gets no answer. Seen live: a Stop failed, and the room was quiet.
    unanswered: set[str] = field(default_factory=set)
    # This many Stop calls get lost on the way.
    lost_stops: int = 0
    # Paths that this room answers with an HTTP error status, such as {"/Load": 503}.
    error_status: dict[str, int] = field(default_factory=dict)
    # After a play link, /Status answers with this HTTP error status.
    status_error_after_play: int = 0


@dataclass
class Call:
    endpoint: Endpoint
    path: str
    query: dict[str, list[str]]


class FakeHouse:
    def __init__(self, players: list[FakePlayer]) -> None:
        self.players = {player.endpoint: player for player in players}
        self.calls: list[Call] = []
        # Addresses that were called and are no player here.
        self.strangers: list[Endpoint] = []
        # follower -> (leader, leader reads left before the join shows)
        self.pending_joins: dict[Endpoint, tuple[Endpoint, int]] = {}
        # follower -> its own reads left before the leave shows
        self.pending_leaves: dict[Endpoint, int] = {}
        self.browse_pages = {
            LIBRARY_KEY: (FIXTURES / "browse_library.xml").read_text(),
            LIBRARY_PAGE_TWO: PAGE_TWO,
            FEATURED_KEY: (FIXTURES / "browse_stations.xml").read_text(),
            ALBUM_KEY: (FIXTURES / "browse_albums.xml").read_text(),
        }
        # Browse keys that every player answers with an HTTP error status.
        self.browse_status: dict[str, int] = {}
        # The body sent with every HTTP error status.
        self.error_body = ""

    def player(self, name: str) -> FakePlayer:
        return next(p for p in self.players.values() if p.name == name)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._handle)

    def scan(self, _timeout: float) -> list[Endpoint]:
        return sorted(ep for ep, player in self.players.items() if not player.down)

    def commands(self, *paths: str) -> list[tuple[str, str, dict[str, list[str]]]]:
        """Calls to the given paths as (room, path, query), in order."""
        return [
            (self.players[call.endpoint].name, call.path, call.query)
            for call in self.calls
            if call.path in paths
        ]

    def group(self, leader: str) -> set[str]:
        player = self.player(leader)
        return {self.players[f].name for f in player.followers}

    def join(self, leader: str, *followers: str) -> None:
        lead = self.player(leader)
        for name in followers:
            follower = self.player(name)
            follower.master = lead.endpoint
            lead.followers.append(follower.endpoint)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        endpoint = Endpoint(request.url.host, request.url.port or 80)
        player = self.players.get(endpoint)
        if player is None:
            self.strangers.append(endpoint)
        if player is None or player.down:
            raise httpx.ConnectError("no route to host", request=request)
        query = parse_qs(request.url.query.decode())
        self.calls.append(Call(endpoint, request.url.path, query))
        if request.url.path == "/SyncStatus" and player.failed_sync_reads:
            player.failed_sync_reads -= 1
            raise httpx.ReadTimeout("no answer", request=request)
        status = player.error_status.get(request.url.path)
        if request.url.path == "/Browse":
            status = status or self.browse_status.get(query["key"][0])
        if status:
            return httpx.Response(status, content=self.error_body.encode())
        if request.url.path == "/Artwork":
            return httpx.Response(301, headers={"Location": player.artwork_redirect})
        if request.url.path == "/Stop" and player.lost_stops:
            player.lost_stops -= 1
            raise httpx.ReadTimeout("no answer", request=request)
        body: str = getattr(self, "_" + request.url.path.strip("/").lower())(player, query)
        if request.url.path in player.unanswered:
            raise httpx.ReadTimeout("no answer", request=request)
        return _xml(body)

    def _syncstatus(self, player: FakePlayer, _query: dict[str, list[str]]) -> str:
        self._settle_joins(player)
        self._settle_leave(player)
        fixed = ' zoneMaster="true"' if player.fixed else ""
        inner = "".join(
            f'<slave id="{f.ip}" port="{f.port}" name={quoteattr(self._name(f))}/>'
            for f in player.followers
        )
        if player.master is not None:
            inner = f'<master port="{player.master.port}">{player.master.ip}</master>'
        return (
            f'<SyncStatus id="{player.claims or player.endpoint}" name={quoteattr(player.name)} '
            f'modelName="Model A"{fixed}>{inner}</SyncStatus>'
        )

    def _name(self, endpoint: Endpoint) -> str:
        return self.players[endpoint].name if endpoint in self.players else "Stranger"

    def _status(self, player: FakePlayer, _query: dict[str, list[str]]) -> str:
        source = self._leader_of(player)
        state = source.state
        if source.pending_connecting_reads:
            source.pending_connecting_reads -= 1
            state = "connecting"
        stream = f"<streamUrl>{source.stream_url}</streamUrl>" if source.stream_url else ""
        image = f"<image>{escape(source.image)}</image>" if source.image else ""
        name = f"<serviceName>{source.service_name}</serviceName>" if source.service_name else ""
        return (
            f"<status><pid>{source.queue_id}</pid><state>{state}</state>"
            f"<service>{source.service}</service>{name}{stream}{image}"
            "<title1>Track</title1><title2>Artist</title2></status>"
        )

    def _addslave(self, player: FakePlayer, query: dict[str, list[str]]) -> str:
        follower = self.players[Endpoint(query["slave"][0], int(query["port"][0]))]
        if follower.ignored_joins:
            follower.ignored_joins -= 1
            return "<addSlave/>"
        if follower.join_lag_reads:
            self.pending_joins[follower.endpoint] = (player.endpoint, follower.join_lag_reads)
            return "<addSlave/>"
        self._finish_join(player, follower)
        return "<addSlave/>"

    def _settle_joins(self, leader: FakePlayer) -> None:
        for follower, (master, left) in list(self.pending_joins.items()):
            assert master == leader.endpoint
            if left > 1:
                self.pending_joins[follower] = (master, left - 1)
                continue
            del self.pending_joins[follower]
            self._finish_join(leader, self.players[follower])

    def _finish_join(self, player: FakePlayer, follower: FakePlayer) -> None:
        if follower.master is not None:
            self.players[follower.master].followers.remove(follower.endpoint)
        follower.master = player.endpoint
        player.followers.append(follower.endpoint)

    def _removeslave(self, player: FakePlayer, query: dict[str, list[str]]) -> str:
        endpoint = Endpoint(query["slave"][0], int(query["port"][0]))
        if endpoint not in self.players:
            player.followers.remove(endpoint)
            return self._syncstatus(player, {})
        follower = self.players[endpoint]
        if follower.leave_lag_reads and follower.endpoint in player.followers:
            self.pending_leaves.setdefault(follower.endpoint, follower.leave_lag_reads)
            return self._syncstatus(player, {})
        self._finish_leave(player, follower)
        return self._syncstatus(player, {})

    def _settle_leave(self, follower: FakePlayer) -> None:
        left = self.pending_leaves.get(follower.endpoint)
        if left is None:
            return
        if left > 1:
            self.pending_leaves[follower.endpoint] = left - 1
            return
        del self.pending_leaves[follower.endpoint]
        assert follower.master is not None
        self._finish_leave(self.players[follower.master], follower)

    def _finish_leave(self, player: FakePlayer, follower: FakePlayer) -> None:
        player.followers.remove(follower.endpoint)
        follower.master = None

    def _stop(self, player: FakePlayer, _query: dict[str, list[str]]) -> str:
        if player.refuses_stop_while_leaving and player.endpoint in self.pending_leaves:
            return "<error>Busy</error>"
        source = self._leader_of(player)
        source.state, source.stream_url = "stop", ""
        return "<state>stop</state>"

    def _play_playlist(self, player: FakePlayer, _query: dict[str, list[str]]) -> str:
        return self._start(player, stream_url="", is_new_queue=True)

    def _add(self, player: FakePlayer, query: dict[str, list[str]]) -> str:
        # Playlist /Add was seen to allocate a new pid. An album link replaces the
        # queue only when Play now sent clear=1. Without it, the album is inserted.
        clears = (query.get("clear") or ["0"])[0] == "1"
        new_queue = clears or "albumid" not in query
        return self._start(player, stream_url="", is_new_queue=new_queue)

    def _play(self, player: FakePlayer, query: dict[str, list[str]]) -> str:
        return self._start(player, stream_url=query["url"][0], is_new_queue=False)

    _load = _play_playlist

    def _start(self, player: FakePlayer, stream_url: str, is_new_queue: bool) -> str:
        if player.rejects_play:
            return "<error>Unable to play</error>"
        if player.status_error_after_play:
            player.error_status["/Status"] = player.status_error_after_play
        if player.plays:
            player.state, player.service, player.stream_url = "play", "AppleMusic", stream_url
            if is_new_queue:
                player.queue_id += 1
            player.pending_connecting_reads = player.connecting_reads
        return "<state>play</state>"

    def _repeat(self, _player: FakePlayer, query: dict[str, list[str]]) -> str:
        return f'<playlist repeat="{query["state"][0]}"/>'

    def _shuffle(self, _player: FakePlayer, query: dict[str, list[str]]) -> str:
        return f'<playlist shuffle="{query["state"][0]}"/>'

    def _browse(self, player: FakePlayer, query: dict[str, list[str]]) -> str:
        if not player.has_music:
            return EMPTY_BROWSE
        return self.browse_pages.get(query["key"][0], EMPTY_BROWSE)

    def _leader_of(self, player: FakePlayer) -> FakePlayer:
        return self.players.get(player.master, player) if player.master is not None else player


def _xml(body: str) -> httpx.Response:
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/xml"})


def standard_house() -> FakeHouse:
    """Six rooms on four chassis. Zone One and Zone Three share one chassis."""
    return FakeHouse(
        [
            FakePlayer("Zone One", Endpoint("192.168.1.10", 11000)),
            FakePlayer("Zone Three", Endpoint("192.168.1.10", 11010)),
            FakePlayer("Zone Two", Endpoint("192.168.1.11", 11000)),
            FakePlayer("Zone Four", Endpoint("192.168.1.12", 11000)),
            FakePlayer("Zone Five", Endpoint("192.168.1.12", 11010)),
            FakePlayer("Zone Six", Endpoint("192.168.1.13", 11000)),
        ]
    )


CONFIG = """
groups:
  house:
    leaders: [Zone One, Zone Two]
    rooms: [Zone One, Zone Three, Zone Two, Zone Four]

scenes:
  k7m2q9xw:
    name: Playlist A
    group: house
    source: { kind: playlist, id: p.AAAAAAAAAA1 }
  h4v8yg2a:
    name: Playlist D
    group: house
    source: { kind: playlist, id: p.DDDDDDDDDD4 }
    shuffle: false
    repeat: off
  s7a2m3n4:
    name: Station One
    group: house
    source: { kind: station, id: ra.1000000001 }
  g5h6j7k8:
    name: Gone
    group: house
    source: { kind: playlist, id: p.ZZZZZZZZZZ9 }
  a3b4c5d6:
    name: Album One
    group: house
    source: { kind: album, id: l.0000001 }

actions:
  s2t3p4q5: { name: Stop all, do: stop-all }
  b2r3k4v5: { name: Break all, do: break-all }
  a2d3z4f5: { name: Add Zone Five, do: add-rooms, group: house, rooms: [Zone Five] }
  r2m3v4z5: { name: Remove Zone Five, do: remove-rooms, group: house, rooms: [Zone Five] }
"""

# The same scenes in a group of one room, without actions on other rooms.
ONE_ROOM = CONFIG.replace("    leaders: [Zone One, Zone Two]\n", "").replace(
    "rooms: [Zone One, Zone Three, Zone Two, Zone Four]", "rooms: [Zone One]"
)

SCENE_A = "k7m2q9xw"
SCENE_D = "h4v8yg2a"
SCENE_STATION = "s7a2m3n4"
SCENE_GONE = "g5h6j7k8"
SCENE_ALBUM = "a3b4c5d6"
STOP_ALL = "s2t3p4q5"
BREAK_ALL = "b2r3k4v5"
ADD_FIVE = "a2d3z4f5"
REMOVE_FIVE = "r2m3v4z5"
