# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""This machine's addresses on home networks, where players can be."""

from __future__ import annotations

from ipaddress import IPv4Interface

import ifaddr

from app.endpoints import is_player_ip

# A point-to-point link, such as a VPN tunnel, has no broadcast address.
_LONGEST_PREFIX = 30


def home_interfaces() -> list[IPv4Interface]:
    """Each IPv4 address of this machine on a home network, with its prefix."""
    found: set[IPv4Interface] = set()
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if isinstance(ip.ip, str) and is_player_ip(ip.ip):
                found.add(IPv4Interface(f"{ip.ip}/{ip.network_prefix}"))
    return sorted(found)


def home_addresses() -> list[str]:
    return [str(interface.ip) for interface in home_interfaces()]


def broadcast_addresses() -> list[str]:
    """The broadcast address of each home network that this machine is on.

    macOS rejects sends to 255.255.255.255, so a query goes to each network's own address.
    """
    networks = {
        interface.network
        for interface in home_interfaces()
        if interface.network.prefixlen <= _LONGEST_PREFIX
    }
    return [str(network.broadcast_address) for network in sorted(networks)]
