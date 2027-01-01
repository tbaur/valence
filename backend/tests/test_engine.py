# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

import pytest

from app.apple_music import catalog as catalog_module
from app.apple_music.catalog import Source
from app.bluos.client import PlayerError
from app.bluos.models import PlayerStatus
from app.bluos.xml import MAX_TEXT_LENGTH
from app.discovery import directory as directory_module
from app.endpoints import Endpoint
from app.play.actions import run_action
from app.play.checks import group_report, scene_health
from app.play.engine import Engine, plays_scene
from app.play.errors import RunFailure
from app.play.house import RoomRead
from app.play.plan import plan_group
from app.play.runs import Run
from app.state import RoomRecord
from tests.conftest import EngineFactory
from tests.fakes import (
    ALBUM_KEY,
    CONFIG,
    EMPTY_BROWSE,
    FEATURED_KEY,
    ONE_ROOM,
    SCENE_A,
    SCENE_ALBUM,
    SCENE_D,
    SCENE_GONE,
    SCENE_STATION,
    STOP_ALL,
    FakeHouse,
    FakePlayer,
)

GROUP_CALLS = ("/AddSlave", "/RemoveSlave")
HOUSE_FOLLOWERS = {"Zone Two", "Zone Three", "Zone Four"}


async def test_builds_the_group_and_plays_shuffled_with_repeat(
    engine: Engine, house: FakeHouse
) -> None:
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone One"
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    plays = house.commands("/Add", "/Load", "/Play")
    assert plays == [
        (
            "Zone One",
            "/Add",
            {
                "playlistid": ["p.AAAAAAAAAA1"],
                "playnow": ["1"],
                "service": ["AppleMusic"],
                "shuffle": ["1"],
            },
        )
    ]
    assert house.commands("/Repeat") == [("Zone One", "/Repeat", {"state": ["0"]})]
    assert house.commands("/Shuffle") == []
    assert run.message == "Playing Playlist A in Zone One +3"


async def test_a_state_write_failure_still_returns_the_play(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_payload: str) -> None:
        raise OSError("full")

    monkeypatch.setattr(engine.store, "_write", fail)
    assert (await engine.play_scene(SCENE_A)).ok
    assert engine.runs.recent()[0]["target_id"] == SCENE_A


async def test_a_tap_is_still_there_after_restart(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    engine = make_engine(house)
    await engine.directory.scan()
    await engine.play_scene(SCENE_A)
    restarted = make_engine(house)
    assert restarted.runs.recent()[0]["target_id"] == SCENE_A


async def test_switching_playlists_does_not_touch_a_right_group(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone One", "Zone Three", "Zone Two", "Zone Four")
    run = await engine.play_scene(SCENE_D)
    assert run.ok
    assert house.commands(*GROUP_CALLS) == []
    assert "Group already right under Zone One" in run.steps
    assert house.commands("/Load")[0][2]["id"] == ["p.DDDDDDDDDD4"]
    assert house.commands("/Shuffle") == [("Zone One", "/Shuffle", {"state": ["0"]})]
    assert house.commands("/Repeat") == [("Zone One", "/Repeat", {"state": ["2"]})]


async def test_an_album_plays_in_order(engine: Engine, house: FakeHouse) -> None:
    run = await engine.play_scene(SCENE_ALBUM)
    assert run.ok and run.leader == "Zone One"
    play = house.commands("/Add")[-1][2]
    assert play["albumid"] == ["l.0000001"]
    assert play["playnow"] == ["1"]
    assert play["clear"] == ["1"]
    assert house.commands("/Shuffle") == [("Zone One", "/Shuffle", {"state": ["0"]})]
    assert house.commands("/Repeat") == [("Zone One", "/Repeat", {"state": ["2"]})]


async def test_a_shuffled_album_uses_the_shuffle_link(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    text = CONFIG.replace(
        "source: { kind: album, id: l.0000001 }",
        "source: { kind: album, id: l.0000001 }\n    shuffle: true",
    )
    engine = make_engine(house, text)
    await engine.directory.scan()
    run = await engine.play_scene(SCENE_ALBUM)
    assert run.ok
    play = house.commands("/Add")[-1][2]
    assert play["albumid"] == ["l.0000001"]
    assert play["clear"] == ["1"]
    assert house.commands("/Shuffle") == [("Zone One", "/Shuffle", {"state": ["1"]})]
    assert house.commands("/Repeat") == [("Zone One", "/Repeat", {"state": ["2"]})]


async def test_an_album_that_left_recently_added_still_plays(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_ALBUM)
    house.calls.clear()
    house.browse_pages[ALBUM_KEY] = (
        "<browse>"
        '<item playURL="/Add?playnow=1&amp;service=AppleMusic&amp;albumid=l.0000002" '
        'text="Album Two" type="album">'
        "<contextMenu>"
        '<item type="add-now" text="Play now" actionURL="/Add?albumid=l.0000002&amp;clear=1'
        '&amp;playnow=1&amp;service=AppleMusic&amp;shuffle=0&amp;where=next"/>'
        "</contextMenu></item>"
        "</browse>"
    )
    await engine.catalog.refresh(engine.catalog_readers(), force=True)
    health = scene_health(engine, SCENE_ALBUM, engine.config.scenes[SCENE_ALBUM])
    assert health["healthy"]
    assert health["catalog_loaded"] is True
    assert health["source_name"] == ""
    assert health["source_image"] == ""
    run = await engine.play_scene(SCENE_ALBUM)
    assert run.ok
    play = house.commands("/Add")[-1][2]
    assert play["albumid"] == ["l.0000001"]
    assert play["clear"] == ["1"]


async def test_an_album_without_a_link_shape_cannot_play(engine: Engine, house: FakeHouse) -> None:
    house.browse_pages[ALBUM_KEY] = EMPTY_BROWSE
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_ALBUM)
    assert caught.value.status == 422
    assert caught.value.message == "No album play link has been read yet, so Album One cannot play."
    health = scene_health(engine, SCENE_ALBUM, engine.config.scenes[SCENE_ALBUM])
    assert health["problems"] == ["No album play link has been read yet."]
    assert health["source_name"] == ""


async def test_station_plays_without_repeat(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_STATION)
    assert house.commands("/Play")[0][2]["url"] == ["AppleMusic:live:ra.1000000001"]
    assert house.commands("/Repeat", "/Shuffle") == []


async def test_first_leader_down_means_the_second_leads(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone One").down = True
    run = await engine.play_scene(SCENE_A)
    assert run.leader == "Zone Two"
    assert house.group("Zone Two") == {"Zone Three", "Zone Four"}
    assert run.down == ["Zone One"]
    assert "Zone One is not working, so Zone Two leads" in run.steps


async def test_both_leaders_down_means_the_next_room_leads(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone One").down = True
    house.player("Zone Two").down = True
    run = await engine.play_scene(SCENE_A)
    assert run.leader == "Zone Three"
    assert house.group("Zone Three") == {"Zone Four"}


async def test_preferred_leader_takes_back_the_group(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone Two", "Zone One", "Zone Three", "Zone Four")
    run = await engine.play_scene(SCENE_A)
    assert run.leader == "Zone One"
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    assert house.group("Zone Two") == set()


async def test_rooms_leave_a_foreign_group(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone Six", "Zone Four")
    house.join("Zone One", "Zone Five")
    await engine.play_scene(SCENE_A)
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    assert house.group("Zone Six") == set()
    assert ("Zone One", "/RemoveSlave", {"slave": ["192.168.1.12"], "port": ["11010"]}) in (
        house.commands("/RemoveSlave")
    )


async def test_leader_that_does_not_play_hands_over(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone One").plays = False
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone Two"
    assert "Zone One did not start playing" in run.steps
    assert house.group("Zone Two") == {"Zone One", "Zone Three", "Zone Four"}
    assert run.message.endswith("in Zone Two +3")


async def test_a_refused_link_is_not_a_success_while_old_music_plays(
    engine: Engine, house: FakeHouse
) -> None:
    leader = house.player("Zone One")
    leader.state, leader.rejects_play = "play", True
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone Two"
    assert "Zone One did not start playing" in run.steps


async def test_a_station_that_does_not_start_is_not_a_success_while_a_playlist_plays(
    engine: Engine, house: FakeHouse
) -> None:
    leader = house.player("Zone One")
    leader.state, leader.plays = "play", False
    run = await engine.play_scene(SCENE_STATION)
    assert run.ok and run.leader == "Zone Two"
    assert "Zone One did not start playing" in run.steps


async def test_a_playlist_that_does_not_start_is_not_a_success_while_old_music_plays(
    engine: Engine, house: FakeHouse
) -> None:
    leader = house.player("Zone One")
    leader.state, leader.plays = "play", False
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone Two"


async def test_switching_from_a_playlist_to_a_station_confirms_the_station(
    engine: Engine, house: FakeHouse
) -> None:
    await engine.play_scene(SCENE_A)
    house.player("Zone One").connecting_reads = 3
    run = await engine.play_scene(SCENE_STATION)
    assert run.ok and run.leader == "Zone One"
    assert "Zone One did not start playing" not in run.steps


async def test_the_same_playlist_again_is_a_success(engine: Engine, house: FakeHouse) -> None:
    await engine.play_scene(SCENE_A)
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone One"


async def test_old_music_is_not_a_success_when_the_old_queue_was_not_read(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the old queue id, the music that already played looks like the new music."""
    await engine.play_scene(SCENE_A)
    house.calls.clear()
    zone_one = house.player("Zone One").endpoint
    real = engine._status_or_none

    async def unread_leader(leader: Endpoint) -> PlayerStatus | None:
        return None if leader == zone_one else await real(leader)

    monkeypatch.setattr(engine, "_status_or_none", unread_leader)
    run = await engine.play_scene(SCENE_D)
    assert run.leader == "Zone Two"
    assert "Zone One did not say what it plays, so it cannot lead" in run.steps
    assert [name for name, _, _ in house.commands("/Add", "/Load")] == ["Zone Two"]


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        (PlayerStatus("play", "Airplay", "", "Track"), True),
        (PlayerStatus("stop", "AppleMusic", "", "Track"), True),
        (PlayerStatus("play", "AppleMusic", "", "Track", queue_id="1"), True),
        (PlayerStatus("play", "AppleMusic", "", "Track", queue_id="2"), False),
        (PlayerStatus("stop", "AppleMusic", "", "Track", queue_id="2"), False),
    ],
)
def test_a_playlist_counts_as_started_when_the_queue_is_new(
    before: PlayerStatus, expected: bool, engine: Engine
) -> None:
    status = PlayerStatus("play", "AppleMusic", "", "Track", queue_id="2")
    assert plays_scene(status, engine.config.scenes[SCENE_A], before) is expected


def _logged(caplog: pytest.LogCaptureFixture, message: str) -> list[dict[str, object]]:
    return [vars(record) for record in caplog.records if record.getMessage() == message]


async def test_a_refused_play_link_logs_the_player_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").error_status["/Add"] = 503
    with caplog.at_level(logging.WARNING, logger="app.play.engine"):
        run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone Two"
    assert "Play call failed: http_status 503" in run.steps
    logged = _logged(caplog, "leader_did_not_play")
    assert [(r["leader"], r["outcome"], r["path"], r["detail"]) for r in logged] == [
        ("Zone One", "http_status", "/Add", "503")
    ]


async def test_a_leader_that_takes_the_link_and_stays_quiet_logs_not_playing(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").plays = False
    with caplog.at_level(logging.WARNING, logger="app.play.engine"):
        run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone Two"
    logged = _logged(caplog, "leader_did_not_play")
    assert [(r["leader"], r["outcome"], r["detail"]) for r in logged] == [
        ("Zone One", "not_playing", "")
    ]
    assert "path" not in logged[0]


async def test_a_leader_whose_status_fails_after_the_link_logs_the_status_error(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").status_error_after_play = 500
    with (
        caplog.at_level(logging.WARNING, logger="app.play.engine"),
        pytest.raises(RunFailure) as caught,
    ):
        await engine.play_scene(SCENE_A)
    # The other rooms already follow Zone One, which no longer answers.
    assert caught.value.status == 503
    logged = _logged(caplog, "leader_did_not_play")
    assert [(r["leader"], r["outcome"], r["path"], r["detail"]) for r in logged] == [
        ("Zone One", "http_status", "/Status", "500")
    ]


async def test_a_refused_repeat_logs_the_player_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").error_status["/Repeat"] = 500
    with (
        caplog.at_level(logging.WARNING, logger="app.play.engine"),
        pytest.raises(RunFailure) as caught,
    ):
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 502
    assert "Shuffle or repeat call failed: http_status 500" in engine.runs.recent()[0]["steps"]
    logged = _logged(caplog, "shuffle_repeat_failed")
    assert [(r["outcome"], r["path"], r["detail"]) for r in logged] == [
        ("http_status", "/Repeat", "500")
    ]


async def test_a_scan_that_gets_an_error_logs_the_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone Four").error_status["/SyncStatus"] = 500
    with caplog.at_level(logging.INFO, logger="app.discovery.directory"):
        await engine.directory.scan()
    logged = _logged(caplog, "scan_no_answer")
    assert [(r["outcome"], r["detail"]) for r in logged] == [("http_status", "500")]


async def test_a_room_that_answers_with_an_error_logs_the_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone Four").error_status["/SyncStatus"] = 500
    with caplog.at_level(logging.INFO, logger="app.play.house"):
        run = await engine.play_scene(SCENE_A)
    assert run.ok and "Zone Four" in run.down
    logged = _logged(caplog, "room_no_answer")
    assert logged
    assert {(r["room"], r["outcome"], r["detail"]) for r in logged} == {
        ("Zone Four", "http_status", "500")
    }


async def test_a_refused_join_logs_the_player_status(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").error_status["/AddSlave"] = 500
    with caplog.at_level(logging.WARNING, logger="app.play.grouping"):
        await engine.play_scene(SCENE_A)
    logged = _logged(caplog, "sync_call_failed")
    assert logged
    assert {(r["path"], r["outcome"], r["detail"]) for r in logged} == {
        ("AddSlave", "http_status", "500")
    }


def test_a_long_error_document_is_cut_short_for_the_log() -> None:
    error = PlayerError(Endpoint("192.168.1.10"), "/Load", "bluos_error", "x" * 500)
    assert error.detail == "x" * 200
    assert error.reason == "bluos_error " + "x" * 200
    assert str(error).endswith(": bluos_error " + "x" * 200)


async def test_rooms_held_by_a_leader_that_went_down(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone One", "Zone Two", "Zone Three", "Zone Four")
    house.player("Zone One").down = True
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 503
    assert caught.value.message == "The rooms still follow Zone One, which is not answering."
    assert house.commands("/Add", "/Load", "/Play") == []


async def test_nobody_plays_is_a_failure(engine: Engine, house: FakeHouse) -> None:
    for player in house.players.values():
        player.plays = False
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 502
    assert engine.runs.recent()[0]["ok"] is False


async def test_a_room_that_answers_on_the_second_attempt_is_not_down(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone One").rejects_play = True
    house.player("Zone Four").failed_sync_reads = 1
    run = await engine.play_scene(SCENE_A)
    assert run.ok
    assert "Zone Four" not in run.down
    assert "Zone Four" in house.group(run.leader)


async def test_a_preferred_leader_waits_until_it_has_left(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone Two", "Zone One", "Zone Three", "Zone Four")
    house.player("Zone One").leave_lag_reads = 3
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone One"


async def test_a_second_tap_is_refused_while_the_group_is_busy(engine: Engine) -> None:
    await engine._locks["house"].acquire()
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 409
    assert caught.value.message == "Another tap is using one of these rooms."
    engine._locks["house"].release()


async def test_a_busy_overlapping_group_refuses_the_tap(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    config = (
        "groups:\n"
        "  house:\n    rooms: [Zone One, Zone Two]\n"
        "  second:\n    rooms: [Zone Two, Zone Three]\n"
        "scenes:\n"
        "  k7m2q9xw:\n"
        "    name: Playlist A\n    group: house\n"
        "    source: { kind: playlist, id: p.AAAAAAAAAA1 }\n"
    )
    built = make_engine(house, config)
    await built.directory.scan()
    await built._locks["second"].acquire()
    with pytest.raises(RunFailure) as caught:
        await built.play_scene(SCENE_A)
    assert caught.value.status == 409
    built._locks["second"].release()


def test_a_station_id_must_match_the_whole_id(engine: Engine) -> None:
    scene = engine.config.scenes[SCENE_STATION]
    short = scene.model_copy(update={"source": scene.source.model_copy(update={"id": "ra.1"})})
    status = PlayerStatus("stream", "AppleMusic", "AppleMusic:live:ra.1000000001", "Live")
    before = PlayerStatus("stop", "", "", "")
    assert plays_scene(status, scene, before) is True
    assert plays_scene(status, short, before) is False


async def test_a_room_that_is_down_does_not_stop_the_others(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone Four").down = True
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.down == ["Zone Four"]
    assert house.group("Zone One") == {"Zone Two", "Zone Three"}


async def test_everything_down_is_a_failure(engine: Engine, house: FakeHouse) -> None:
    for player in house.players.values():
        player.down = True
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 503


async def test_fixed_group_refuses(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Two").fixed = True
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_A)
    assert caught.value.status == 409
    assert "Zone Two is in a fixed group" in caught.value.message
    assert house.commands(*GROUP_CALLS, "/Add") == []


async def test_missing_playlist_says_so(engine: Engine, house: FakeHouse) -> None:
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_GONE)
    assert caught.value.status == 422
    assert caught.value.message == "Gone is no longer in your library."


async def test_unknown_scene(engine: Engine) -> None:
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene("zzzzzzzz")
    assert caught.value.status == 404


async def test_stop_first_outside_bluos(make_engine: EngineFactory, house: FakeHouse) -> None:
    config = (
        "groups:\n  house:\n    rooms: [Zone One, Zone Two]\n"
        "scenes:\n  k7m2q9xw:\n    name: A\n    group: house\n    stop_first: outside-bluos\n"
        "    source: { kind: playlist, id: p.AAAAAAAAAA1 }\n"
    )
    built = make_engine(house, config)
    await built.directory.scan()
    house.player("Zone Two").state = "play"
    house.player("Zone Two").service = "Airplay"
    house.player("Zone One").state = "play"
    house.player("Zone One").service = "AppleMusic"
    run = await built.play_scene("k7m2q9xw")
    assert house.commands("/Stop") == [("Zone Two", "/Stop", {})]
    assert "Stopped Zone Two (Airplay)" in run.steps


async def test_cached_address_that_answers_as_another_room_rescans(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house)
    await built.directory.scan()
    rooms = built.store.rooms()
    swapped = [
        room.model_copy(update={"ip": "192.168.1.13", "port": 11000})
        if room.name == "Zone Four"
        else room
        for room in rooms
        if room.name != "Zone Six"
    ]
    built.store.replace_rooms(swapped)
    run = await built.play_scene(SCENE_A)
    assert run.ok and run.down == []
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    assert built.directory.endpoint_for("Zone Four") == Endpoint("192.168.1.12", 11000)


async def test_cached_address_that_does_not_answer_rescans(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house)
    built.store.replace_rooms(
        [RoomRecord(name="Zone Four", ip="192.168.1.99", port=11000)]
        + [
            RoomRecord(name=p.name, ip=p.endpoint.ip, port=p.endpoint.port)
            for p in house.players.values()
            if p.name != "Zone Four"
        ]
    )
    run = await built.play_scene(SCENE_A)
    assert run.ok and run.down == []
    assert built.directory.endpoint_for("Zone Four") == Endpoint("192.168.1.12", 11000)


async def test_a_room_that_does_not_join_gets_one_retry(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Four").ignored_joins = 1
    run = await engine.play_scene(SCENE_A)
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    joins = [q for name, _, q in house.commands("/AddSlave") if q["slave"] == ["192.168.1.12"]]
    assert len(joins) == 2
    assert run.down == []


async def test_a_slow_join_is_waited_for_not_sent_again(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Four").join_lag_reads = 3
    run = await engine.play_scene(SCENE_A)
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    joins = [q for name, _, q in house.commands("/AddSlave") if q["slave"] == ["192.168.1.12"]]
    assert len(joins) == 1
    assert run.down == []


async def test_a_room_that_never_joins_is_left_out(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Four").ignored_joins = 5
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.left_out == ["Zone Four"] and run.down == []
    assert "Zone Four did not join" in run.steps
    assert run.message == "Playing Playlist A in Zone One +2"


async def test_the_time_limit_starts_with_the_group(engine: Engine) -> None:
    engine.settings = engine.settings.model_copy(update={"run_deadline_seconds": 0.05})

    async def slow_library_then_done() -> str:
        await asyncio.sleep(0.1)
        async with engine.hold(["house"]):
            return "played"

    assert (await engine.finish(Run("scene", SCENE_A, "A"), slow_library_then_done)).ok

    async def slow_players() -> str:
        async with engine.hold(["house"]):
            await asyncio.sleep(1)
        return "never"

    with pytest.raises(RunFailure) as caught:
        await engine.finish(Run("scene", SCENE_A, "A"), slow_players)
    assert caught.value.status == 504
    assert engine.runs.recent()[0]["message"] == "Valence ran out of time talking to the players."
    assert not engine._locks["house"].locked()


async def test_a_tap_that_is_cut_off_by_a_stop_says_so(engine: Engine) -> None:
    async def endless() -> str:
        await asyncio.Event().wait()
        return "never"

    tap = asyncio.create_task(engine.finish(Run("scene", SCENE_A, "A"), endless))
    await asyncio.sleep(0)
    tap.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tap
    last = engine.runs.recent()[0]
    assert (last["ok"], last["message"]) == (False, "Valence was stopped during this tap.")


async def test_unexpected_error_is_a_generic_500(engine: Engine) -> None:
    async def broken() -> str:
        raise RuntimeError("internal detail")

    with pytest.raises(RunFailure) as caught:
        await engine.finish(Run("scene", SCENE_A, "A"), broken)
    assert caught.value.status == 500
    assert "internal detail" not in caught.value.message


async def test_client_refuses_addresses_off_the_lan(engine: Engine) -> None:
    with pytest.raises(PlayerError) as caught:
        await engine.client.status(Endpoint("8.8.8.8"))
    assert caught.value.kind == "rejected"


async def test_scan_keeps_missing_rooms(engine: Engine, house: FakeHouse) -> None:
    house.player("Zone Six").down = True
    rooms = {room.name: room for room in await engine.directory.scan()}
    assert rooms["Zone Six"].missing
    assert not rooms["Zone One"].missing
    house.player("Zone Six").down = False
    rooms = {room.name: room for room in await engine.directory.scan()}
    assert not rooms["Zone Six"].missing


async def test_a_group_read_that_fails_once_is_read_again(engine: Engine, house: FakeHouse) -> None:
    reads = await engine.reader.read(engine.group_rooms("house"))
    plan = plan_group(reads["Zone One"], reads, engine.directory.is_known)
    house.player("Zone One").failed_sync_reads = 1
    run = Run("scene", SCENE_A, "test")
    assert await engine.applier.apply(plan, run) == []
    assert house.group("Zone One") == HOUSE_FOLLOWERS
    assert not any(step.startswith("Could not confirm") for step in run.steps)


async def test_a_leader_that_never_answers_leaves_the_rooms_out(
    engine: Engine, house: FakeHouse
) -> None:
    reads = await engine.reader.read(engine.group_rooms("house"))
    plan = plan_group(reads["Zone One"], reads, engine.directory.is_known)
    house.player("Zone One").failed_sync_reads = 1000
    run = Run("scene", SCENE_A, "test")
    assert sorted(await engine.applier.apply(plan, run)) == sorted(HOUSE_FOLLOWERS)
    assert any(step.startswith("Could not confirm") for step in run.steps)


async def test_a_room_that_stays_down_does_not_rescan_every_read(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    house.player("Zone Four").down = True
    scans = engine.directory.scans
    await engine.reader.read(["Zone One", "Zone Four"])
    await engine.reader.read(["Zone One", "Zone Four"])
    assert engine.directory.scans == scans


async def test_two_reads_share_one_scan(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    scans: list[float] = []
    real_scan = engine.directory._scanner

    def counted_scan(timeout: float) -> list[Endpoint]:
        scans.append(timeout)
        return real_scan(timeout)

    monkeypatch.setattr(engine.directory, "_scanner", counted_scan)
    engine.directory._scanned_at = None
    house.player("Zone Four").down = True
    await asyncio.gather(
        engine.reader.read(["Zone Four"]),
        engine.reader.read(["Zone Four"]),
    )
    assert len(scans) == 1


async def test_a_reuse_waits_for_the_scan_already_running(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    house.player("Zone Six").down = True
    await engine.directory.scan()
    started = threading.Event()
    release = threading.Event()
    real_scan = engine.directory._scanner

    def slow_scan(timeout: float) -> list[Endpoint]:
        started.set()
        assert release.wait(2)
        house.player("Zone Six").down = False
        return real_scan(timeout)

    monkeypatch.setattr(engine.directory, "_scanner", slow_scan)
    forced = asyncio.create_task(engine.directory.scan())
    assert await asyncio.to_thread(started.wait, 2)
    reuse = asyncio.create_task(engine.directory.scan(reuse_recent=True))
    await asyncio.sleep(0.05)
    assert not reuse.done()
    release.set()
    await forced
    rooms = {room.name: room for room in await reuse}
    assert rooms["Zone Six"].missing is False


async def test_overlapping_groups_read_a_shared_room_once(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    config = (
        "groups:\n"
        "  house:\n    rooms: [Zone One, Zone Two]\n"
        "  second:\n    rooms: [Zone Two, Zone Three]\n"
    )
    built = make_engine(house, config)
    await built.directory.scan()
    house.calls.clear()
    await asyncio.gather(group_report(built, "house"), group_report(built, "second"))
    zone_two = Endpoint("192.168.1.11", 11000)
    statuses = [
        call for call in house.calls if call.path == "/Status" and call.endpoint == zone_two
    ]
    assert len(statuses) == 1


async def test_a_library_read_does_not_hold_the_group_lock(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = engine.catalog.search
    was_locked: list[bool] = []

    async def search(*args: Any, **kwargs: Any) -> Source | None:
        was_locked.append(engine._locks["house"].locked())
        return await original(*args, **kwargs)

    monkeypatch.setattr(engine.catalog, "search", search)
    assert (await engine.play_scene(SCENE_A)).ok
    assert was_locked == [False]


async def test_two_leaders_are_tried_and_no_more(engine: Engine, house: FakeHouse) -> None:
    for player in house.players.values():
        player.plays = False
    with pytest.raises(RunFailure, match="did not start playing"):
        await engine.play_scene(SCENE_A)
    assert [name for name, _, _ in house.commands("/Add")] == ["Zone One", "Zone Two"]


async def test_stop_first_always_stops_every_room(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(
        house, CONFIG.replace("name: Playlist A", "name: Playlist A\n    stop_first: always")
    )
    await built.directory.scan()
    house.player("Zone Four").state = "play"
    await built.play_scene(SCENE_A)
    assert {name for name, _, _ in house.commands("/Stop")} == {
        "Zone One",
        "Zone Two",
        "Zone Three",
        "Zone Four",
    }


async def test_stop_first_leaves_music_outside_the_scene_alone(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    """A Stop sent to a follower stops its whole group."""
    built = make_engine(
        house, CONFIG.replace("name: Playlist A", "name: Playlist A\n    stop_first: always")
    )
    await built.directory.scan()
    house.join("Zone Six", "Zone Four")
    house.player("Zone Six").state = "play"
    await built.play_scene(SCENE_A)
    assert house.player("Zone Six").state == "play"
    assert "Zone Four" in house.group("Zone One")


async def test_an_unplugged_room_does_not_hold_up_a_tap(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The last scan did not find it, so nothing waits for another scan or a second read."""
    house.player("Zone Four").down = True
    await engine.directory.scan()
    release = threading.Event()
    monkeypatch.setattr(engine.directory, "_scanner", lambda _t: [] if release.wait(5) else None)
    try:
        run = await asyncio.wait_for(engine.play_scene(SCENE_A), 3)
        assert run.ok and run.down == ["Zone Four"]
    finally:
        release.set()
        await engine.directory.aclose()


async def test_a_page_never_waits_for_a_scan(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    house.player("Zone Four").down = True
    release = threading.Event()
    monkeypatch.setattr(engine.directory, "_scanner", lambda _t: [] if release.wait(5) else None)
    try:
        report = await asyncio.wait_for(group_report(engine, "house"), 3)
        assert report.down == ["Zone Four"]
    finally:
        release.set()
        await engine.directory.aclose()


async def test_a_stream_link_is_logged_without_its_token(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").stream_url = "https://user:pw@example.com/live?token=test-token"
    with caplog.at_level(logging.DEBUG, logger="app.play.house"):
        await group_report(engine, "house")
    links = {str(r["stream_url"]) for r in _logged(caplog, "room_state")}
    assert links == {"", "https://example.com/live"}


async def test_a_long_stream_link_is_logged_in_part(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    house.player("Zone One").stream_url = "https://example.com/" + "x" * 5000
    with caplog.at_level(logging.DEBUG, logger="app.play.house"):
        await group_report(engine, "house")
    longest = max(len(str(r["stream_url"])) for r in _logged(caplog, "room_state"))
    assert longest == MAX_TEXT_LENGTH


async def test_a_cancelled_reader_does_not_cancel_the_read_it_shares(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tap that runs out of time must not break a page that waits for the same room."""
    started, answer = asyncio.Event(), asyncio.Event()
    real = engine.reader._fetch

    async def slow(name: str) -> RoomRead:
        started.set()
        await answer.wait()
        return await real(name)

    monkeypatch.setattr(engine.reader, "_fetch", slow)
    tap = asyncio.create_task(engine.reader.read(["Zone One"]))
    await started.wait()
    page = asyncio.create_task(engine.reader.read(["Zone One"], is_page_read=True))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    tap.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tap
    answer.set()
    reads = await asyncio.wait_for(page, timeout=5)
    assert reads["Zone One"].answered
    assert engine.reader._pending == {}


async def test_a_house_that_moved_while_it_was_off_plays_on_the_first_tap(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A power cut: a scan finds nobody, then all players come back at new addresses."""
    monkeypatch.setattr(directory_module, "_RECENT_SCAN_SECONDS", 60.0)
    for player in house.players.values():
        player.down = True
    await engine.directory.scan()
    moved = {}
    for player in house.players.values():
        player.down = False
        player.endpoint = Endpoint(player.endpoint.ip.replace("192.168.1.", "192.168.1.1"))
        if player.name in {"Zone Three", "Zone Five"}:
            player.endpoint = Endpoint(player.endpoint.ip, 11010)
        moved[player.endpoint] = player
    house.players = moved
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.leader == "Zone One" and run.down == []


async def test_the_only_room_that_does_not_start_is_named_as_the_reason(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    built = make_engine(house, ONE_ROOM)
    await built.directory.scan()
    house.player("Zone One").plays = False
    with pytest.raises(RunFailure) as caught:
        await built.play_scene(SCENE_A)
    assert (caught.value.status, caught.value.message) == (
        502,
        "Playlist A did not start playing.",
    )


async def test_no_command_goes_to_an_address_that_only_a_player_named(
    engine: Engine, house: FakeHouse
) -> None:
    stranger = Endpoint("192.168.1.250", 8080)
    house.player("Zone Two").master = stranger
    house.player("Zone One").followers.append(stranger)
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.left_out == ["Zone Two"]
    assert "Zone Two follows a player that Valence does not know, so it stays there" in run.steps
    with pytest.raises(RunFailure, match="Zone Two did not leave its group"):
        await run_action(engine, STOP_ALL)
    await group_report(engine, "house")
    assert house.strangers == []


async def test_a_new_neighbor_is_looked_for_once(engine: Engine, house: FakeHouse) -> None:
    """A speaker that was just unpacked can already lead a room of this group."""
    new = FakePlayer("Zone Nine", Endpoint("192.168.1.20", 11000))
    house.players[new.endpoint] = new
    house.join("Zone Nine", "Zone Two")
    run = await engine.play_scene(SCENE_A)
    assert run.ok and run.left_out == []
    assert house.player("Zone Nine").followers == []


async def test_a_room_leaves_its_group_before_it_joins_another(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone Six", "Zone Two")
    house.player("Zone Two").leave_lag_reads = 3
    await engine.play_scene(SCENE_A)
    paths = [
        (call.path, call.endpoint == house.player("Zone Two").endpoint)
        for call in house.calls
        if call.path in ("/RemoveSlave", "/AddSlave", "/SyncStatus")
    ]
    removed = paths.index(("/RemoveSlave", False))
    joined = paths.index(("/AddSlave", False))
    assert paths[removed:joined].count(("/SyncStatus", True)) >= 3


async def test_a_leader_whose_status_cannot_be_read_does_not_get_the_link(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It answered a moment ago, and then not when it was asked what it plays."""
    zone_one = house.player("Zone One")
    real = engine.applier.apply

    async def then_silent(*args: Any) -> list[str]:
        left_out = await real(*args)
        zone_one.error_status["/Status"] = 500
        return left_out

    monkeypatch.setattr(engine.applier, "apply", then_silent)
    with pytest.raises(RunFailure):
        await engine.play_scene(SCENE_A)
    assert "Zone One" not in {name for name, _, _ in house.commands("/Add")}


async def test_a_stop_that_fails_does_not_stop_the_scene(
    make_engine: EngineFactory, house: FakeHouse
) -> None:
    always = CONFIG.replace("name: Playlist A", "name: Playlist A\n    stop_first: always")
    built = make_engine(house, always)
    await built.directory.scan()
    house.player("Zone Four").error_status["/Stop"] = 500
    run = await built.play_scene(SCENE_A)
    assert run.ok and "Stop Zone Four failed: http_status 500" in run.steps


async def test_a_station_that_is_gone_says_where_it_was(engine: Engine, house: FakeHouse) -> None:
    house.browse_pages[FEATURED_KEY] = EMPTY_BROWSE
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_STATION)
    assert caught.value.message == "Station One is no longer in Apple Music radio."


async def test_music_after_the_part_that_was_read_says_so(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(catalog_module, "PAGE_LIMIT", 1)
    with pytest.raises(RunFailure) as caught:
        await engine.play_scene(SCENE_D)
    assert caught.value.message == "Playlist D is not in the part of the list that was read."


async def test_a_room_that_is_slow_to_leave_is_added_anyway(
    engine: Engine, house: FakeHouse
) -> None:
    house.join("Zone Six", "Zone Two")
    house.player("Zone Two").leave_lag_reads = 1000
    run = await engine.play_scene(SCENE_A)
    assert "Zone Two has not left its leader yet" in run.steps
    assert ("Zone One", "/AddSlave") in [(n, p) for n, p, _ in house.commands("/AddSlave")]


async def test_a_room_that_goes_silent_while_it_leaves(engine: Engine, house: FakeHouse) -> None:
    house.join("Zone Six", "Zone Two")
    reads = await engine.reader.read(engine.group_rooms("house"))
    house.player("Zone Two").failed_sync_reads = 2
    run = Run("scene", SCENE_A, "A")
    plan = plan_group(reads["Zone One"], reads, engine.directory.is_known)
    assert await engine.applier.apply(plan, run) == []
    assert house.group("Zone One") == HOUSE_FOLLOWERS


def test_a_room_that_did_not_answer_has_no_address() -> None:
    with pytest.raises(ValueError, match="Zone One has no address"):
        _ = RoomRead("Zone One").address


async def test_a_player_that_is_off_is_asked_last_for_apple_music(
    engine: Engine, house: FakeHouse
) -> None:
    """Each player that is off uses up time, and two could leave none for the others."""
    house.player("Zone One").down = house.player("Zone Two").down = True
    await engine.directory.scan()
    readers = [engine.directory.name_for(ep) for ep in engine.catalog_readers("house")]
    assert readers == ["Zone Three", "Zone Four", "Zone Five", "Zone Six", "Zone One", "Zone Two"]


async def test_the_log_says_what_a_tap_did(
    engine: Engine, house: FakeHouse, caplog: pytest.LogCaptureFixture
) -> None:
    """Activity keeps 25 taps. After that, the log is all there is."""
    house.player("Zone Four").ignored_joins = 5
    with caplog.at_level(logging.INFO, logger="app.play.engine"):
        await engine.play_scene(SCENE_A)
        with pytest.raises(RunFailure):
            await engine.play_scene(SCENE_GONE)
    played, failed = _logged(caplog, "run_done")
    assert (played["outcome"], played["leader"]) == ("ok", "Zone One")
    assert played["detail"] == "Playing Playlist A in Zone One +2"
    assert played["left_out"] == ["Zone Four"]
    assert (failed["outcome"], failed["levelname"]) == ("failed", "WARNING")
    assert failed["detail"] == "Gone is no longer in your library."


async def test_a_failed_repeat_names_the_leader_that_plays(
    engine: Engine, house: FakeHouse
) -> None:
    house.player("Zone One").error_status["/Repeat"] = 500
    with pytest.raises(RunFailure, match="shuffle or repeat did not change"):
        await engine.play_scene(SCENE_A)
    assert engine.runs.recent()[0]["leader"] == "Zone One"


@pytest.mark.parametrize(("missed", "leader"), [(2, "Zone One"), (3, "Zone Two")])
async def test_the_status_before_the_music_is_read_three_times(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, missed: int, leader: str
) -> None:
    zone_one = engine.directory.endpoint_for("Zone One")
    real, asked = engine._status_or_none, 0

    async def unread_at_first(endpoint: Endpoint) -> PlayerStatus | None:
        nonlocal asked
        asked += endpoint == zone_one
        return None if endpoint == zone_one and asked <= missed else await real(endpoint)

    monkeypatch.setattr(engine, "_status_or_none", unread_at_first)
    assert (await engine.play_scene(SCENE_A)).leader == leader


async def test_the_second_try_to_join_gets_half_the_time(
    engine: Engine, house: FakeHouse, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[float] = []
    real = engine.applier._wait_for

    async def note(leader: Endpoint, wanted: set[Endpoint], seconds: float, run: Run) -> Any:
        given.append(seconds)
        return await real(leader, wanted, 0.0, run)

    monkeypatch.setattr(engine.applier, "_wait_for", note)
    house.player("Zone Four").ignored_joins = 5
    await engine.play_scene(SCENE_A)
    assert given == [engine.settings.sync_settle_seconds, engine.settings.sync_settle_seconds / 2]
