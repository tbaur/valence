# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""LSDP (Lenbrook Service Discovery Protocol), BluOS Custom Integration API v1.7 appendix 13."""

from __future__ import annotations

import logging
import socket
import struct
import time

from app.discovery.interfaces import broadcast_addresses
from app.endpoints import Endpoint, make_endpoint

logger = logging.getLogger(__name__)

LSDP_PORT = 11430
LSDP_MAGIC = b"LSDP"
LSDP_VERSION = 1
MSG_QUERY = 0x51
MSG_ANNOUNCE = 0x41
CLASS_PLAYER = 0x0001
# Secondary zone of a multi-zone chassis (_musp).
CLASS_SECONDARY = 0x0003
CLASS_HUB = 0x0008
# Pair slaves (class 0x0006, _musz) are not queried. The primary controls them.
QUERIED_CLASSES = (CLASS_PLAYER, CLASS_SECONDARY, CLASS_HUB)
# Seconds after discovery starts when a query is broadcast. Repeats cover lost packets.
_QUERY_OFFSETS = (0.0, 0.2, 0.4, 0.6, 0.9, 1.2, 1.5)
_MIN_WAIT_SECONDS = 0.01
_RECV_BUFFER_BYTES = 4096
# Homes have far fewer players than this. More announces come from something else.
_MAX_PLAYERS = 256


def discover_lsdp(timeout: float) -> list[Endpoint]:
    """Listen for ``timeout`` seconds and return every player that announced itself. Blocks."""
    targets = broadcast_addresses()
    if not targets:
        logger.warning("lsdp_unavailable", extra={"error": "no home network interface"})
        return []
    search = _Search(timeout, targets)
    try:
        with _open_socket() as sock:
            search.run(sock)
    except OSError as exc:
        logger.error("lsdp_discovery_error", extra={"error": str(exc)})
    return sorted(search.found)


class _Search:
    """Broadcasts queries and collects the announces that answer them."""

    def __init__(self, timeout: float, targets: list[str]) -> None:
        self._timeout = timeout
        self._targets = targets
        self.found: set[Endpoint] = set()

    def run(self, sock: socket.socket) -> None:
        """Send the staggered queries and read announces until the timeout.

        Reading runs between sends, so replies to an early query are not missed.
        """
        packet = _query_packet()
        started = time.monotonic()
        deadline = started + self._timeout
        send_times = [started + offset for offset in _QUERY_OFFSETS if offset < self._timeout]
        while (now := time.monotonic()) < deadline:
            while send_times and send_times[0] <= now:
                send_times.pop(0)
                _send_query(sock, packet, self._targets)
            wake_at = min(deadline, send_times[0]) if send_times else deadline
            if not self._receive_one(sock, max(wake_at - now, _MIN_WAIT_SECONDS)):
                return

    def _receive_one(self, sock: socket.socket, wait: float) -> bool:
        """Read and parse one datagram. Return False when the socket stops working."""
        sock.settimeout(wait)
        try:
            data, address = sock.recvfrom(_RECV_BUFFER_BYTES)
        except (TimeoutError, ConnectionRefusedError):
            # A rejected broadcast can surface as ECONNREFUSED on the next read.
            return True
        except OSError as exc:
            logger.debug("lsdp_recv_error", extra={"error": str(exc)})
            return False
        self.parse_packet(data, address[0])
        return True

    def parse_packet(self, data: bytes, source_ip: str) -> None:
        if len(data) < 6 or data[1:5] != LSDP_MAGIC or data[5] != LSDP_VERSION:
            return
        offset = data[0]
        while offset + 2 <= len(data):
            msg_length = data[offset]
            # A length of 0 would never advance, and any device on the network can send one.
            if msg_length < 2 or offset + msg_length > len(data):
                return
            if data[offset + 1] == MSG_ANNOUNCE:
                self._parse_announce(data[offset : offset + msg_length], source_ip)
            offset += msg_length

    def _parse_announce(self, message: bytes, source_ip: str) -> None:
        reader = _Reader(message, offset=2)
        node = reader.chunk()
        address = reader.chunk()
        record_count = reader.byte()
        if node is None or address is None or record_count is None:
            return
        ip = socket.inet_ntoa(address) if len(address) == 4 else source_ip
        for _ in range(record_count):
            record = _read_record(reader)
            if record is None:
                return
            class_id, port = record
            # Only the main player of a chassis may leave its port out.
            if class_id not in QUERIED_CLASSES or (port is None and class_id == CLASS_SECONDARY):
                continue
            endpoint = make_endpoint(ip, port)
            if endpoint is not None and endpoint not in self.found:
                if len(self.found) >= _MAX_PLAYERS:
                    logger.warning("lsdp_too_many_players", extra={"client": source_ip})
                    return
                self.found.add(endpoint)


def _query_packet() -> bytes:
    header = bytes([6]) + LSDP_MAGIC + bytes([LSDP_VERSION])
    query = bytes([3 + 2 * len(QUERIED_CLASSES), MSG_QUERY, len(QUERIED_CLASSES)])
    return header + query + b"".join(struct.pack("!H", c) for c in QUERIED_CLASSES)


class _Reader:
    """Bounds-checked cursor over one LSDP message. Reads past the end return None."""

    def __init__(self, data: bytes, offset: int) -> None:
        self._data = data
        self._offset = offset

    def byte(self) -> int | None:
        if self._offset >= len(self._data):
            return None
        value = self._data[self._offset]
        self._offset += 1
        return value

    def take(self, size: int) -> bytes | None:
        end = self._offset + size
        if end > len(self._data):
            return None
        value = self._data[self._offset : end]
        self._offset = end
        return value

    def chunk(self) -> bytes | None:
        """Read a field that is prefixed with its one-byte length."""
        size = self.byte()
        return None if size is None else self.take(size)


def _read_record(reader: _Reader) -> tuple[int, int | None] | None:
    """Read one ``class, TXT count, TXT pairs`` record: its class and its port, if it names
    one. None when the record is truncated."""
    raw_class = reader.take(2)
    txt_count = reader.byte()
    if raw_class is None or txt_count is None:
        return None
    port: int | None = None
    for _ in range(txt_count):
        key = reader.chunk()
        value = reader.chunk()
        if key is None or value is None:
            return None
        if key == b"port" and value.isdigit():
            port = int(value)
    return int.from_bytes(raw_class), port


def _open_socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Another program on this machine may look for players on the same port.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        # Announces are broadcast to the LSDP port. An ephemeral port never sees them.
        sock.bind(("0.0.0.0", LSDP_PORT))  # noqa: S104 - a broadcast reaches no other address
    except OSError:
        sock.close()
        raise
    return sock


def _send_query(sock: socket.socket, packet: bytes, targets: list[str]) -> None:
    for target in targets:
        try:
            sock.sendto(packet, (target, LSDP_PORT))
        except OSError as exc:
            logger.debug("lsdp_send_error", extra={"target": target, "error": str(exc)})
