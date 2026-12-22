# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""LSDP packets and the search loop, with a fake socket. Nothing is sent."""

from __future__ import annotations

import socket
import struct
import time
from typing import Any, cast

import pytest

from app.discovery import lsdp
from app.discovery.lsdp import (
    CLASS_PLAYER,
    CLASS_SECONDARY,
    LSDP_MAGIC,
    LSDP_PORT,
    LSDP_VERSION,
    MSG_ANNOUNCE,
    discover_lsdp,
)
from app.endpoints import Endpoint

BROADCAST = "192.168.1.255"
ZONE_ONE = "192.168.1.10"


def _chunk(data: bytes) -> bytes:
    return bytes([len(data)]) + data


def _packet(message: bytes) -> bytes:
    return bytes([6]) + LSDP_MAGIC + bytes([LSDP_VERSION]) + message


def _announce(*records: tuple[int, str | None], address: bytes = b"\xc0\xa8\x01\x0a") -> bytes:
    """One announce of a player at ``ZONE_ONE``, with a (class, port) for each record."""
    payload = _chunk(b"\x02\x00\x00\x00\x00\x01") + _chunk(address) + bytes([len(records)])
    for class_id, port in records:
        texts = {"name": "Zone One"} | ({} if port is None else {"port": port})
        payload += struct.pack("!H", class_id) + bytes([len(texts)])
        payload += b"".join(_chunk(k.encode()) + _chunk(v.encode()) for k, v in texts.items())
    return bytes([len(payload) + 2, MSG_ANNOUNCE]) + payload


class FakeSocket:
    """Hands out ``packets``, then times out. An exception in the list is raised."""

    def __init__(self, *packets: bytes | Exception) -> None:
        self.packets = list(packets)
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self.options: list[tuple[int, int]] = []
        self.is_closed = False

    def __enter__(self) -> FakeSocket:
        return self

    def __exit__(self, *_error: object) -> None:
        self.close()

    def settimeout(self, _wait: float) -> None: ...

    def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
        packet = self.packets.pop(0) if self.packets else TimeoutError()
        if isinstance(packet, Exception):
            raise packet
        return packet, ("192.168.1.77", LSDP_PORT)

    def sendto(self, packet: bytes, address: tuple[str, int]) -> None:
        self.sent.append((packet, address))

    def close(self) -> None:
        self.is_closed = True


def _search(monkeypatch: pytest.MonkeyPatch, sock: FakeSocket) -> list[Endpoint]:
    monkeypatch.setattr(lsdp, "broadcast_addresses", lambda: [BROADCAST])
    monkeypatch.setattr(lsdp, "_open_socket", lambda: sock)
    found = discover_lsdp(0.02)
    assert sock.is_closed
    return found


def _found_in(monkeypatch: pytest.MonkeyPatch, *packets: bytes) -> list[Endpoint]:
    return _search(monkeypatch, FakeSocket(*packets))


def test_a_query_finds_the_players_that_announce_themselves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sock = FakeSocket(_packet(_announce((CLASS_PLAYER, "11000"))))
    assert _search(monkeypatch, sock) == [Endpoint(ZONE_ONE, 11000)]
    packet, address = sock.sent[0]
    assert address == (BROADCAST, LSDP_PORT)
    # The header, then a query for the three classes: player, secondary zone, and hub.
    assert packet == b"\x06LSDP\x01" + b"\x09\x51\x03" + b"\x00\x01\x00\x03\x00\x08"


def test_every_zone_of_one_chassis_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    zones = [(CLASS_PLAYER, "11000"), (CLASS_SECONDARY, "11010"), (CLASS_SECONDARY, "11020")]
    found = _found_in(monkeypatch, _packet(_announce(*zones)))
    assert [endpoint.port for endpoint in found] == [11000, 11010, 11020]


@pytest.mark.parametrize(
    ("record", "ports"),
    [
        # Only a main player may leave its port out. A zone without one cannot be addressed.
        ((CLASS_PLAYER, None), [11000]),
        ((CLASS_SECONDARY, None), []),
        ((CLASS_PLAYER, "80"), []),
        ((CLASS_PLAYER, "nope"), [11000]),
        # A pair slave. Its primary controls it.
        ((0x0006, "11000"), []),
    ],
)
def test_which_records_become_players(
    monkeypatch: pytest.MonkeyPatch, record: tuple[int, str | None], ports: list[int]
) -> None:
    found = _found_in(monkeypatch, _packet(_announce(record)))
    assert [endpoint.port for endpoint in found] == ports


def test_the_address_comes_from_the_announce_or_from_its_sender(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    no_ipv4 = _packet(_announce((CLASS_PLAYER, "11000"), address=b"\x00" * 16))
    far_away = _packet(_announce((CLASS_PLAYER, "11000"), address=b"\x08\x08\x08\x08"))
    assert _found_in(monkeypatch, no_ipv4, far_away) == [Endpoint("192.168.1.77", 11000)]


def test_a_damaged_packet_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    whole = _packet(_announce((CLASS_PLAYER, "11000"), (CLASS_SECONDARY, "11010")))
    cut = [whole[:length] for length in range(len(whole))]
    # The same, but with a length that matches, so the cut is found further in.
    relabeled = [_packet(bytes([n - 6]) + whole[7:n]) for n in range(8, len(whole))]
    other = [b"\x06LSDQ\x01", _packet(bytes([1, MSG_ANNOUNCE])), _packet(b"\x03\x51\x00")]
    found = _found_in(monkeypatch, *cut, *relabeled, *other)
    # A cut that leaves the first record whole still finds the first player.
    assert found == [Endpoint(ZONE_ONE, 11000)]


def test_a_message_after_another_kind_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    query = b"\x03\x51\x00"
    packet = _packet(query + _announce((CLASS_PLAYER, "11000")))
    assert _found_in(monkeypatch, packet) == [Endpoint(ZONE_ONE, 11000)]


def test_a_flood_of_announces_is_cut_off(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    flood = [_packet(_announce((CLASS_PLAYER, str(port)))) for port in range(20_000, 20_400)]
    monkeypatch.setattr(time, "monotonic", iter(n / 1e6 for n in range(10**6)).__next__)
    assert len(_found_in(monkeypatch, *flood)) == 256
    assert "lsdp_too_many_players" in caplog.messages


def test_a_machine_on_no_home_network_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(lsdp, "broadcast_addresses", list)
    assert discover_lsdp(0.02) == []
    assert "lsdp_unavailable" in caplog.messages


def test_a_socket_that_fails_ends_the_search(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    announce = _packet(_announce((CLASS_PLAYER, "11000")))
    refused = FakeSocket(ConnectionRefusedError(), announce, OSError("closed"), announce)
    assert _search(monkeypatch, refused) == [Endpoint(ZONE_ONE, 11000)]
    assert len(refused.packets) == 1

    def in_use() -> None:
        raise OSError("in use")

    monkeypatch.setattr(lsdp, "_open_socket", in_use)
    assert discover_lsdp(0.02) == []
    assert "lsdp_discovery_error" in caplog.messages


def test_a_network_that_refuses_a_query_does_not_stop_the_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class HalfBroken(FakeSocket):
        def sendto(self, packet: bytes, address: tuple[str, int]) -> None:
            if address[0] == BROADCAST:
                raise OSError("no route")
            super().sendto(packet, address)

    sock = HalfBroken()
    monkeypatch.setattr(lsdp, "broadcast_addresses", lambda: [BROADCAST, "10.0.0.255"])
    monkeypatch.setattr(lsdp, "_open_socket", lambda: sock)
    discover_lsdp(0.02)
    assert {address for _packet, address in sock.sent} == {("10.0.0.255", LSDP_PORT)}


@pytest.mark.parametrize("fails_at", [None, "bind"])
def test_the_socket_shares_the_port_and_can_broadcast(
    monkeypatch: pytest.MonkeyPatch, fails_at: str | None
) -> None:
    class Opened(FakeSocket):
        bound: tuple[str, int] | None = None

        def setsockopt(self, _level: int, option: int, value: int) -> None:
            self.options.append((option, value))

        def bind(self, address: tuple[str, int]) -> None:
            if fails_at == "bind":
                raise OSError("in use")
            self.bound = address

    sock = Opened()
    monkeypatch.setattr(socket, "socket", lambda *_kind: cast(Any, sock))
    if fails_at == "bind":
        with pytest.raises(OSError, match="in use"):
            lsdp._open_socket()
        assert sock.is_closed
        return
    lsdp._open_socket()
    assert sock.bound is not None and sock.bound[1] == LSDP_PORT
    wanted = {socket.SO_BROADCAST, socket.SO_REUSEADDR, socket.SO_REUSEPORT}
    assert set(sock.options) == {(option, 1) for option in wanted}
