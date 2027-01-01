# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import asyncio
import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable

import pytest

from app.apple_music import catalog as catalog_module
from app.apple_music.catalog import (
    SECTIONS,
    Source,
    is_browse_key,
    player_path,
    source_from_item,
    sources_from_page,
)
from app.bluos.xml import MAX_TEXT_LENGTH
from app.config.models import SourceRef
from app.endpoints import Endpoint
from app.play.engine import Engine
from app.play.errors import RunFailure
from app.settings import Settings
from tests.conftest import EngineFactory
from tests.fakes import (
    ALBUM_KEY,
    APPLE_MUSIC_ERROR,
    EMPTY_BROWSE,
    FEATURED_KEY,
    FIXTURES,
    LIBRARY_KEY,
    SCENE_GONE,
    FakeHouse,
)

LIBRARY = SECTIONS[0]
FEATURED = SECTIONS[2]


def page(name: str) -> ET.Element:
    return ET.fromstring((FIXTURES / name).read_text())


def test_playlists_copy_play_and_shuffle_links() -> None:
    sources = sources_from_page(page("browse_library.xml"), LIBRARY)
    assert [s.id for s in sources] == ["p.AAAAAAAAAA1", "p.BBBBBBBBBB2"]
    first = sources[0]
    assert first.name == "Playlist A"
    assert first.play_path == "/Load?service=AppleMusic&name=Playlist+A&id=p.AAAAAAAAAA1"
    assert (
        first.shuffle_path == "/Add?playlistid=p.AAAAAAAAAA1&playnow=1&service=AppleMusic&shuffle=1"
    )


def test_links_to_other_hosts_are_dropped() -> None:
    sources = sources_from_page(page("browse_library.xml"), LIBRARY)
    assert sources[1].shuffle_path == ""
    assert "Elsewhere" not in [s.name for s in sources]


def test_a_long_name_in_a_menu_is_cut() -> None:
    long = "x" * 5000
    row = ET.fromstring(f'<item playURL="/Load?id=p.CCCCCCCCCC3" text="{long}" text2="{long}"/>')
    source = source_from_item(row, LIBRARY)
    assert source is not None
    assert {len(source.name), len(source.subtitle)} == {MAX_TEXT_LENGTH}


def test_a_playlist_with_no_name_is_left_out() -> None:
    # Seen live: some library rows have a play link and no text, and are not in Music.
    menu = ET.fromstring(
        "<browse>"
        '<item playURL="/Load?id=p.CCCCCCCCCC3" text="Playlist C"/>'
        '<item playURL="/Load?id=p.DDDDDDDDDD4"/>'
        "</browse>"
    )
    sources = sources_from_page(menu, LIBRARY)
    assert [(s.id, s.name) for s in sources] == [("p.CCCCCCCCCC3", "Playlist C")]


def test_an_album_uses_the_play_now_link_that_replaces_the_queue() -> None:
    section = next(item for item in SECTIONS if item.key == ALBUM_KEY)
    sources = sources_from_page(page("browse_albums.xml"), section)
    assert [source.id for source in sources] == ["l.0000001", "l.0000002"]
    first = sources[0]
    assert first.kind == "album"
    assert first.name == "Album One"
    assert first.play_path == (
        "/Add?albumid=l.0000001&clear=1&playnow=1&service=AppleMusic&shuffle=0&where=next"
    )
    assert first.shuffle_path == ""


def test_station_ids_drop_the_service_prefix() -> None:
    sources = sources_from_page(page("browse_stations.xml"), FEATURED)
    assert [(s.id, s.name) for s in sources] == [
        ("ra.1000000001", "Station One"),
        ("ra.a-2000000002", "Station Two"),
    ]
    assert sources[0].play_path.startswith("/Play?url=AppleMusic%3Alive%3Ara.1000000001")


READERS = [Endpoint("192.168.1.10"), Endpoint("192.168.1.11")]


def test_player_path_only_accepts_play_paths() -> None:
    assert player_path("/Play?url=x") == "/Play?url=x"
    for bad in ("/SetPreset?x=1", "//203.0.113.9/Play", "http://203.0.113.9/Play", "Play", ""):
        assert player_path(bad) == ""


def row(attributes: str, inner: str = "", section: int = 0) -> Source | None:
    text = f'<item text="A" {attributes}>{inner}</item>'
    return source_from_item(ET.fromstring(text), SECTIONS[section])


def test_a_row_shows_only_https_artwork() -> None:
    for link, shown in (
        (" https://example.com/a.jpg ", "https://example.com/a.jpg"),
        ("http://example.com/a.jpg", ""),
        ("/Artwork?x=1", ""),
        ("javascript:alert(1)", ""),
    ):
        source = row(f'playURL="/Load?id=p.A" image="{link}"')
        assert source is not None and source.image == shown


def test_a_row_without_an_id_is_left_out() -> None:
    assert row('playURL="/Load?service=AppleMusic"') is None


def test_an_album_row_without_a_play_now_entry_uses_its_own_link() -> None:
    own = 'playURL="/Add?albumid=l.1&amp;playnow=1"'
    shuffle = '<contextMenu><item type="add-shuffle" actionURL="/Add?albumid=l.1"/></contextMenu>'
    for inner in ("", shuffle):
        source = row(own, inner, section=-1)
        assert source is not None and source.play_path == "/Add?albumid=l.1&playnow=1"


def test_browse_keys() -> None:
    assert is_browse_key(LIBRARY_KEY)
    for bad in ("", "/Browse", "http://203.0.113.9/", "a b", "k" * 2001):
        assert not is_browse_key(bad)


def refs(*ids: str) -> list[SourceRef]:
    kinds = {"p": "playlist", "l": "album", "r": "station"}
    return [SourceRef.model_validate({"kind": kinds[item[0]], "id": item}) for item in ids]


async def test_refresh_follows_the_next_page(engine: Engine) -> None:
    snapshot = await engine.catalog.refresh(READERS)
    ids = [s.id for s in snapshot.sources]
    assert ids[:3] == ["p.AAAAAAAAAA1", "p.BBBBBBBBBB2", "p.DDDDDDDDDD4"]
    assert "ra.1000000001" in ids
    assert (snapshot.failed_sections, snapshot.cut_sections) == ([], [])


async def test_an_album_that_left_the_list_still_has_a_link(
    engine: Engine, house: FakeHouse, settings: Settings, make_engine: EngineFactory
) -> None:
    [album] = refs("l.0000001")
    snapshot = await engine.catalog.refresh(READERS)
    assert snapshot.find(album) is not None
    saved = settings.state_path.read_text(encoding="utf-8")
    assert "{albumid}" in saved
    assert "l.0000001" not in saved
    house.browse_pages[ALBUM_KEY] = (
        "<browse>"
        '<item playURL="/Add?playnow=1&amp;service=AppleMusic&amp;albumid=l.0000002" '
        'text="Album Two" type="album">'
        '<contextMenu><item type="add-now" text="Play now" '
        'actionURL="/Add?albumid=l.0000002&amp;clear=1&amp;playnow=1&amp;service=AppleMusic'
        '&amp;shuffle=0&amp;where=next"/></contextMenu></item>'
        "</browse>"
    )
    refreshed = await engine.catalog.refresh(READERS, force=True)
    assert refreshed.find(album) is None
    shaped = refreshed.shaped(album)
    assert shaped is not None
    assert shaped.play_path == (
        "/Add?albumid=l.0000001&clear=1&playnow=1&service=AppleMusic&shuffle=0&where=next"
    )
    restarted = make_engine(house)
    again = restarted.catalog.snapshot.shaped(album)
    assert again is not None and again.play_path == shaped.play_path


async def test_an_empty_album_list_keeps_the_form_of_a_link(
    engine: Engine, house: FakeHouse
) -> None:
    [album] = refs("l.0000001")
    await engine.catalog.refresh(READERS)
    house.browse_pages[ALBUM_KEY] = EMPTY_BROWSE
    snapshot = await engine.catalog.refresh(READERS, force=True)
    assert snapshot.failed_sections == []
    assert snapshot.find(album) is None
    assert snapshot.shaped(album) is not None


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ("", "500"),
        (APPLE_MUSIC_ERROR, "500 Apple Music API /v1/me/library/playlists: HTTP 500"),
    ],
)
async def test_a_section_error_logs_the_player_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture, body: str, detail: str
) -> None:
    house.browse_status[LIBRARY_KEY] = 500
    house.error_body = body
    with caplog.at_level(logging.WARNING, logger="app.apple_music.catalog"):
        snapshot = await engine.catalog.refresh(READERS[:1])
    assert snapshot.failed_sections == ["library"]
    logged = [vars(r) for r in caplog.records if r.getMessage() == "catalog_section_failed"]
    assert [(r["target"], r["outcome"], r["detail"]) for r in logged] == [
        ("library", "http_status", detail)
    ]


async def test_failed_section_keeps_the_last_read(engine: Engine, house: FakeHouse) -> None:
    [playlist, album] = refs("p.AAAAAAAAAA1", "l.0000001")
    await engine.catalog.refresh(READERS[:1])
    house.player("Zone One").down = True
    snapshot = await engine.catalog.refresh(READERS[:1], force=True)
    assert len(snapshot.failed_sections) == len(SECTIONS)
    assert snapshot.find(playlist) is not None
    assert snapshot.shaped(album) is not None


# When the menus are read, and how often.


def browsed(house: FakeHouse) -> int:
    count = len(house.commands("/Browse"))
    house.calls.clear()
    return count


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Move the catalog's clock forward by some seconds."""
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def forward(seconds: float) -> None:
        now[0] += seconds

    return forward


WHOLE_READ = len(SECTIONS) + 1  # The library has two pages.


async def test_the_list_is_kept_until_it_is_old(
    engine: Engine, house: FakeHouse, clock: Callable[[float], None]
) -> None:
    house.calls.clear()
    await engine.catalog.refresh(READERS)
    assert browsed(house) == WHOLE_READ
    clock(599)
    await engine.catalog.refresh(READERS)
    assert browsed(house) == 0
    clock(2)
    await engine.catalog.refresh(READERS)
    assert browsed(house) == WHOLE_READ
    await engine.catalog.refresh(READERS, force=True)
    assert browsed(house) == 0  # Read at this very moment.
    clock(1)
    await engine.catalog.refresh(READERS, force=True)
    assert browsed(house) == WHOLE_READ


async def test_one_failing_section_does_not_reread_the_others(
    engine: Engine, house: FakeHouse, clock: Callable[[float], None]
) -> None:
    house.browse_status[FEATURED_KEY] = 500
    house.calls.clear()
    await engine.catalog.refresh(READERS)
    # The second player is asked for the one section that the first could not read.
    assert browsed(house) == WHOLE_READ + 1
    clock(59)
    await engine.catalog.refresh(READERS)
    assert browsed(house) == 0
    clock(2)
    await engine.catalog.refresh(READERS)
    assert browsed(house) == 2


async def test_a_player_that_is_down_hands_over_to_the_next(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone One").down = True
    house.calls.clear()
    snapshot = await engine.catalog.refresh(READERS)
    assert snapshot.failed_sections == [] and snapshot.sources
    assert {name for name, _, _ in house.commands("/Browse")} == {"Zone Two"}


async def test_a_source_that_is_not_listed_is_looked_for_again(
    engine: Engine, house: FakeHouse, clock: Callable[[float], None]
) -> None:
    """A read that came back short must not make a tap fail for ten minutes."""
    [playlist] = refs("p.AAAAAAAAAA1")
    page = house.browse_pages.pop(LIBRARY_KEY)
    await engine.catalog.refresh(READERS)
    house.browse_pages[LIBRARY_KEY] = page
    clock(31)
    house.calls.clear()
    found = await engine.catalog.search(READERS, playlist)
    assert found is not None and found.name == "Playlist A"
    # Only the playlist menus are read, and a listed source needs no read at all.
    assert {q["key"][0].split("/")[0] for _, _, q in house.commands("/Browse")} == {
        "AppleMusic:Playlist"
    }
    house.calls.clear()
    clock(100_000)
    assert await engine.catalog.search(READERS, playlist) is found
    assert browsed(house) == 0


async def test_taps_for_a_missing_source_do_not_read_every_time(
    engine: Engine, house: FakeHouse, clock: Callable[[float], None]
) -> None:
    [missing] = refs("p.ZZZZZZZZZZ9")
    assert await engine.catalog.search(READERS, missing) is None
    assert engine.catalog.snapshot.is_whole("playlist")
    assert not engine.catalog.snapshot.is_whole("station")
    house.calls.clear()
    clock(29)
    assert await engine.catalog.search(READERS, missing) is None
    assert browsed(house) == 0


async def test_a_search_asks_other_players_for_what_one_could_not_read(
    engine: Engine, house: FakeHouse
) -> None:
    [playlist] = refs("p.AAAAAAAAAA1")
    house.player("Zone One").error_status["/Browse"] = 500
    found = await engine.catalog.search(READERS, playlist)
    assert found is not None
    assert engine.catalog.snapshot.is_whole("playlist")


async def test_a_long_section_is_kept_and_reported(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    pages = catalog_module.PAGE_LIMIT + 5
    for number in range(pages):
        key = LIBRARY_KEY if number == 0 else f"AppleMusic:page-{number}"
        house.browse_pages[key] = (
            f'<browse nextKey="AppleMusic:page-{number + 1}">'
            f'<item playURL="/Load?service=AppleMusic&amp;id=p.PAGE{number:07}" text="P {number}"/>'
            "</browse>"
        )
    snapshot = await engine.catalog.refresh(READERS)
    assert len([s for s in snapshot.sources if s.id.startswith("p.PAGE")]) == 40
    assert (snapshot.failed_sections, snapshot.cut_sections) == ([], ["library"])
    assert not snapshot.is_whole("playlist") and snapshot.is_cut("playlist")
    assert "catalog_section_cut" in caplog.messages


async def test_all_players_together_have_one_time_limit(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Endpoint] = []

    async def silent(reader: Endpoint, _key: str) -> ET.Element:
        asked.append(reader)
        await asyncio.sleep(5)
        raise AssertionError("the limit comes first")

    monkeypatch.setattr(catalog_module, "_REFRESH_SECONDS", 0.05)
    monkeypatch.setattr(engine.catalog._client, "browse", silent)
    snapshot = await asyncio.wait_for(engine.catalog.refresh(READERS), 2)
    assert len(snapshot.failed_sections) == len(SECTIONS)
    assert set(asked) == {READERS[0]}


async def test_a_tap_without_a_readable_library_says_so(engine: Engine, house: FakeHouse) -> None:
    house.browse_status[LIBRARY_KEY] = 500
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_GONE)
    assert (caught.value.status, caught.value.message) == (
        502,
        "Valence could not read Apple Music from the players.",
    )
    # The leader was asked too, and the tap still failed before it changed the group.
    assert house.commands("/AddSlave") == []


@pytest.mark.parametrize("answer", ["an error", "an empty menu"])
async def test_a_player_without_apple_music_does_not_speak_for_the_others(
    engine: Engine, house: FakeHouse, answer: str
) -> None:
    """Each player signs in on its own, and the first one may not be."""
    if answer == "an error":
        house.player("Zone One").error_status["/Browse"] = 500
    else:
        house.player("Zone One").has_music = False
    snapshot = await engine.catalog.refresh(READERS)
    assert snapshot.failed_sections == []
    assert {source.kind for source in snapshot.sources} == {"playlist", "album", "station"}
    [playlist] = refs("p.AAAAAAAAAA1")
    assert await engine.catalog.search(READERS, playlist, is_new_read=True) is not None


async def test_a_library_that_is_empty_everywhere_is_empty(
    engine: Engine, house: FakeHouse
) -> None:
    house.browse_pages.clear()
    snapshot = await engine.catalog.refresh(READERS)
    assert snapshot.sources == [] and snapshot.failed_sections == []
    assert snapshot.is_whole("playlist")


async def test_waiting_for_another_read_counts_as_reading(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog_module, "_REFRESH_SECONDS", 0.05)
    await engine.catalog._lock.acquire()
    try:
        snapshot = await asyncio.wait_for(engine.catalog.refresh(READERS), 2)
        assert snapshot.sources == []
    finally:
        engine.catalog._lock.release()
    assert not engine.catalog._lock.locked()
