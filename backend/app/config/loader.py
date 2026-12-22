# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Load and check the config file. Every error names the line it is on."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError
from pydantic_core import ErrorDetails

from app.config.models import AddRoomsAction, RemoveRoomsAction, ValenceConfig
from app.ids import is_valid_id

Location = tuple[str | int, ...]
_MAX_CONFIG_BYTES = 1_048_576
# Text, and the "<<" that merges another mapping in.
_KEY_TAGS = ("tag:yaml.org,2002:str", "tag:yaml.org,2002:merge")
_KEY_RULE = (
    "a group key has only lowercase letters, digits, and hyphens, at most 40, and starts with "
    "a letter or digit"
)


class ConfigError(Exception):
    """The config file cannot be used. ``problems`` holds one line per error."""

    def __init__(self, source: str, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__(f"{source}: " + "; ".join(self.problems))


def load_config(path: Path) -> ValenceConfig:
    try:
        size = path.stat().st_size
        if size > _MAX_CONFIG_BYTES:
            raise ConfigError(str(path), ["the file is larger than 1 MB"])
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(
            str(path), ["the file does not exist. Copy examples/config.example.yaml to start."]
        ) from exc
    except (OSError, UnicodeError) as exc:
        raise ConfigError(str(path), ["the file could not be read"]) from exc
    return parse_config(text, str(path))


def parse_config(text: str, source: str = "config") -> ValenceConfig:
    try:
        lines = _LineFinder(yaml.compose(text, Loader=yaml.SafeLoader))
        # Before the values are built, which fails on such a key with less to say.
        unusable = list(lines.key_problems())
        if unusable:
            raise ConfigError(source, unusable)
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(source, [f"not valid YAML: {exc}"]) from exc
    try:
        config = ValenceConfig.model_validate(data or {})
    except ValidationError as exc:
        problems = [
            lines.describe(
                tuple(part for part in error["loc"] if part != "[key]"),
                _message(error),
            )
            for error in exc.errors()
        ]
        raise ConfigError(source, problems) from exc
    problems = [lines.describe(loc, message) for loc, message in cross_check(config)]
    if problems:
        raise ConfigError(source, problems)
    return config


def _message(error: ErrorDetails) -> str:
    if error["loc"][-1:] == ("[key]",):
        return _KEY_RULE
    if error["type"] == "string_type" and isinstance(error["input"], int | float | date):
        return f"YAML does not read '{error['input']}' as text. Quote it."
    return error["msg"]


def cross_check(config: ValenceConfig) -> Iterator[tuple[Location, str]]:
    """Checks that span sections: ids, and references to groups and rooms."""
    seen: dict[str, str] = {}
    for section, ids in (("scenes", config.scenes), ("actions", config.actions)):
        for item_id in ids:
            if not is_valid_id(item_id):
                yield (section, item_id), f"'{item_id}' is not a valid id. Run `valence new-id`."
            elif item_id in seen:
                yield (section, item_id), f"id '{item_id}' is also used in {seen[item_id]}"
            seen[item_id] = section
    for group_key, group in config.groups.items():
        for leader in group.leaders:
            if leader not in group.rooms:
                yield (("groups", group_key, "leaders"), f"leader '{leader}' is not in rooms")
    for scene_id, scene in config.scenes.items():
        if scene.group not in config.groups:
            yield ("scenes", scene_id, "group"), f"group '{scene.group}' does not exist"
    for action_id, action in config.actions.items():
        if isinstance(action, AddRoomsAction | RemoveRoomsAction):
            yield from _check_room_action(config, action_id, action)


def _check_room_action(
    config: ValenceConfig, action_id: str, action: AddRoomsAction | RemoveRoomsAction
) -> Iterator[tuple[Location, str]]:
    group = config.groups.get(action.group)
    if group is None:
        yield ("actions", action_id, "group"), f"group '{action.group}' does not exist"
        return
    for room in action.rooms:
        if room in group.rooms:
            yield (
                ("actions", action_id, "rooms"),
                f"'{room}' is already in group '{action.group}'",
            )


class _LineFinder:
    """Maps a location such as ``("scenes", "k7m2q9xw", "group")`` to its line in the file."""

    def __init__(self, root: yaml.Node | None) -> None:
        self._root = root

    def describe(self, loc: Location, message: str) -> str:
        where = ".".join(str(part) for part in loc) or "top level"
        line = self.line(loc)
        return f"line {line}, {where}: {message}" if line else f"{where}: {message}"

    def line(self, loc: Location) -> int | None:
        node = self._root
        found = node.start_mark.line + 1 if node is not None else None
        for part in loc:
            step = _child(node, part)
            if step is None:
                break
            node, found = step
        return found

    def key_problems(self) -> Iterator[str]:
        """Keys that appear twice, and keys that YAML does not read as text."""
        stack = [self._root] if self._root is not None else []
        # An anchor can point back at a node that holds it.
        visited: set[int] = set()
        while stack:
            node = stack.pop()
            if id(node) in visited:
                continue
            visited.add(id(node))
            if isinstance(node, yaml.MappingNode):
                seen: set[str] = set()
                for key, value in node.value:
                    line = key.start_mark.line + 1
                    if not isinstance(key, yaml.ScalarNode):
                        yield f"line {line}: a key must be text"
                        continue
                    if key.tag not in _KEY_TAGS:
                        yield f"line {line}: YAML does not read '{key.value}' as text. Quote it."
                    if key.value in seen:
                        yield f"line {line}: '{key.value}' appears twice"
                    seen.add(key.value)
                    stack.append(value)
            elif isinstance(node, yaml.SequenceNode):
                stack.extend(node.value)


def _child(node: yaml.Node | None, part: str | int) -> tuple[yaml.Node, int] | None:
    """The child node and the 1-based line of its key (or of the item, in a list)."""
    if isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if key.value == str(part):
                found: yaml.Node = value
                return found, key.start_mark.line + 1
    if isinstance(node, yaml.SequenceNode) and isinstance(part, int) and part < len(node.value):
        child: yaml.Node = node.value[part]
        return child, child.start_mark.line + 1
    return None
