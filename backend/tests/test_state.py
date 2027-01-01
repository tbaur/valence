# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import fcntl
import json
import os
import stat
from pathlib import Path

import pytest

from app.play.runs import Run, RunLog
from app.state import MAX_STORED_RUNS, RoomRecord, StateInUseError, StateStore, own_state


def test_state_survives_a_restart_and_is_private(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.replace_rooms([RoomRecord(name="Zone One", ip="192.168.1.10", port=11000)])
    store.add_extra_rooms("house", ["Zone Five", "Zone Five", "Zone Six"])
    reopened = StateStore(path)
    assert [room.name for room in reopened.rooms()] == ["Zone One"]
    assert reopened.extra_rooms("house") == ["Zone Five", "Zone Six"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    reopened.remove_extra_rooms("house", ["Zone Five"])
    assert reopened.extra_rooms("house") == ["Zone Six"]
    reopened.clear_extra_rooms()
    assert reopened.extra_rooms("house") == []


def test_a_tap_time_includes_milliseconds() -> None:
    started = Run("scene", "k7m2q9xw", "Winter").started_at
    assert len(started) > len("2026-01-01T00:00:00+00:00")
    assert started[19] == "."


def test_runs_keep_the_newest_across_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.replace_rooms([RoomRecord(name="Zone One", ip="192.168.1.10", port=11000)])
    log = RunLog(store)
    for index in range(MAX_STORED_RUNS + 1):
        run = Run("scene", "k7m2q9xw", f"Scene {index}")
        run.finish(True, "Playing")
        log.add(run)
    assert MAX_STORED_RUNS == 25
    assert len(log.recent()) == MAX_STORED_RUNS
    assert log.recent()[0]["name"] == f"Scene {MAX_STORED_RUNS}"
    assert log.recent()[-1]["name"] == "Scene 1"
    store.replace_rooms([RoomRecord(name="Zone One", ip="192.168.1.10", port=11000)])
    reopened = RunLog(StateStore(path))
    assert [item["name"] for item in reopened.recent()] == [item["name"] for item in log.recent()]
    assert [room.name for room in StateStore(path).rooms()] == ["Zone One"]


def test_a_room_with_a_name_that_is_too_long_is_dropped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file from before the limit can hold one, and every tap would write it again."""
    path = tmp_path / "state.json"
    good = {"name": "Zone One", "ip": "192.168.1.10", "port": 11000}
    bad = {"name": "x" * 5000, "ip": "192.168.1.11", "port": 11000}
    saved = {"rooms": {"192.168.1.10:11000": good, "192.168.1.11:11000": bad}}
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert [room.name for room in StateStore(path).rooms()] == ["Zone One"]
    assert caplog.messages == ["rooms_skipped"]


def test_a_part_that_cannot_be_read_does_not_drop_the_others(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "state.json"
    whole = {
        "rooms": {"192.168.1.10:11000": {"name": "Zone One", "ip": "192.168.1.10", "port": 11000}},
        "extra_rooms": {"house": ["Zone Five"]},
        "runs": [json.loads(Run("action", "s2t3p4q5", "Stop all").to_record().model_dump_json())],
        "album_template": "/Add?albumid={albumid}&service=AppleMusic",
    }

    def parts(saved: dict[str, object]) -> list[bool]:
        path.write_text(json.dumps(saved), encoding="utf-8")
        store = StateStore(path)
        return [
            bool(part)
            for part in (
                store.rooms(),
                store.extra_rooms("house"),
                store.runs(),
                store.album_template,
            )
        ]

    assert parts(whole) == [True] * 4 and caplog.messages == []
    for number, name in enumerate(whole):
        expected = [index != number for index in range(4)]
        assert parts({**whole, name: 5}) == expected, name
    assert set(caplog.messages) == {"rooms_skipped", "extra_rooms_skipped", "runs_skipped"}


def test_a_file_without_runs_keeps_the_rooms(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "rooms": {
                    "192.168.1.10:11000": {"name": "Zone One", "ip": "192.168.1.10", "port": 11000}
                },
                "extra_rooms": {"house": ["Zone Five"]},
            }
        )
    )
    store = StateStore(path)
    assert [room.name for room in store.rooms()] == ["Zone One"]
    assert store.extra_rooms("house") == ["Zone Five"]
    assert store.runs() == []


def test_a_tap_that_cannot_be_read_is_left_out(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.replace_rooms([RoomRecord(name="Zone One", ip="192.168.1.10", port=11000)])
    run = Run("action", "s2t3p4q5", "Stop all")
    run.finish(True, "Stopped")
    RunLog(store).add(run)
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["runs"].append({"kind": "nope"})
    path.write_text(json.dumps(saved), encoding="utf-8")
    reopened = StateStore(path)
    assert [room.name for room in reopened.rooms()] == ["Zone One"]
    assert [record.name for record in reopened.runs()] == ["Stop all"]


def test_unreadable_json_is_kept_beside_the_file(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{not json", encoding="utf-8")
    assert StateStore(path).rooms() == []
    assert not path.exists()
    aside = list(tmp_path.glob("state.json.unreadable*"))
    assert [item.read_text(encoding="utf-8") for item in aside] == ["{not json"]


def test_one_bad_room_does_not_drop_the_taps(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    run = Run("scene", "k7m2q9xw", "Winter")
    run.finish(True, "Playing")
    RunLog(store).add(run)
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["rooms"]["bad"] = {"name": ""}
    path.write_text(json.dumps(saved), encoding="utf-8")
    reopened = StateStore(path)
    assert [record.name for record in reopened.runs()] == ["Winter"]


def test_bad_extra_rooms_do_not_drop_the_rest_of_the_file(tmp_path: Path) -> None:
    """The room cache is what lets a tap start without a scan, so one bad part must not empty it."""
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.replace_rooms([RoomRecord(name="Zone One", ip="192.168.1.10", port=11000)])
    store.add_extra_rooms("house", ["Zone Five"])
    saved = json.loads(path.read_text(encoding="utf-8"))

    saved["extra_rooms"] = {"house": ["Zone Five"], "second": "Zone Six", "third": [1]}
    saved["version"] = "one"
    path.write_text(json.dumps(saved), encoding="utf-8")
    again = StateStore(path)
    assert [room.name for room in again.rooms()] == ["Zone One"]
    assert again.extra_rooms("house") == ["Zone Five"]

    saved["extra_rooms"] = ["Zone Five"]
    path.write_text(json.dumps(saved), encoding="utf-8")
    again = StateStore(path)
    assert [room.name for room in again.rooms()] == ["Zone One"]
    assert again.extra_rooms("house") == []


def test_a_file_that_is_not_text_is_kept_beside_the_state(tmp_path: Path) -> None:
    """A half-written disk block must not stop the service from starting."""
    path = tmp_path / "state.json"
    path.write_bytes(b'{"rooms": "\xff\xfe"}')
    assert StateStore(path).rooms() == []
    aside = list(tmp_path.glob("state.json.unreadable*"))
    assert [file.read_bytes() for file in aside] == [b'{"rooms": "\xff\xfe"}']


def test_unreadable_state_starts_empty(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{not json")
    assert StateStore(path).rooms() == []
    assert not StateStore(tmp_path / "absent.json").has_rooms


def full_disk(*_args: object, **_kwargs: object) -> None:
    raise OSError("No space left on device")


def test_a_full_disk_keeps_the_state_in_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = StateStore(tmp_path / "state.json")
    assert store.add_extra_rooms("house", ["Zone Five"]) is True
    monkeypatch.setattr(os, "replace", full_disk)
    assert store.add_extra_rooms("house", ["Zone Six"]) is False
    assert store.extra_rooms("house") == ["Zone Five", "Zone Six"]
    assert "state_not_saved" in caplog.messages
    # The file that could not take its place is not left behind.
    assert [file.name for file in tmp_path.iterdir()] == ["state.json"]
    assert StateStore(tmp_path / "state.json").extra_rooms("house") == ["Zone Five"]


def test_the_state_is_on_disk_before_it_replaces_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    real_sync, real_replace = os.fsync, os.replace

    def fsync(fd: int) -> None:
        order.append("sync")
        real_sync(fd)

    def replace(source: str, target: Path) -> None:
        order.append("replace")
        real_replace(source, target)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    StateStore(tmp_path / "state.json").add_extra_rooms("house", ["Zone Five"])
    assert order == ["sync", "replace"]


def test_a_command_beside_the_service_writes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    StateStore(path).add_extra_rooms("house", ["Zone Five"])
    before = path.read_bytes()
    reader = StateStore(path, read_only=True)
    assert reader.extra_rooms("house") == ["Zone Five"]
    assert reader.add_extra_rooms("house", ["Zone Six"]) is False
    assert path.read_bytes() == before
    path.write_text("broken")
    StateStore(path, read_only=True)
    assert [file.name for file in tmp_path.iterdir()] == ["state.json"]


@pytest.mark.parametrize(("version", "is_kept"), [(1, True), (None, True), (2, False), ("x", True)])
def test_a_file_from_a_newer_version_is_set_aside(
    tmp_path: Path, version: object, is_kept: bool
) -> None:
    path = tmp_path / "state.json"
    data = {"version": version, "extra_rooms": {"house": ["Zone Five"]}}
    path.write_text(json.dumps(data))
    assert StateStore(path).extra_rooms("house") == (["Zone Five"] if is_kept else [])
    assert (tmp_path / "state.json.unreadable").exists() is not is_kept


def test_only_one_process_owns_the_state(tmp_path: Path) -> None:
    path = tmp_path / "new" / "state.json"
    with own_state(path):
        # A second descriptor stands for a second process: the lock belongs to the open file.
        with pytest.raises(StateInUseError), own_state(path):
            pass
        assert (path.parent / "state.json.lock").stat().st_mode & 0o777 == 0o600
    with own_state(path):
        pass


def test_a_disk_without_locks_still_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def unsupported(_fd: int, _operation: int) -> None:
        raise OSError("not supported")

    monkeypatch.setattr(fcntl, "flock", unsupported)
    with own_state(tmp_path / "state.json"):
        pass
    assert "state_lock_unavailable" in caplog.messages


def test_a_folder_that_cannot_be_written_does_not_stop_the_music(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    folder = tmp_path / "locked"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        with own_state(folder / "state.json") as is_owner:
            assert is_owner is False
        with own_state(folder / "new" / "state.json") as is_owner:
            assert is_owner is False
    finally:
        folder.chmod(0o700)
    assert "state_lock_unavailable" in caplog.messages
    with own_state(tmp_path / "state.json") as is_owner:
        assert is_owner is True


def test_a_state_file_that_cannot_be_read_is_left_alone(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """It may belong to another user, and be fine."""
    path = tmp_path / "state.json"
    StateStore(path).add_extra_rooms("house", ["Zone Five"])
    path.chmod(0o000)
    store = StateStore(path)
    assert store.extra_rooms("house") == []
    store.add_extra_rooms("house", ["Zone Six"])
    path.chmod(0o600)
    assert "state_unreadable" in caplog.messages
    assert StateStore(path).extra_rooms("house") == ["Zone Five"]


def test_each_unreadable_file_is_kept(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    for text in ("one", "two", "three"):
        path.write_text(text, encoding="utf-8")
        StateStore(path)
    kept = {item.name: item.read_text() for item in tmp_path.iterdir()}
    assert kept == {
        "state.json.unreadable": "one",
        "state.json.unreadable.1": "two",
        "state.json.unreadable.2": "three",
    }


def test_an_unreadable_file_that_cannot_be_moved_does_not_stop_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.json"
    path.write_text("broken", encoding="utf-8")
    monkeypatch.setattr(Path, "replace", full_disk)
    assert StateStore(path).rooms() == []
