# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""BluOS endpoints: an IPv4 address and an API port, written ``ip:port``."""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

HOME_NETWORKS = tuple(
    IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)

DEFAULT_PORT = 11000
_MIN_PORT = 1024
_MAX_PORT = 65535


@dataclass(frozen=True, order=True)
class Endpoint:
    ip: str
    port: int = DEFAULT_PORT

    def __str__(self) -> str:
        return f"{self.ip}:{self.port}"

    @property
    def base_url(self) -> str:
        return f"http://{self.ip}:{self.port}"


def is_player_ip(value: str) -> bool:
    """True for an address that a home router hands out. BluOS players have no other kind.

    A player reports addresses of other players, so this also keeps a bad one from pointing
    Valence at this machine, a cloud address, or a broadcast address.
    """
    try:
        address = IPv4Address(value)
    except ValueError:
        return False
    return any(address in network for network in HOME_NETWORKS)


def parse_endpoint(value: str, default_port: int = DEFAULT_PORT) -> Endpoint | None:
    """Parse ``ip`` or ``ip:port``. Anything that is not a player's address is None."""
    host, separator, port = value.strip().partition(":")
    return make_endpoint(host, port if separator else default_port)


def make_endpoint(ip: str, port: int | str | None) -> Endpoint | None:
    """An endpoint from what a player or a setting says. No port means the default one."""
    try:
        number = DEFAULT_PORT if port is None else int(port)
    except ValueError:
        return None
    if not is_player_ip(ip) or not _MIN_PORT <= number <= _MAX_PORT:
        return None
    return Endpoint(ip, number)
