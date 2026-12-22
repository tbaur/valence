# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import logging

import pytest

from app.config.models import SourceRef
from app.endpoints import Endpoint
from app.play.actions import run_action
from app.play.checks import check_scene, group_report, scene_health
from app.play.engine import Engine
from app.play.errors import RunFailure
from tests.conftest import EngineFactory
from tests.fakes import (
    ADD_FIVE,
    BREAK_ALL,
    CONFIG,
    EMPTY_BROWSE,
    LIBRARY_KEY,
    MADE_FOR_YOU_KEY,
    ONE_ROOM,
    REMOVE_FIVE,
    SCENE_A,
    SCENE_ALBUM,
    SCENE_D,
    SCENE_GONE,
    SCENE_STATION,
    STOP_ALL,
    FakeHouse,
)


async def test_a_browse_error_is_not_reported_as_a_missing_source(
    engine: Engine, house: FakeHouse
) -> None:
    house.browse_status[LIBRARY_KEY] = 500
    result = await check_scene(engine, SCENE_GONE)
    assert result["problems"] == ["Apple Music could not be read, so the source was not checked."]


async def test_add_room_joins_the_music_that_is_playing(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    run = await run_action(engine, ADD_FIVE)
    assert run.ok and run.message == "Added Zone Five to Zone One"
    assert "Zone Five" in house.group("Zone One")
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_extra_room_stays_across_a_playlist_change(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.calls.clear()
    run = await engine.play_scene(SCENE_D)
    assert "Group already right under Zone One" in run.steps
    assert "Zone Five" in house.group("Zone One")


async def test_adding_a_playing_room_does_not_pull_an_idle_group(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone Five").state = "play"
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Zone Five will join on the next scene"
    assert house.commands("/AddSlave") == []
    assert house.player("Zone Five").followers == []


async def test_removing_a_leading_extra_stops_it_and_frees_the_others(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone Five", "Zone Two", "Zone Three", "Zone Four")
    house.player("Zone Five").state = "play"
    engine.store.add_extra_rooms("house", ["Zone Five"])
    run = await run_action(engine, REMOVE_FIVE)
    assert run.ok
    assert house.player("Zone Five").followers == []
    assert house.player("Zone Five").state == "stop"
    assert engine.store.extra_rooms("house") == []


async def test_add_room_when_nothing_plays_waits_for_the_next_scene(
    engine: Engine, house: FakeHouse
) -> None:
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Zone Five will join on the next scene"
    assert house.commands("/AddSlave") == []
    await engine.play_scene(SCENE_A)
    assert "Zone Five" in house.group("Zone One")


async def test_remove_room_ungroups_and_stops_it(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    run = await run_action(engine, REMOVE_FIVE)
    assert run.ok
    assert "Zone Five" not in house.group("Zone One")
    assert engine.store.extra_rooms("house") == []
    assert ("Zone Five", "/Stop", {}) in house.commands("/Stop")


async def test_remove_room_waits_to_stop_until_the_room_has_left(
    engine: Engine, house: FakeHouse
) -> None:
    # Seen live: a Stop sent while the room still followed stopped the whole group.
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone Five").leave_lag_reads = 3
    run = await run_action(engine, REMOVE_FIVE)
    assert house.player("Zone One").state == "play"
    assert ("Zone Five", "/Stop", {}) in house.commands("/Stop")
    assert any(step.startswith("Zone Five left the group after") for step in run.steps)


async def test_a_room_that_does_not_answer_stays_added(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone Five").down = True
    with pytest.raises(RunFailure, match="Zone Five did not answer") as caught:
        await run_action(engine, REMOVE_FIVE)
    assert caught.value.status == 503
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_a_room_that_does_not_leave_is_not_stopped(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone Five").leave_lag_reads = 1000
    with pytest.raises(RunFailure, match="Zone Five did not leave the group"):
        await run_action(engine, REMOVE_FIVE)
    assert house.player("Zone One").state == "play"
    assert house.commands("/Stop") == []
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_a_room_in_a_fixed_group_is_not_added(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    house.player("Zone Five").fixed = True
    with pytest.raises(RunFailure) as failure:
        await run_action(engine, ADD_FIVE)
    assert failure.value.status == 409
    assert engine.store.extra_rooms("house") == []


async def test_add_room_joins_the_leader_that_is_playing(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone One").down = True
    await engine.play_scene(SCENE_A)
    house.player("Zone One").down = False
    run = await run_action(engine, ADD_FIVE)
    assert "Added Zone Five to Zone Two" in run.message
    assert "Zone Five" in house.group("Zone Two")


async def test_break_all_keeps_the_leader_playing_when_a_leave_is_slow(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    house.player("Zone Two").leave_lag_reads = 2
    await run_action(engine, BREAK_ALL)
    assert house.player("Zone One").state == "play"
    assert ("Zone Two", "/Stop", {}) in house.commands("/Stop")


async def test_stop_all_breaks_groups_stops_everyone_and_clears_extras(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    run = await run_action(engine, STOP_ALL)
    assert run.ok
    assert all(not p.followers and p.master is None for p in house.players.values())
    assert {name for name, _, _ in house.commands("/Stop")} == {
        p.name for p in house.players.values()
    }
    assert engine.store.extra_rooms("house") == []


async def test_break_all_stops_only_the_freed_players(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    run = await run_action(engine, BREAK_ALL)
    assert run.ok
    stopped = {name for name, _, _ in house.commands("/Stop")}
    assert stopped == {"Zone Two", "Zone Three", "Zone Four"}


async def test_stop_all_skips_a_room_that_is_down(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Six").down = True
    run = await run_action(engine, STOP_ALL)
    assert run.ok and run.down == ["Zone Six"]


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL])
async def test_a_tap_that_reaches_no_player_fails(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    """Nothing was stopped, so the tap must not say so or forget the added rooms."""
    engine.store.add_extra_rooms("house", ["Zone Five"])
    for player in house.players.values():
        player.down = True
    with pytest.raises(RunFailure) as failure:
        await run_action(engine, action)
    assert (failure.value.status, failure.value.message) == (503, "No player answered.")
    assert engine.store.extra_rooms("house") == ["Zone Five"]
    assert engine.runs.recent()[0]["ok"] is False


async def test_unknown_action(engine: Engine) -> None:
    with pytest.raises(RunFailure):
        await run_action(engine, "zzzzzzzz")


async def test_group_report_states(engine: Engine, house: FakeHouse) -> None:
    assert (await group_report(engine, "house")).state == "wrong"
    await engine.play_scene(SCENE_A)
    report = await group_report(engine, "house")
    assert (report.state, report.leader, report.playing) == ("right", "Zone One", True)
    house.player("Zone Two").fixed = True
    assert (await group_report(engine, "house")).state == "fixed"


async def test_group_report_fallback(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone One").down = True
    await engine.play_scene(SCENE_A)
    report = await group_report(engine, "house")
    assert (report.state, report.leader, report.down) == ("fallback", "Zone Two", ["Zone One"])


async def test_group_report_says_what_each_room_is_doing(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone One", "Zone Three")
    house.join("Zone Six", "Zone Two")
    house.player("Zone Four").down = True
    leader = house.player("Zone One")
    leader.state, leader.image = "play", "https://example.com/art.jpg"
    report = await group_report(engine, "house")
    roles = {member.name: (member.role, member.detail) for member in report.members}
    assert roles == {
        "Zone One": ("leads", "Leads the group"),
        "Zone Three": ("follows", "Follows Zone One"),
        "Zone Two": ("elsewhere", "Follows Zone Six"),
        "Zone Four": ("down", "Not answering"),
    }
    assert report.now_playing is not None
    assert (report.now_playing.title, report.now_playing.image) == (
        "Track",
        "https://example.com/art.jpg",
    )


async def test_group_report_follows_the_player_artwork_link(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone One", "Zone Two")
    leader = house.player("Zone One")
    leader.service, leader.service_name = "AppleMusic", "Apple Music"
    leader.image = "/Artwork?service=AppleMusic&songid=1"
    leader.artwork_redirect = "https://example.com/song.jpg"
    report = await group_report(engine, "house")
    assert report.now_playing is not None
    assert report.now_playing.image == "https://example.com/song.jpg"
    assert report.now_playing.service == "Apple Music"
    await group_report(engine, "house")
    assert len(house.commands("/Artwork")) == 1


async def test_group_report_drops_artwork_the_page_cannot_load(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone One", "Zone Two")
    leader = house.player("Zone One")
    leader.image = "/Artwork?service=AppleMusic"
    leader.artwork_redirect = "http://example.com/plain.jpg"
    report = await group_report(engine, "house")
    assert report.now_playing is not None and report.now_playing.image == ""
    assert {m.role for m in report.members} == {"leads", "follows", "alone"}
    house.player("Zone One").image = "/Other?x=1"
    report = await group_report(engine, "house")
    assert report.now_playing is not None and report.now_playing.image == ""
    assert len(house.commands("/Other")) == 0


async def test_a_page_read_logs_rooms_quietly_and_a_tap_does_not(
    engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG, logger="app.play.house"):
        await group_report(engine, "house")
        page_levels = {r.levelno for r in caplog.records if r.getMessage() == "room_state"}
        caplog.clear()
        await engine.play_scene(SCENE_A)
        tap_levels = {r.levelno for r in caplog.records if r.getMessage() == "room_state"}
    assert (page_levels, tap_levels) == ({logging.DEBUG}, {logging.INFO})


async def test_an_empty_library_names_the_missing_source(engine: Engine, house: FakeHouse) -> None:
    house.browse_pages.clear()
    await engine.catalog.refresh(engine.catalog_readers())
    health = scene_health(engine, SCENE_GONE, engine.config.scenes[SCENE_GONE])
    assert health["catalog_loaded"] is True
    assert health["problems"] == ["The playlist p.ZZZZZZZZZZ9 is not in the library."]


async def test_a_failed_section_leaves_only_its_own_kind_open(
    engine: Engine, house: FakeHouse
) -> None:
    house.browse_status[MADE_FOR_YOU_KEY] = 500
    await engine.catalog.refresh(engine.catalog_readers())
    gone = scene_health(engine, SCENE_GONE, engine.config.scenes[SCENE_GONE])
    assert gone["catalog_loaded"] is False
    assert gone["problems"] == ["Apple Music could not be read, so the source was not checked."]
    named = scene_health(engine, SCENE_A, engine.config.scenes[SCENE_A])
    assert named["catalog_loaded"] is True
    assert named["source_name"] == "Playlist A"
    # The radio menus were read, so a station that is not there is really not there.
    station = engine.config.scenes[SCENE_STATION].model_copy(
        update={"source": SourceRef(kind="station", id="ra.9000000009")}
    )
    assert scene_health(engine, SCENE_STATION, station)["problems"] == [
        "The station ra.9000000009 is not in the Apple Music radio list."
    ]


async def test_scene_health_and_check(engine: Engine, house: FakeHouse) -> None:
    unread = scene_health(engine, SCENE_A, engine.config.scenes[SCENE_A])
    assert not unread["catalog_loaded"]
    assert unread["problems"] == ["Apple Music could not be read, so the source was not checked."]
    await engine.catalog.refresh(engine.catalog_readers())
    gone = scene_health(engine, SCENE_GONE, engine.config.scenes[SCENE_GONE])
    assert not gone["healthy"]
    assert gone["problems"] == ["The playlist p.ZZZZZZZZZZ9 is not in the library."]
    named = scene_health(engine, SCENE_A, engine.config.scenes[SCENE_A])
    assert named["healthy"] and named["source_name"] == "Playlist A"
    result = await check_scene(engine, SCENE_GONE)
    assert not result["ok"]
    assert house.commands("/Add", "/Load", "/Play", "/AddSlave") == []


async def test_a_check_reads_apple_music_again(engine: Engine, house: FakeHouse) -> None:
    """The page says that it asks Apple Music now, so a deleted playlist must show."""
    assert (await check_scene(engine, SCENE_A))["ok"]
    house.browse_pages[LIBRARY_KEY] = EMPTY_BROWSE
    result = await check_scene(engine, SCENE_A)
    assert result["problems"] == ["The playlist p.AAAAAAAAAA1 is not in the library."]


# What stop all, break all, add, and remove touch, and what they leave alone.


async def test_stop_all_reaches_a_room_that_the_last_scan_missed(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone Six").down = True
    await engine.directory.scan()
    house.player("Zone Six").down = False
    house.player("Zone Six").state = "play"
    run = await run_action(engine, STOP_ALL)
    assert run.ok and run.down == []
    assert house.player("Zone Six").state == "stop"


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL])
async def test_a_player_that_does_not_stop_is_named(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    house.join("Zone One", "Zone Two")
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.player("Zone Two").state = "play"
    house.player("Zone Two").error_status["/Stop"] = 500
    with pytest.raises(RunFailure, match=r"^Zone Two did not stop\.$") as caught:
        await run_action(engine, action)
    assert caught.value.status == 502
    assert engine.store.extra_rooms("house") == ["Zone Five"]


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL])
async def test_a_player_that_is_not_released_is_named(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    house.join("Zone One", "Zone Two")
    house.player("Zone One").error_status["/RemoveSlave"] = 500
    with pytest.raises(RunFailure, match=r"^Zone Two did not leave its group\.$"):
        await run_action(engine, action)


async def test_break_all_names_a_player_that_never_leaves(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone One", "Zone Two")
    house.player("Zone Two").leave_lag_reads = 1000
    with pytest.raises(RunFailure, match=r"^Zone Two did not leave its group\.$"):
        await run_action(engine, BREAK_ALL)
    assert house.commands("/Stop") == []


async def test_a_room_that_plays_alone_does_not_take_the_house(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone Four").state = "play"
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Zone Five will join on the next scene"
    assert house.commands("/AddSlave", "/RemoveSlave") == []


async def test_adding_a_room_moves_only_that_room(engine: Engine, house: FakeHouse) -> None:
    """The next scene sets the whole group. Until then the others stay where they are."""
    house.join("Zone One", "Zone Two", "Zone Six")
    house.player("Zone One").state = "play"
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Added Zone Five to Zone One"
    assert house.group("Zone One") == {"Zone Two", "Zone Six", "Zone Five"}
    assert house.commands("/RemoveSlave") == []


async def test_removing_a_room_that_is_not_in_the_group_changes_nothing(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone Six", "Zone Five")
    house.player("Zone Six").state = "play"
    run = await run_action(engine, REMOVE_FIVE)
    assert run.ok
    assert "Zone Five was not in the group, so nothing changed for it" in run.steps
    assert house.commands("/RemoveSlave", "/Stop") == []
    house.player("Zone Six").followers = []
    house.player("Zone Five").master = None
    house.player("Zone Five").state = "play"
    assert (await run_action(engine, REMOVE_FIVE)).ok
    assert house.player("Zone Five").state == "play"


async def test_removing_a_room_that_joined_in_the_bluos_app(
    engine: Engine, house: FakeHouse
) -> None:
    """Never added here, but it plays with the group, so it is what the tap means."""
    house.join("Zone One", "Zone Two", "Zone Five")
    house.player("Zone One").state = "play"
    assert (await run_action(engine, REMOVE_FIVE)).ok
    assert house.group("Zone One") == {"Zone Two"}


async def test_a_removed_room_that_does_not_stop_stays_added(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone Five").state = "play"
    house.player("Zone Five").error_status["/Stop"] = 500
    with pytest.raises(RunFailure, match=r"^Zone Five did not stop\.$"):
        await run_action(engine, REMOVE_FIVE)
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_an_added_room_that_cannot_be_saved_says_so(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(_payload: str) -> None:
        raise OSError("No space left on device")

    await engine.play_scene(SCENE_A)
    monkeypatch.setattr(engine.store, "_write", full)
    with pytest.raises(RunFailure) as caught:
        await run_action(engine, ADD_FIVE)
    assert caught.value.message == (
        "Added Zone Five to Zone One, but Valence could not save that for a restart."
    )
    assert "Zone Five" in house.group("Zone One")
    assert engine.store.extra_rooms("house") == ["Zone Five"]


# Who leads now, and who leads next.


async def test_an_idle_house_has_no_leader_yet(engine: Engine) -> None:
    report = await group_report(engine, "house")
    assert (report.leader, report.next_leader, report.playing) == ("", "Zone One", False)
    assert {member.role for member in report.members} == {"alone"}
    assert report.now_playing is None


async def test_the_report_names_the_room_that_leads_now(engine: Engine, house: FakeHouse) -> None:
    """After a fallback the preferred leader comes back, and the music plays on elsewhere."""
    house.player("Zone One").down = True
    await engine.play_scene(SCENE_A)
    house.player("Zone One").down = False
    report = await group_report(engine, "house")
    assert (report.leader, report.next_leader, report.playing) == ("Zone Two", "Zone One", True)
    assert (report.state, report.detail) == ("wrong", "The next scene will set the group")
    roles = {member.name: member.role for member in report.members}
    assert roles == {
        "Zone One": "alone",
        "Zone Two": "leads",
        "Zone Three": "follows",
        "Zone Four": "follows",
    }
    assert report.now_playing is not None


async def test_a_group_with_nobody_there_is_down(engine: Engine, house: FakeHouse) -> None:
    for player in house.players.values():
        player.down = True
    report = await group_report(engine, "house")
    assert (report.state, report.leader, report.next_leader) == ("down", "", "")


async def test_two_players_with_one_name_are_a_problem(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone Six").name = "Zone Two"
    await engine.directory.scan()
    assert "room_name_repeated" in caplog.messages
    health = scene_health(engine, SCENE_A, engine.config.scenes[SCENE_A])
    assert "Two players are named Zone Two. Rename one in the BluOS app." in health["problems"]


async def test_a_check_fails_for_an_album_when_apple_music_does(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.catalog.refresh(engine.catalog_readers())
    for player in house.players.values():
        player.error_status["/Browse"] = 500
    result = await check_scene(engine, SCENE_ALBUM)
    assert result["problems"] == ["Apple Music could not be read, so the source was not checked."]


async def test_the_last_room_that_is_on_is_not_the_group(engine: Engine, house: FakeHouse) -> None:
    for name in ("Zone Two", "Zone Three", "Zone Four"):
        house.player(name).down = True
    house.player("Zone One").state = "play"
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Zone Five will join on the next scene"
    assert house.commands("/AddSlave") == []


async def test_a_room_joins_a_group_that_has_only_one_room(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house, ONE_ROOM)
    await built.directory.scan()
    house.player("Zone One").state = "play"
    assert (await run_action(built, ADD_FIVE)).message == "Added Zone Five to Zone One"


async def test_adding_the_room_that_already_leads(engine: Engine, house: FakeHouse) -> None:
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.join("Zone Five", "Zone One", "Zone Two")
    house.player("Zone Five").state = "play"
    run = await run_action(engine, ADD_FIVE)
    assert run.message == "Zone Five already leads the group"
    assert house.commands("/AddSlave", "/RemoveSlave") == []


async def test_removing_says_what_it_did(engine: Engine, house: FakeHouse) -> None:
    assert (await run_action(engine, REMOVE_FIVE)).message == "Zone Five was not in the group"
    house.player("Zone Five").down = True
    with pytest.raises(RunFailure, match=r"^Zone Five did not answer\.$"):
        await run_action(engine, REMOVE_FIVE)


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL])
async def test_a_room_held_by_a_leader_that_is_off_is_not_a_success(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    house.join("Zone One", "Zone Six")
    house.player("Zone One").down = True
    engine.store.add_extra_rooms("house", ["Zone Five"])
    with pytest.raises(RunFailure, match=r"^Zone Six did not leave its group\.$"):
        await run_action(engine, action)
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_stop_all_leaves_a_fixed_group_together(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone Six", "Zone Four")
    house.player("Zone Six").state = "play"
    for name in ("Zone Six", "Zone Four"):
        house.player(name).fixed = True
    assert (await run_action(engine, STOP_ALL)).ok
    assert house.group("Zone Six") == {"Zone Four"}
    assert house.player("Zone Six").state == "stop"


async def test_a_room_that_does_not_join_the_music_fails_the_tap(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    house.player("Zone Five").ignored_joins = 10
    with pytest.raises(RunFailure, match=r"^Zone Five did not join the group\.$"):
        await run_action(engine, ADD_FIVE)
    assert engine.store.extra_rooms("house") == ["Zone Five"]


async def test_an_added_room_that_is_held_somewhere_stays_added(
    engine: Engine, house: FakeHouse
) -> None:
    """By a leader that refuses, or by a player that no scan finds."""
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.join("Zone Six", "Zone Five")
    house.player("Zone Six").error_status["/RemoveSlave"] = 500
    with pytest.raises(RunFailure, match=r"^Zone Five did not leave the group\.$"):
        await run_action(engine, REMOVE_FIVE)
    house.player("Zone Six").followers.clear()
    house.player("Zone Five").master = Endpoint("192.168.1.250", 11000)
    with pytest.raises(RunFailure, match=r"^Zone Five did not leave the group\.$"):
        await run_action(engine, REMOVE_FIVE)
    assert house.strangers == [] and house.commands("/Stop") == []
    assert engine.store.extra_rooms("house") == ["Zone Five"]


@pytest.mark.parametrize("problem", ["refuses", "never leaves"])
async def test_a_leading_room_keeps_playing_while_it_still_leads(
    engine: Engine, house: FakeHouse, problem: str
) -> None:
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.join("Zone Five", "Zone One")
    if problem == "refuses":
        house.player("Zone Five").error_status["/RemoveSlave"] = 500
    else:
        house.player("Zone One").leave_lag_reads = 1000
    with pytest.raises(RunFailure, match=r"^Zone Five did not leave the group\.$"):
        await run_action(engine, REMOVE_FIVE)
    assert house.commands("/Stop") == []


async def test_a_leading_room_lets_a_stranger_go_without_asking_it(
    engine: Engine, house: FakeHouse
) -> None:
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.player("Zone Five").followers.append(Endpoint("192.168.1.250", 11000))
    assert (await run_action(engine, REMOVE_FIVE)).message == "Removed Zone Five"
    assert house.player("Zone Five").followers == [] and house.strangers == []


async def test_a_group_report_when_only_one_room_answers(engine: Engine, house: FakeHouse) -> None:
    for name in ("Zone Two", "Zone Three", "Zone Four"):
        house.player(name).down = True
    house.player("Zone One").state = "play"
    report = await group_report(engine, "house")
    assert (report.state, report.leader, report.playing) == ("right", "Zone One", True)
    assert len(report.down) == 3


async def test_a_group_report_names_a_room_that_leads_elsewhere(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone One", "Zone Two", "Zone Three")
    house.join("Zone Four", "Zone Six")
    report = await group_report(engine, "house")
    details = {member.name: member.detail for member in report.members}
    assert details["Zone Four"] == "Leads another group"


async def test_scene_health_names_rooms_that_are_not_there(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(
        house,
        CONFIG.replace("rooms: [Zone One, Zone Three", "rooms: [Zone Ten, Zone One, Zone Three"),
    )
    house.player("Zone Four").down = True
    await built.directory.scan()
    house.player("Zone Three").down = True
    await built.directory.scan()
    await built.catalog.refresh(built.catalog_readers())
    assert scene_health(built, SCENE_A, built.config.scenes[SCENE_A])["problems"] == [
        "Zone Ten has not been found on the network.",
        "Zone Three was missing from the last scan.",
        "Zone Four has not been found on the network.",
    ]
    run = await built.play_scene(SCENE_A)
    assert run.ok and run.down == ["Zone Ten", "Zone Three", "Zone Four"]


async def test_break_all_with_a_follower_that_is_off(engine: Engine, house: FakeHouse) -> None:
    """Its leader lets it go. It cannot say so itself, and that is no failure."""
    house.join("Zone One", "Zone Two", "Zone Four")
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.player("Zone Four").down = True
    run = await run_action(engine, BREAK_ALL)
    assert run.message == "Ungrouped 3 players" and run.down == ["Zone Four"]
    assert house.group("Zone One") == set()
    assert engine.store.extra_rooms("house") == []


async def test_break_all_counts_only_what_was_grouped(
    engine: Engine, house: FakeHouse, make_engine: EngineFactory
) -> None:
    assert (await run_action(engine, BREAK_ALL)).message == "No players were grouped"
    house.join("Zone One", "Zone Two")
    assert (await run_action(engine, BREAK_ALL)).message == "Ungrouped 2 players"
    assert (await run_action(engine, STOP_ALL)).message == "Stopped 6 players"
    for player in list(house.players.values())[1:]:
        player.down = True
    assert (await run_action(engine, STOP_ALL)).message == "Stopped 1 player"


async def test_a_check_counts_only_the_lists_that_have_the_music(
    engine: Engine, house: FakeHouse
) -> None:
    house.browse_status[MADE_FOR_YOU_KEY] = 500
    assert (await check_scene(engine, SCENE_A))["ok"]
    house.browse_status[LIBRARY_KEY] = 500
    unread = "Apple Music could not be read, so the source was not checked."
    assert (await check_scene(engine, SCENE_A))["problems"] == [unread]


async def test_a_check_says_ready_when_only_a_room_is_off(engine: Engine, house: FakeHouse) -> None:
    """The scene would play without that room, so that is a note and not a problem."""
    house.player("Zone Four").down = True
    result = await check_scene(engine, SCENE_A)
    assert result["ok"] and result["problems"] == []
    assert result["notes"] == ["Zone Four does not answer, so it would be left out."]
    for player in house.players.values():
        player.down = True
    result = await check_scene(engine, SCENE_A)
    assert not result["ok"] and result["problems"][0] == "No room in the group answered"


async def test_a_check_is_content_with_one_list_that_has_the_music(
    engine: Engine, house: FakeHouse
) -> None:
    house.browse_pages[MADE_FOR_YOU_KEY] = house.browse_pages[LIBRARY_KEY]
    assert (await check_scene(engine, SCENE_A))["ok"]
    house.browse_status[LIBRARY_KEY] = 500
    assert (await check_scene(engine, SCENE_A))["ok"]


# A call that fails is not always a room that failed. What the room does decides.


async def test_stop_all_lets_a_room_leave_before_it_stops_it(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    house.player("Zone Two").leave_lag_reads = 3
    house.player("Zone Two").refuses_stop_while_leaving = True
    house.calls.clear()
    run = await run_action(engine, STOP_ALL)
    assert run.message == "Stopped 6 players"
    assert not [step for step in run.steps if "failed" in step]
    # The music stops at once, because the leader does not wait for the others.
    stops = [name for name, _, _ in house.commands("/Stop")]
    assert stops.index("Zone One") < stops.index("Zone Two")
    assert {player.state for player in house.players.values()} == {"stop"}


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL, REMOVE_FIVE])
async def test_a_stop_without_an_answer_that_worked_is_no_failure(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone Five").unanswered = {"/Stop"}
    run = await run_action(engine, action)
    assert run.ok and "Zone Five is not playing" in run.steps
    assert "Stop Zone Five failed: timeout ReadTimeout" in run.steps
    assert engine.store.extra_rooms("house") == []


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL, REMOVE_FIVE])
async def test_a_release_without_an_answer_that_worked_is_no_failure(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    await engine.play_scene(SCENE_A)
    await run_action(engine, ADD_FIVE)
    house.player("Zone One").unanswered = {"/RemoveSlave"}
    assert (await run_action(engine, action)).ok
    assert "Zone Five" not in house.group("Zone One")


async def test_a_stop_that_got_lost_is_sent_once_more(engine: Engine, house: FakeHouse) -> None:
    player = house.player("Zone Six")
    player.state, player.service, player.lost_stops = "play", "AppleMusic", 1
    assert (await run_action(engine, STOP_ALL)).ok
    assert player.state == "stop"
    player.state, player.lost_stops = "play", 2
    with pytest.raises(RunFailure, match=r"^Zone Six did not stop\.$"):
        await run_action(engine, STOP_ALL)


async def test_a_player_that_says_nothing_after_a_failed_stop_did_not_stop(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone Six").error_status = {"/Stop": 500, "/Status": 500}
    with pytest.raises(RunFailure, match=r"^Zone Six did not stop\.$"):
        await run_action(engine, STOP_ALL)


@pytest.mark.parametrize("action", [STOP_ALL, BREAK_ALL])
async def test_a_room_that_is_off_and_was_not_released_is_named(
    engine: Engine, house: FakeHouse, action: str
) -> None:
    house.join("Zone One", "Zone Two")
    house.player("Zone One").error_status["/RemoveSlave"] = 500
    house.player("Zone Two").down = True
    with pytest.raises(RunFailure, match=r"^Zone Two did not leave its group\.$"):
        await run_action(engine, action)


async def test_a_removed_leader_that_lets_go_without_an_answer(
    engine: Engine, house: FakeHouse
) -> None:
    engine.store.add_extra_rooms("house", ["Zone Five"])
    house.join("Zone Five", "Zone Six")
    house.player("Zone Five").unanswered = {"/RemoveSlave"}
    assert (await run_action(engine, REMOVE_FIVE)).message == "Removed Zone Five"
    assert house.group("Zone Five") == set()
