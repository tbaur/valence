# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Read Apple Music playlists, albums, and stations from a player's Browse menus.

Play links are copied from the menus. Valence does not invent a URL format, so a
change in how BluOS writes them is picked up on the next read. The exception is an
album that has left Recently Added, see ``album_link``.
"""

from __future__ import annotations

import asyncio
import logging
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from typing import Literal
from urllib.parse import parse_qs, urlparse

from app.apple_music.album_link import fill, template_from
from app.bluos.client import BluOSClient, PlayerError, is_https_link, is_play_path
from app.bluos.xml import short_text
from app.config.models import SourceRef
from app.endpoints import Endpoint
from app.state import StateStore

logger = logging.getLogger(__name__)

SourceKind = Literal["playlist", "station", "album"]
PAGE_LIMIT = 40
# For all players together. The web UI waits 30 seconds, so it gets an answer in time.
_REFRESH_SECONDS = 20.0
# A section that failed is not asked again for this long, so a page does not wait each time.
_FAILED_RETRY_SECONDS = 60.0
# A tap for a source that is not listed reads the list again, but not more often than this.
_MISSING_RETRY_SECONDS = 30.0
_SHUFFLE_ACTION = "add-shuffle"
_MAX_KEY_LENGTH = 2000


@dataclass(frozen=True)
class Section:
    kind: SourceKind
    category: str
    key: str


# browseKey values from the player's Apple Music menu. The inner path is already encoded.
SECTIONS = (
    Section(
        "playlist",
        "library",
        "AppleMusic:Playlist/%2FPlaylists%3Fcategory=library&service=AppleMusic",
    ),
    Section(
        "playlist",
        "made-for-you",
        "AppleMusic:Playlist/%2FPlaylists%3Fcategory=made-for-you&service=AppleMusic",
    ),
    Section(
        "station",
        "featured",
        "AppleMusic:BrowseMenu/%2FRadioBrowse%3Fservice=AppleMusic&url=radio%253Afeatured",
    ),
    Section(
        "station",
        "recent",
        "AppleMusic:BrowseMenu/%2FRadioBrowse%3Fservice=AppleMusic&url=radio%253Arecent",
    ),
    Section(
        "station",
        "recommended",
        "AppleMusic:BrowseMenu/%2FRadioBrowse%3Fservice=AppleMusic&url=radio%253Arecommended",
    ),
    Section(
        "album",
        "recently-added",
        "AppleMusic:Album/%2FAlbums%3Fcategory=recently-added&service=AppleMusic",
    ),
)


@dataclass(frozen=True)
class Source:
    kind: SourceKind
    id: str
    name: str
    subtitle: str
    category: str
    play_path: str
    shuffle_path: str = ""
    image: str = ""

    def matches(self, ref: SourceRef) -> bool:
        return self.kind == ref.kind and self.id == ref.id


@dataclass(frozen=True)
class SectionRows:
    """What the last read of one section found."""

    sources: tuple[Source, ...] = ()
    # When the section was last asked for, on the monotonic clock. None before the first time.
    tried_at: float | None = None
    # The last read failed, so ``sources`` are from the read before it.
    failed: bool = False
    # The section has more pages than Valence reads.
    cut: bool = False

    @property
    def is_whole(self) -> bool:
        return self.tried_at is not None and not self.failed and not self.cut


@dataclass(frozen=True)
class Snapshot:
    sections: dict[str, SectionRows] = field(default_factory=dict)
    # What a link that plays an album looks like, once one was listed.
    album_template: str | None = None

    @property
    def sources(self) -> list[Source]:
        """Every source once, in section order."""
        found: dict[tuple[str, str], Source] = {}
        for section in SECTIONS:
            for source in self._rows(section).sources:
                found.setdefault((source.kind, source.id), source)
        return list(found.values())

    @property
    def failed_sections(self) -> list[str]:
        return [section.category for section in SECTIONS if self._rows(section).failed]

    @property
    def cut_sections(self) -> list[str]:
        return [section.category for section in SECTIONS if self._rows(section).cut]

    def is_whole(self, kind: SourceKind) -> bool:
        """True when every section of this kind was read to its end, so a source that is
        not listed is not there."""
        return all(self._rows(section).is_whole for section in SECTIONS if section.kind == kind)

    def is_stale(self, ref: SourceRef) -> bool:
        """True when every list that has this source failed in the last read."""
        lists = [
            rows
            for rows in map(self._rows, SECTIONS)
            if any(source.matches(ref) for source in rows.sources)
        ]
        return bool(lists) and all(rows.failed for rows in lists)

    def is_cut(self, kind: SourceKind) -> bool:
        return any(self._rows(section).cut for section in SECTIONS if section.kind == kind)

    def find(self, ref: SourceRef) -> Source | None:
        """A row from the last read. An album that has left Recently Added is not here."""
        return next((source for source in self.sources if source.matches(ref)), None)

    def shaped(self, ref: SourceRef) -> Source | None:
        """An album that is not listed, from the remembered form of an album link."""
        if ref.kind != "album" or self.album_template is None:
            return None
        link = fill(self.album_template, ref.id)
        return None if link is None else Source("album", ref.id, "", "", "", link)

    def resolve(self, ref: SourceRef) -> Source | None:
        """The listed row, or an album that is not listed any more."""
        return self.find(ref) or self.shaped(ref)

    def _rows(self, section: Section) -> SectionRows:
        return self.sections.get(section.category, SectionRows())


class Catalog:
    """A cached copy of the Apple Music menus, read through one player at a time."""

    def __init__(self, client: BluOSClient, ttl_seconds: float, store: StateStore) -> None:
        self._client = client
        self._ttl = ttl_seconds
        self._store = store
        self._snapshot = Snapshot(album_template=store.album_template)
        self._lock = asyncio.Lock()

    @property
    def snapshot(self) -> Snapshot:
        return self._snapshot

    async def refresh(self, readers: list[Endpoint], *, force: bool = False) -> Snapshot:
        """Read the sections whose rows are old. With ``force``, read every section."""
        now = time.monotonic()
        return await self._read(
            readers,
            SECTIONS,
            read_after=now if force else now - self._ttl,
            failed_after=now if force else now - _FAILED_RETRY_SECONDS,
        )

    async def search(
        self, readers: list[Endpoint], ref: SourceRef, *, is_new_read: bool = False
    ) -> Source | None:
        """The source to play, or None when no whole list was read that could show it.

        A cached source counts at any age. Its play link does not change, and the
        background read keeps the list current. When it is not there, the menus of its
        kind are read again, through each player in turn until the list is whole.
        ``is_new_read`` reads them in any case. Look at ``snapshot.is_whole`` after a None.
        """
        if not is_new_read and (found := self._snapshot.resolve(ref)) is not None:
            return found
        now = time.monotonic()
        snapshot = await self._read(
            readers,
            tuple(section for section in SECTIONS if section.kind == ref.kind),
            read_after=now if is_new_read else now - _MISSING_RETRY_SECONDS,
            failed_after=now,
        )
        return snapshot.resolve(ref)

    async def _read(
        self,
        readers: list[Endpoint],
        sections: tuple[Section, ...],
        *,
        read_after: float,
        failed_after: float,
    ) -> Snapshot:
        """Read each section that was last read before ``read_after``, or that failed before
        ``failed_after``. A caller that waited for another read uses what that one found.

        Each player signs in to Apple Music on its own. So the next player is asked for what
        one could not read, and also when one lists nothing at all.
        """
        deadline = asyncio.get_running_loop().time() + _REFRESH_SECONDS
        try:
            async with asyncio.timeout_at(deadline):
                await self._lock.acquire()
        except TimeoutError:
            return self._snapshot
        try:
            due = [
                section
                for section in sections
                if _is_due(self._snapshot.sections.get(section.category), read_after, failed_after)
            ]
            nothing_listed: dict[Section, SectionRows] = {}
            for reader in readers:
                if not due or asyncio.get_running_loop().time() >= deadline:
                    break
                pages = await asyncio.gather(
                    *(self._read_section(reader, section, deadline) for section in due)
                )
                read = {s: page for s, page in zip(due, pages, strict=True) if page is not None}
                if read and not any(page.sources for page in read.values()):
                    nothing_listed.update(read)
                    continue
                self._keep(dict(zip(due, pages, strict=True)))
                due = [section for section in due if section not in read]
            self._keep({s: nothing_listed.get(s) for s in due if s in nothing_listed})
            return self._snapshot
        finally:
            self._lock.release()

    def _keep(self, pages: dict[Section, SectionRows | None]) -> None:
        """Take in what was read. A section that failed keeps what the last read found."""
        sections = dict(self._snapshot.sections)
        template = self._snapshot.album_template
        for section, rows in pages.items():
            if rows is None:
                old = sections.get(section.category, SectionRows())
                rows = replace(old, tried_at=time.monotonic(), failed=True)
            elif section.kind == "album":
                # An empty list keeps the form that is known. A row replaces it.
                templates = (template_from(album.play_path, album.id) for album in rows.sources)
                template = next(filter(None, templates), template)
            sections[section.category] = rows
        if template is not None and template != self._snapshot.album_template:
            self._store.save_album_template(template)
        self._snapshot = Snapshot(sections, template)

    async def _read_section(
        self, reader: Endpoint, section: Section, deadline: float
    ) -> SectionRows | None:
        """The rows on every page, or None when a page could not be read in time."""
        found: list[Source] = []
        key, visited = section.key, set[str]()
        try:
            async with asyncio.timeout_at(deadline):
                while is_browse_key(key) and key not in visited and len(visited) < PAGE_LIMIT:
                    visited.add(key)
                    page = await self._client.browse(reader, key)
                    found.extend(sources_from_page(page, section))
                    key = (page.attrib.get("nextKey") or "").strip()
        except PlayerError as exc:
            _log_failed_section(section, exc.kind, exc.detail)
            return None
        except TimeoutError:
            _log_failed_section(section, "timeout", f"after {len(visited)} pages")
            return None
        is_cut = is_browse_key(key) and key not in visited
        if is_cut:
            logger.warning("catalog_section_cut", extra={"target": section.category})
        return SectionRows(tuple(found), time.monotonic(), cut=is_cut)


def _is_due(rows: SectionRows | None, read_after: float, failed_after: float) -> bool:
    if rows is None or rows.tried_at is None:
        return True
    return rows.tried_at < (failed_after if rows.failed else read_after)


def _log_failed_section(section: Section, outcome: str, detail: str) -> None:
    logger.warning(
        "catalog_section_failed",
        extra={"target": section.category, "outcome": outcome, "detail": detail},
    )


def sources_from_page(page: ET.Element, section: Section) -> list[Source]:
    found = []
    for item in page.iter("item"):
        source = source_from_item(item, section)
        if source is not None:
            found.append(source)
    return found


def source_from_item(item: ET.Element, section: Section) -> Source | None:
    """One row with a play link and a name. Menu actions nested inside a row are not rows.

    A library row can come back with a play link and no name. It is not in Music,
    so it is left out.
    """
    play_path = player_path(item.attrib.get("playURL", ""))
    name = short_text(item.get("text"))
    if not play_path or not name:
        return None
    # An album scene replaces the queue. The row link does not. Play now does.
    if section.kind == "album":
        play_path = _album_play_path(item, play_path)
    source_id = _source_id(play_path, section.kind)
    if not source_id:
        return None
    image = item.attrib.get("image", "").strip()
    return Source(
        kind=section.kind,
        id=source_id,
        name=name,
        subtitle=short_text(item.get("text2")),
        category=section.category,
        play_path=play_path,
        # Album shuffle is a call after Play now. The shuffle item does not clear the queue.
        shuffle_path="" if section.kind == "album" else _shuffle_path(item),
        image=image if is_https_link(image) else "",
    )


def player_path(value: str) -> str:
    """A relative play path, or "" for anything else, including a link to another host."""
    text = value.strip()
    return text if is_play_path(text.partition("?")[0]) else ""


def is_browse_key(key: str) -> bool:
    if not key or len(key) > _MAX_KEY_LENGTH or key.startswith("/"):
        return False
    return "://" not in key and not any(character.isspace() for character in key)


_PLAY_NOW = "add-now"


def _album_play_path(item: ET.Element, row_play: str) -> str:
    """The Play now link when it replaces the queue, otherwise the row link."""
    menu = item.find("contextMenu")
    if menu is None:
        return row_play
    for action in menu.findall("item"):
        if action.attrib.get("type") != _PLAY_NOW:
            continue
        path = player_path(action.attrib.get("actionURL", ""))
        if path.partition("?")[0] == "/Add" and _query_value(path, "clear") == "1":
            return path
    return row_play


def _query_value(path: str, name: str) -> str:
    query = parse_qs(urlparse(path).query)
    return _first(query, name)


def _shuffle_path(item: ET.Element) -> str:
    menu = item.find("contextMenu")
    if menu is None:
        return ""
    for action in menu.iter("item"):
        if action.attrib.get("type") == _SHUFFLE_ACTION:
            return player_path(action.attrib.get("actionURL", ""))
    return ""


def _source_id(play_path: str, kind: SourceKind) -> str:
    query = parse_qs(urlparse(play_path).query)
    if kind == "playlist":
        return _first(query, "id") or _first(query, "playlistid")
    if kind == "album":
        return _first(query, "albumid")
    # Stations play as AppleMusic:live:<id> or AppleMusic:radio:<id>.
    return _first(query, "url").rpartition(":")[2]


def _first(query: dict[str, list[str]], name: str) -> str:
    values = query.get(name) or [""]
    return values[0].strip()
