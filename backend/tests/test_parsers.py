# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from app.bluos.models import parse_status, parse_sync_status
from app.bluos.xml import MAX_TEXT_LENGTH, XmlLimits, parse_xml
from app.endpoints import Endpoint, is_player_ip, parse_endpoint
from app.ids import ID_ALPHABET, is_valid_id, new_id
from tests.fakes import FIXTURES

LIMITS = XmlLimits(max_size=100_000, max_depth=10, max_elements=500)


def load(name: str) -> ET.Element:
    root = parse_xml((FIXTURES / name).read_bytes(), LIMITS)
    assert root is not None
    return root


def test_leader_lists_followers_with_ports() -> None:
    sync = parse_sync_status(load("sync_leader.xml"), Endpoint("192.168.1.10"))
    assert sync is not None
    assert sync.name == "Zone One"
    assert sync.master is None
    assert sync.leads
    assert sync.followers == (Endpoint("192.168.1.10", 11010), Endpoint("192.168.1.11", 11000))
    assert not sync.fixed_group


def test_follower_names_its_master() -> None:
    sync = parse_sync_status(load("sync_follower.xml"), Endpoint("192.168.1.10", 11010))
    assert sync is not None
    assert sync.endpoint == Endpoint("192.168.1.10", 11010)
    assert sync.master == Endpoint("192.168.1.10", 11000)
    assert not sync.leads


@pytest.mark.parametrize("attribute", ["zone", "zoneMaster", "zoneSlave"])
def test_fixed_group_attribute_is_seen(attribute: str) -> None:
    root = ET.fromstring(f'<SyncStatus id="192.168.1.10:11000" name="Zone One" {attribute}="A"/>')
    sync = parse_sync_status(root, Endpoint("192.168.1.10"))
    assert sync is not None and sync.fixed_group


def test_follower_outside_the_lan_is_ignored() -> None:
    root = ET.fromstring(
        '<SyncStatus name="Zone One"><slave id="8.8.8.8" port="11000"/></SyncStatus>'
    )
    sync = parse_sync_status(root, Endpoint("192.168.1.10"))
    assert sync is not None and sync.followers == ()


def test_status_reports_playing() -> None:
    status = parse_status(load("status_playing.xml"))
    assert status is not None
    assert status.is_playing
    assert (status.service, status.service_name) == ("AppleMusic", "Apple Music")
    assert status.queue_id == "26"
    assert not status.is_outside_bluos


def test_outside_sources() -> None:
    for service, stream in (("Airplay", ""), ("Raat", "Raat:play"), ("Capture", "Capture:hw")):
        root = ET.fromstring(
            f"<status><state>play</state><service>{service}</service>"
            f"<streamUrl>{stream}</streamUrl></status>"
        )
        status = parse_status(root)
        assert status is not None and status.is_outside_bluos


def test_wrong_document_is_not_parsed() -> None:
    assert parse_sync_status(ET.fromstring("<status/>"), Endpoint("192.168.1.10")) is None
    assert parse_status(ET.fromstring("<SyncStatus/>")) is None


def test_a_slave_without_a_port_is_skipped() -> None:
    root = ET.fromstring(
        '<SyncStatus id="192.168.1.10:11000" name="Zone One">'
        '<slave id="192.168.1.11" name="Zone Two"/>'
        "</SyncStatus>"
    )
    sync = parse_sync_status(root, Endpoint("192.168.1.10"))
    assert sync is not None and sync.followers == ()


def test_a_doctype_is_refused() -> None:
    declared = b'<!DOCTYPE a [<!ENTITY x "xx">]><a>&x;</a>'
    assert parse_xml(declared, LIMITS) is None


def test_an_encoding_that_expat_cannot_read_is_not_parsed() -> None:
    limits = XmlLimits(max_size=1024, max_depth=5, max_elements=10)
    for encoding in ("bogus", "Shift_JIS"):
        body = f'<?xml version="1.0" encoding="{encoding}"?><error>x</error>'.encode()
        assert parse_xml(body, limits) is None


def test_xml_limits() -> None:
    def nested(levels: int) -> bytes:
        return b"<a>" * levels + b"</a>" * levels

    def beside(elements: int) -> bytes:
        return b"<a>" + b"<b/>" * (elements - 1) + b"</a>"

    assert parse_xml(nested(LIMITS.max_depth), LIMITS) is not None
    assert parse_xml(nested(LIMITS.max_depth + 1), LIMITS) is None
    assert parse_xml(beside(LIMITS.max_elements), LIMITS) is not None
    assert parse_xml(beside(LIMITS.max_elements + 1), LIMITS) is None
    assert parse_xml(b"x" * 200_000, LIMITS) is None
    assert parse_xml(b"<a", LIMITS) is None
    assert parse_xml(b"", LIMITS) is None


def test_endpoints_only_on_the_lan() -> None:
    assert parse_endpoint("192.168.1.10:11010") == Endpoint("192.168.1.10", 11010)
    assert parse_endpoint("192.168.1.10") == Endpoint("192.168.1.10", 11000)
    for bad in (
        "8.8.8.8",
        "127.0.0.1",
        "169.254.169.254",
        "192.168.1.10:80",
        "192.168.1.10:x",
        "192.168.1.10:",
        # Text that Python calls a digit and cannot turn into a number.
        "192.168.1.10:\u00b2",
        "192.168.1.10:11000:1",
        "host.test",
        "",
    ):
        assert parse_endpoint(bad) is None


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])
def test_a_doctype_is_refused_in_any_encoding(encoding: str) -> None:
    text = f"<?xml version='1.0' encoding='{encoding}'?><!DOCTYPE a [<!ENTITY b 'c'>]><a>&b;</a>"
    assert parse_xml(text.encode(encoding), LIMITS) is None
    plain = f"<?xml version='1.0' encoding='{encoding}'?><a>c</a>"
    root = parse_xml(plain.encode(encoding), LIMITS)
    assert root is not None and root.text == "c"


def test_a_parsed_document_matches_the_standard_parser() -> None:
    for name in ("browse_library.xml", "status_playing.xml", "sync_leader.xml"):
        data = (FIXTURES / name).read_bytes()
        assert ET.tostring(load(name)) == ET.tostring(ET.fromstring(data))


@pytest.mark.parametrize(
    ("address", "is_player"),
    [
        ("10.0.0.1", True),
        ("172.16.0.1", True),
        ("172.32.0.1", False),
        ("192.168.1.255", True),
        ("0.0.0.0", False),  # noqa: S104 - an address to refuse
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("192.0.2.1", False),
        ("240.0.0.1", False),
        ("255.255.255.255", False),
        ("8.8.8.8", False),
        ("::1", False),
        ("192.168.1", False),
        ("", False),
    ],
)
def test_only_home_addresses_are_players(address: str, is_player: bool) -> None:
    assert is_player_ip(address) is is_player


def test_long_names_from_a_player_are_cut() -> None:
    """They go into the state file and the log, and any device can send them."""
    long = "x" * 5000
    sync = parse_sync_status(
        ET.fromstring(f'<SyncStatus name="{long}" modelName="{long}"/>'), Endpoint("192.168.1.10")
    )
    assert sync is not None
    assert {len(sync.name), len(sync.model)} == {MAX_TEXT_LENGTH}
    names = ("state", "service", "serviceName", "title1", "title2")
    body = "".join(f"<{name}>{long}</{name}>" for name in names)
    status = parse_status(ET.fromstring(f"<status>{body}</status>"))
    assert status is not None
    shown = (status.state, status.service, status.service_name, status.title, status.subtitle)
    assert {len(text) for text in shown} == {MAX_TEXT_LENGTH}


def test_ids() -> None:
    generated = {new_id() for _ in range(500)}
    assert len(generated) == 500
    # The first one is a letter, because YAML reads an id of digits alone as a number.
    assert all(is_valid_id(value) and value[0].isalpha() for value in generated)
    assert not any(char in "l1o0" for char in ID_ALPHABET)
    assert not is_valid_id("K7M2Q9XW")
    assert not is_valid_id("k7m2q9x")
    assert not is_valid_id("k7m2q9x0")


def test_an_element_with_too_many_attributes_is_refused() -> None:
    def element(count: int) -> bytes:
        return f"<a {' '.join(f'x{i}="1"' for i in range(count))}/>".encode()

    assert parse_xml(element(200), LIMITS) is not None
    assert parse_xml(element(201), LIMITS) is None


@pytest.mark.parametrize("port", ["\u00b2", "x", "", "99999999999999999999"])
def test_an_odd_port_from_a_player_is_no_player(port: str) -> None:
    """One player must not be able to break a tap for the others."""
    root = ET.fromstring(
        f'<SyncStatus id="192.168.1.10:{port}" name="Zone One">'
        f'<master port="{port}">192.168.1.11</master><slave id="192.168.1.12" port="{port}"/>'
        "</SyncStatus>"
    )
    sync = parse_sync_status(root, Endpoint("192.168.1.10"))
    assert sync is not None and sync.reported is None and sync.followers == ()
    assert sync.master == (Endpoint("192.168.1.11") if port == "" else None)
