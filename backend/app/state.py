# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Runtime state that survives a restart: the known rooms, the added rooms, the taps that
Activity shows, and the form of a link that plays an album.

This is not config. Valence rewrites the file as rooms change and as taps finish, so
nothing in it needs editing by hand. One process owns the file and holds its lock,
because each keeps the whole state in memory and would write over the other. Everything
runs on that process's event loop, so the state needs no lock of its own.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.apple_music.album_link import is_template
from app.bluos.xml import MAX_TEXT_LENGTH
from app.config.models import MAX_LABEL
from app.endpoints import Endpoint, make_endpoint

logger = logging.getLogger(__name__)

_STATE_VERSION = 1
# "Try " plus the longest scene name.
_RUN_NAME_MAX = MAX_LABEL + 4
MAX_STORED_RUNS = 25


class StateInUseError(Exception):
    """Another Valence process holds the state file."""


@contextmanager
def own_state(path: Path) -> Iterator[bool]:
    """Hold the state file's lock. Raises StateInUseError when another process has it.

    Yields False when the lock file could not be opened, for example because the folder
    belongs to another user or the disk is full. Then the owner is not known. The
    lock goes when the process does, so a crash leaves nothing to clean up.
    """
    lock = path.with_name(path.name + ".lock")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as exc:
        logger.warning("state_lock_unavailable", extra={"path": str(lock), "error": str(exc)})
        yield False
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise StateInUseError(str(path)) from exc
        except OSError as exc:
            # Some network disks have no locks. Valence works there, without this check.
            logger.warning("state_lock_unavailable", extra={"path": str(lock), "error": str(exc)})
        yield True
    finally:
        os.close(fd)


class RoomRecord(BaseModel):
    """One player as last seen. Keyed by ``ip:port`` in the state file."""

    name: str = Field(max_length=MAX_TEXT_LENGTH)
    ip: str
    port: int
    model: str = Field(default="", max_length=MAX_TEXT_LENGTH)
    last_seen: str = ""
    missing: bool = False

    @property
    def endpoint(self) -> Endpoint | None:
        return make_endpoint(self.ip, self.port)


class RunRecord(BaseModel):
    """One finished tap. Newest first in the file."""

    kind: Literal["scene", "action", "try"]
    target_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=_RUN_NAME_MAX)
    request_id: str = Field(default="-", max_length=64)
    started_at: str
    ok: bool
    message: str = ""
    leader: str = ""
    steps: list[str] = Field(default_factory=list)
    down: list[str] = Field(default_factory=list)
    left_out: list[str] = Field(default_factory=list)
    duration_ms: int = Field(default=0, ge=0)
    group: str = ""
    source_kind: Literal["", "playlist", "station", "album"] = ""

    @field_validator("started_at")
    @classmethod
    def started_at_is_a_time(cls, value: str) -> str:
        datetime.fromisoformat(value)
        return value


class StateData(BaseModel):
    version: int = _STATE_VERSION
    rooms: dict[str, RoomRecord] = Field(default_factory=dict)
    extra_rooms: dict[str, list[str]] = Field(default_factory=dict)
    runs: list[RunRecord] = Field(default_factory=list)
    # The link that plays an album, without the album. See ``album_link``.
    album_template: str | None = None


class StateStore:
    """Holds ``StateData`` in memory and writes each change to the file, mode 600.

    A write that fails is logged and the state stays in memory, so a tap still works
    when the disk is full. With ``read_only`` nothing is written, for a command that runs
    beside the service.
    """

    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self._path = path
        self._read_only = read_only
        self._data = self._load()

    @property
    def has_rooms(self) -> bool:
        return bool(self._data.rooms)

    def rooms(self) -> list[RoomRecord]:
        return list(self._data.rooms.values())

    def replace_rooms(self, rooms: list[RoomRecord]) -> None:
        self._data.rooms = {f"{room.ip}:{room.port}": room for room in rooms}
        self._save()

    def extra_rooms(self, group: str) -> list[str]:
        return list(self._data.extra_rooms.get(group, []))

    def add_extra_rooms(self, group: str, rooms: list[str]) -> bool:
        """Returns whether the rooms are saved, so that a restart keeps them."""
        self._data.extra_rooms[group] = list(dict.fromkeys(self.extra_rooms(group) + rooms))
        return self._save()

    def remove_extra_rooms(self, group: str, rooms: list[str]) -> None:
        self._data.extra_rooms[group] = [r for r in self.extra_rooms(group) if r not in rooms]
        self._save()

    def clear_extra_rooms(self) -> None:
        self._data.extra_rooms = {}
        self._save()

    def runs(self) -> list[RunRecord]:
        return list(self._data.runs)

    def replace_runs(self, runs: list[RunRecord]) -> None:
        self._data.runs = runs
        self._save()

    @property
    def album_template(self) -> str | None:
        return self._data.album_template

    def save_album_template(self, template: str) -> None:
        self._data.album_template = template
        self._save()

    def _load(self) -> StateData:
        """Each part is read on its own, so one bad part does not empty the others."""
        try:
            raw = self._path.read_bytes()
        except FileNotFoundError:
            return StateData()
        except OSError as exc:
            # The file may be fine and only belong to another user, so it is left alone.
            logger.error("state_unreadable", extra={"path": str(self._path), "error": str(exc)})
            self._read_only = True
            return StateData()
        try:
            parsed = json.loads(raw)
        except ValueError:
            # Not JSON, or not text.
            parsed = None
        if not isinstance(parsed, dict) or _is_newer_version(parsed.get("version")):
            logger.warning("state_unreadable", extra={"path": str(self._path)})
            if not self._read_only:
                _park_unreadable(self._path)
            return StateData()
        template = parsed.get("album_template")
        return StateData(
            rooms=_kept_rooms(parsed.get("rooms", {})),
            extra_rooms=_kept_extra_rooms(parsed.get("extra_rooms", {})),
            runs=_kept_runs(parsed.get("runs", [])),
            album_template=template if is_template(template) else None,
        )

    def _save(self) -> bool:
        if self._read_only:
            return False
        try:
            self._write(self._data.model_dump_json(indent=2))
        except OSError as exc:
            logger.error("state_not_saved", extra={"path": str(self._path), "error": str(exc)})
            return False
        return True

    def _write(self, payload: str) -> None:
        """Other requests wait while this runs. That is one small file for each tap or scan, and
        a write in the background could lose the last change when Valence stops."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # mkstemp makes a file that only this user can read.
        fd, temp = tempfile.mkstemp(dir=self._path.parent, prefix=".state-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                # On disk before the rename, or a power cut can leave an empty file.
                os.fsync(handle.fileno())
            os.replace(temp, self._path)
        except OSError:
            with contextlib.suppress(OSError):
                Path(temp).unlink(missing_ok=True)
            raise


def _is_newer_version(version: object) -> bool:
    """True for a file from a newer Valence, whose parts may mean something else now."""
    return isinstance(version, int) and version > _STATE_VERSION


def _park_unreadable(path: Path) -> None:
    """Keep the bytes. The next save writes a new state file in their place."""
    dest = path.with_name(path.name + ".unreadable")
    number = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.unreadable.{number}")
        number += 1
    try:
        path.replace(dest)
    except OSError:
        logger.warning("state_unreadable", extra={"path": str(path)})


def _kept_rooms(raw: object) -> dict[str, RoomRecord]:
    """Rooms that can be read. One bad room does not drop the rest of the file."""
    if not isinstance(raw, dict):
        logger.warning("rooms_skipped", extra={"skipped": 1})
        return {}
    kept: dict[str, RoomRecord] = {}
    for key, item in raw.items():
        try:
            kept[key] = RoomRecord.model_validate(item)
        except ValidationError:
            logger.warning("rooms_skipped", extra={"skipped": 1})
    return kept


def _kept_extra_rooms(raw: object) -> dict[str, list[str]]:
    """The added rooms per group. A group whose list cannot be read has none."""
    if not isinstance(raw, dict):
        logger.warning("extra_rooms_skipped", extra={"skipped": 1})
        return {}
    kept = {
        group: rooms
        for group, rooms in raw.items()
        if isinstance(rooms, list) and all(isinstance(room, str) for room in rooms)
    }
    if len(kept) < len(raw):
        logger.warning("extra_rooms_skipped", extra={"skipped": len(raw) - len(kept)})
    return kept


def _kept_runs(raw: object) -> list[RunRecord]:
    """The taps that can be read, newest first."""
    if not isinstance(raw, list):
        logger.warning("runs_skipped", extra={"skipped": 1})
        return []
    kept: list[RunRecord] = []
    for item in raw:
        try:
            kept.append(RunRecord.model_validate(item))
        except ValidationError:
            logger.warning("runs_skipped", extra={"skipped": 1})
    return kept[:MAX_STORED_RUNS]
