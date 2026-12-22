# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

from pathlib import Path

import pytest

from app.config.loader import ConfigError, load_config, parse_config
from app.config.models import AddRoomsAction, StopAllAction
from tests.fakes import CONFIG

ROOT = Path(__file__).resolve().parents[2]
GROUP = """
groups:
  house:
    leaders: [Zone One]
    rooms: [Zone One, Zone Two]
"""


def problems(text: str) -> list[str]:
    with pytest.raises(ConfigError) as caught:
        parse_config(text)
    return caught.value.problems


def test_full_config_loads() -> None:
    config = parse_config(CONFIG)
    assert list(config.groups) == ["house"]
    assert isinstance(config.actions["s2t3p4q5"], StopAllAction)
    assert isinstance(config.actions["a2d3z4f5"], AddRoomsAction)
    scene = config.scenes["h4v8yg2a"]
    assert (scene.shuffle, scene.repeat, scene.stop_first) == (False, "off", "never")
    assert config.scenes["k7m2q9xw"].shuffle is True
    album = config.scenes["a3b4c5d6"]
    assert (album.source.kind, album.shuffle, album.repeat) == ("album", False, "off")


def test_leader_order_puts_leaders_first_then_rooms_then_extras() -> None:
    group = parse_config(CONFIG).groups["house"]
    assert group.leader_order(["Zone Five"]) == [
        "Zone One",
        "Zone Two",
        "Zone Three",
        "Zone Four",
        "Zone Five",
    ]


def test_unknown_key_names_its_line() -> None:
    found = problems(GROUP + "    colour: blue\n")
    assert found and found[0].startswith("line 6, groups.house.colour")


def test_bad_id_and_missing_group() -> None:
    text = (
        GROUP
        + """
scenes:
  Not-An-Id:
    name: Scene One
    group: upstairs
    source: { kind: playlist, id: p.AAAAAAAAAA1 }
"""
    )
    found = problems(text)
    assert any("line 8" in p and "not a valid id" in p for p in found)
    assert any("line 10" in p and "group 'upstairs' does not exist" in p for p in found)


def test_same_id_in_scenes_and_actions() -> None:
    text = (
        GROUP
        + """
scenes:
  k7m2q9xw: { name: A, group: house, source: { kind: playlist, id: p.A } }
actions:
  k7m2q9xw: { name: Stop all, do: stop-all }
"""
    )
    assert any("also used in scenes" in p for p in problems(text))


def test_duplicate_yaml_key_is_an_error() -> None:
    text = (
        GROUP
        + """
scenes:
  k7m2q9xw: { name: A, group: house, source: { kind: playlist, id: p.A } }
  k7m2q9xw: { name: B, group: house, source: { kind: playlist, id: p.B } }
"""
    )
    assert problems(text) == ["line 9: 'k7m2q9xw' appears twice"]


def test_leader_must_be_a_room_and_rooms_unique() -> None:
    assert any(
        "leader 'Zone Nine' is not in rooms" in p
        for p in problems("groups:\n  house:\n    leaders: [Zone Nine]\n    rooms: [Zone One]\n")
    )
    assert any(
        "listed twice" in p
        for p in problems("groups:\n  house:\n    rooms: [Zone One, Zone One]\n")
    )


def test_unknown_action_kind() -> None:
    found = problems(GROUP + "actions:\n  s2t3p4q5: { name: Dance, do: dance }\n")
    assert len(found) == 1
    assert found[0].startswith("line 7, actions.s2t3p4q5:")


def test_room_action_reference_checks() -> None:
    text = (
        GROUP
        + """
actions:
  a2d3z4f5: { name: Add, do: add-rooms, group: house, rooms: [Zone One] }
  r2m3v4z5: { name: Remove, do: remove-rooms, group: attic, rooms: [Zone Five] }
"""
    )
    found = problems(text)
    assert any("'Zone One' is already in group 'house'" in p for p in found)
    assert any("group 'attic' does not exist" in p for p in found)


def test_bad_yaml_and_missing_file(tmp_path: Path) -> None:
    assert problems("groups: [")[0].startswith("not valid YAML")
    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path / "missing.yaml")
    assert caught.value.problems == [
        "the file does not exist. Copy examples/config.example.yaml to start."
    ]


def test_an_explicit_album_shuffle_wins() -> None:
    text = (
        GROUP
        + """
scenes:
  a3b4c5d6:
    name: Album One
    group: house
    source: { kind: album, id: l.0000001 }
    shuffle: true
    repeat: track
"""
    )
    scene = parse_config(text).scenes["a3b4c5d6"]
    assert (scene.shuffle, scene.repeat) == (True, "track")


def test_example_config_is_valid() -> None:
    example = Path(__file__).parents[2] / "examples" / "config.example.yaml"
    config = load_config(example)
    assert config.scenes["h2iy4pmp"].repeat == "off"
    album = config.scenes["n4p6r8t2"]
    assert (album.source.kind, album.source.id, album.shuffle, album.repeat) == (
        "album",
        "l.0000001",
        False,
        "off",
    )


def test_empty_config_is_valid() -> None:
    assert parse_config("").groups == {}


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            GROUP + "scenes:\n  23456789: { name: A, group: house }\n",
            "YAML does not read '23456789' as text. Quote it.",
        ),
        (
            "groups:\n  on: { rooms: [Zone One] }\n",
            "line 2: YAML does not read 'on' as text. Quote it.",
        ),
        ("groups:\n  ? [a, b]\n  : { rooms: [Zone One] }\n", "line 2: a key must be text"),
        (
            "groups:\n  Second: { rooms: [Zone One] }\n",
            "line 2, groups.Second: a group key has only lowercase letters, digits, and hyphens, "
            "at most 40, and starts with a letter or digit",
        ),
        (
            "groups:\n  -house: { rooms: [Zone One] }\n",
            "at most 40, and starts with a letter or digit",
        ),
    ],
)
def test_a_key_that_cannot_be_used_says_why(text: str, problem: str) -> None:
    assert problems(text)[0].endswith(problem)


def test_an_anchor_that_holds_itself_is_an_error_and_not_a_hang() -> None:
    assert problems("groups: &all\n  house: *all\n")


def test_a_merged_mapping_still_works() -> None:
    text = (
        "groups:\n"
        "  house: &rooms\n    rooms: [Zone One, Zone Two]\n"
        "  evening:\n    <<: *rooms\n    leaders: [Zone Two]\n"
    )
    config = parse_config(text)
    assert config.groups["evening"].rooms == ["Zone One", "Zone Two"]


def test_room_names_come_from_groups_and_actions() -> None:
    config = parse_config((ROOT / "examples/config.example.yaml").read_text())
    assert config.room_names() == {f"Zone {n}" for n in ("One", "Two", "Three", "Four", "Five")}


def test_the_first_config_from_the_readme_is_valid() -> None:
    """The README says to take the example and remove its scenes, which leaves a bare line."""
    example = (ROOT / "examples/config.example.yaml").read_text()
    start, end = example.index("scenes:\n") + len("scenes:\n"), example.index("actions:")
    config = parse_config(example[:start] + "\n" + example[end:])
    assert config.scenes == {} and config.actions and config.groups
    assert parse_config("groups:\nscenes:\nactions:\n") == parse_config("")


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("groups:\n  house: { rooms: [101] }\n", "101"),
        (
            GROUP + "scenes:\n  k7m2q9xw:\n    name: 1999\n    group: house\n"
            "    source: { kind: playlist, id: p.A }\n",
            "1999",
        ),
        (
            GROUP + "scenes:\n  k7m2q9xw:\n    name: A\n    group: house\n"
            "    source: { kind: station, id: 1000000001 }\n",
            "1000000001",
        ),
    ],
)
def test_a_value_that_looks_like_a_number_says_to_quote_it(text: str, value: str) -> None:
    assert problems(text)[0].endswith(f"YAML does not read '{value}' as text. Quote it.")


def test_a_scene_that_is_no_mapping_names_its_line() -> None:
    [problem] = problems(GROUP + "scenes:\n  k7m2q9xw: 5\n")
    assert problem.startswith("line 7, scenes.k7m2q9xw")


@pytest.mark.parametrize("do", ["add-rooms", "remove-rooms"])
def test_an_action_names_a_room_once(do: str) -> None:
    text = (
        f"{GROUP}actions:\n"
        f"  gxr2rnxn: {{ name: A, do: {do}, group: house, rooms: [Zone Five, Zone Five] }}\n"
    )
    assert problems(text)[0].endswith("a room is listed twice")
