# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The remembered form of a link that plays an album."""

from __future__ import annotations

import pytest

from app.apple_music.album_link import fill, is_template, template_from

LINK = "/Add?albumid=l.0000001&clear=1&playnow=1&service=AppleMusic"
TEMPLATE = "/Add?albumid={albumid}&clear=1&playnow=1&service=AppleMusic"


def test_a_link_becomes_a_template_and_back() -> None:
    assert template_from(LINK, "l.0000001") == TEMPLATE
    assert fill(TEMPLATE, "l.0000002") == LINK.replace("l.0000001", "l.0000002")
    assert fill(TEMPLATE, "l.0000001") == LINK
    # An id is only ever an id, whatever it holds.
    assert fill("/Add?albumid={albumid}", "l.1&clear=0") == "/Add?albumid=l.1%26clear%3D0"


def test_what_does_not_belong_in_the_link_is_left_out() -> None:
    assert template_from(f"{LINK}&url=http://example.com", "l.0000001") == TEMPLATE


@pytest.mark.parametrize(
    "link",
    [
        "",
        "/Add",
        "/Load?albumid=l.0000001",
        "/Add?albumid=l.0000002",
        "/Add?albumid=l.0000001&albumid=l.0000002",
        "/Add?albumid=l.0000001&service=Other",
        f"/Add?albumid=l.0000001&where={'x' * 2000}",
    ],
)
def test_other_links_are_no_template(link: str) -> None:
    assert template_from(link, "l.0000001") is None


@pytest.mark.parametrize(
    ("saved", "is_trusted"),
    [
        (TEMPLATE, True),
        (LINK, False),
        (f"{TEMPLATE}&url=http://example.com", False),
        ("/Reboot?albumid={albumid}", False),
        (None, False),
        ({"play": TEMPLATE}, False),
    ],
)
def test_a_saved_template_is_checked(saved: object, is_trusted: bool) -> None:
    assert is_template(saved) is is_trusted


def test_a_template_that_cannot_be_filled_plays_nothing() -> None:
    assert fill("/Add?albumid=l.0000001", "l.0000002") is None
