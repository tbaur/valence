# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Pydantic models for the config file. Unknown keys are errors, so typos fail at startup."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

GroupKey = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
MAX_LABEL = 80


def _each_once(rooms: list[str]) -> list[str]:
    if len(set(rooms)) != len(rooms):
        raise ValueError("a room is listed twice")
    return rooms


Rooms = Annotated[list[RoomName], AfterValidator(_each_once)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LABEL)]
SourceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,128}$")]
RepeatMode = Literal["queue", "track", "off"]
StopFirst = Literal["never", "outside-bluos", "always"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class GroupConfig(_Strict):
    """Rooms that play together. ``leaders`` come first in the leader order."""

    rooms: Rooms = Field(min_length=1)
    leaders: Rooms = Field(default_factory=list)

    def leader_order(self, extra_rooms: list[str]) -> list[str]:
        """Leaders, then the other rooms in config order, then the added rooms."""
        order = list(self.leaders)
        order += [room for room in self.rooms if room not in order]
        order += [room for room in extra_rooms if room not in order]
        return order


class SourceRef(_Strict):
    kind: Literal["playlist", "station", "album"]
    id: SourceId


class SceneConfig(_Strict):
    name: Label
    group: GroupKey
    source: SourceRef
    shuffle: bool = True
    repeat: RepeatMode = "queue"
    stop_first: StopFirst = "never"

    @model_validator(mode="before")
    @classmethod
    def album_playback_defaults(cls, value: object) -> object:
        """An omitted album plays in order, once. An explicit value still wins."""
        if not isinstance(value, dict):
            return value
        source = value.get("source")
        kind = source.get("kind") if isinstance(source, dict) else getattr(source, "kind", None)
        if kind != "album":
            return value
        updated = dict(value)
        updated.setdefault("shuffle", False)
        updated.setdefault("repeat", "off")
        return updated

    @field_validator("repeat", mode="before")
    @classmethod
    def yaml_off_is_off(cls, value: object) -> object:
        # YAML 1.1 reads a bare `off` as false.
        return "off" if value is False else value


class StopAllAction(_Strict):
    name: Label
    do: Literal["stop-all"]


class BreakAllAction(_Strict):
    name: Label
    do: Literal["break-all"]


class AddRoomsAction(_Strict):
    name: Label
    do: Literal["add-rooms"]
    group: GroupKey
    rooms: Rooms = Field(min_length=1)


class RemoveRoomsAction(_Strict):
    name: Label
    do: Literal["remove-rooms"]
    group: GroupKey
    rooms: Rooms = Field(min_length=1)


Action = Annotated[
    StopAllAction | BreakAllAction | AddRoomsAction | RemoveRoomsAction,
    Field(discriminator="do"),
]


class ValenceConfig(_Strict):
    groups: dict[GroupKey, GroupConfig] = Field(default_factory=dict)
    scenes: dict[str, SceneConfig] = Field(default_factory=dict)
    actions: dict[str, Action] = Field(default_factory=dict)

    @field_validator("groups", "scenes", "actions", mode="before")
    @classmethod
    def nothing_is_empty(cls, value: object) -> object:
        """A section with no entries yet, such as a bare ``scenes:`` line."""
        return {} if value is None else value

    def room_names(self) -> set[str]:
        """Every room that a group or an action names."""
        names = {room for group in self.groups.values() for room in group.rooms}
        for action in self.actions.values():
            if isinstance(action, AddRoomsAction | RemoveRoomsAction):
                names.update(action.rooms)
        return names
