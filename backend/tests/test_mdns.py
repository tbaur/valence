# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Which networks are searched, and what an mDNS answer becomes. No packets are sent."""

from __future__ import annotations

import socket
from types import SimpleNamespace
from typing import Any

import ifaddr
import pytest
from zeroconf import ServiceStateChange

from app.discovery import interfaces, mdns
from app.endpoints import Endpoint


def _adapter(*addresses: str | tuple[str, int, int], prefix: int = 24) -> ifaddr.Adapter:
    ips = [ifaddr.IP(address, prefix, "nic") for address in addresses]
    return ifaddr.Adapter("nic", "nic", ips)


def _on(monkeypatch: pytest.MonkeyPatch, *adapters: ifaddr.Adapter) -> None:
    monkeypatch.setattr(ifaddr, "get_adapters", lambda: adapters)


def test_only_home_networks_are_searched(monkeypatch: pytest.MonkeyPatch) -> None:
    _on(
        monkeypatch,
        _adapter("127.0.0.1"),
        _adapter("192.168.1.10", ("2001:db8::1", 0, 0)),
        _adapter("10.0.0.5", prefix=16),
        _adapter("10.0.0.77", prefix=32),
        _adapter("203.0.113.7"),
        _adapter("169.254.1.1"),
    )
    assert interfaces.home_addresses() == ["10.0.0.5", "10.0.0.77", "192.168.1.10"]
    # A tunnel with one address has nobody to broadcast to.
    assert interfaces.broadcast_addresses() == ["10.0.255.255", "192.168.1.255"]


def test_a_machine_with_no_home_address_skips_mdns(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_zeroconf(**_kwargs: Any) -> None:
        raise AssertionError("zeroconf must not start without a home address")

    _on(monkeypatch, _adapter("127.0.0.1"))
    monkeypatch.setattr(mdns, "Zeroconf", no_zeroconf)
    assert mdns.discover_mdns(0.01) == []


class _Zeroconf:
    """Answers for the services named in ``answers``."""

    answers: dict[str, tuple[list[str], int]] = {}  # noqa: RUF012 - set by the test
    started_with: dict[str, Any] = {}  # noqa: RUF012 - read by the test
    is_closed = False

    def __init__(self, **kwargs: Any) -> None:
        type(self).started_with = kwargs

    def get_service_info(self, _kind: str, name: str, timeout: int) -> SimpleNamespace | None:
        assert timeout > 0
        if name not in self.answers:
            return None
        ips, port = self.answers[name]
        return SimpleNamespace(addresses=[socket.inet_aton(ip) for ip in ips], port=port)

    def close(self) -> None:
        type(self).is_closed = True


def test_found_services_become_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    cancelled: list[str] = []

    class Browser:
        def __init__(self, zc: _Zeroconf, kind: str, handlers: list[Any]) -> None:
            self.kind = kind
            for name in ("one", "two", "gone", "far"):
                handlers[0](
                    zeroconf=zc,
                    service_type=kind,
                    name=name,
                    state_change=(
                        ServiceStateChange.Removed if name == "gone" else ServiceStateChange.Added
                    ),
                )

        def cancel(self) -> None:
            cancelled.append(self.kind)

    _Zeroconf.answers = {
        "one": (["192.168.1.10"], 11000),
        "gone": (["192.168.1.99"], 11000),
        "far": (["203.0.113.9"], 11000),
    }
    _on(monkeypatch, _adapter("192.168.1.5"))
    monkeypatch.setattr(mdns, "Zeroconf", _Zeroconf)
    monkeypatch.setattr(mdns, "ServiceBrowser", Browser)
    assert mdns.discover_mdns(0.0) == [Endpoint("192.168.1.10", 11000)]
    assert _Zeroconf.started_with == {"interfaces": ["192.168.1.5"], "unicast": True}
    assert cancelled == list(mdns.BLUOS_SERVICES) and _Zeroconf.is_closed


def test_a_port_that_is_taken_leaves_the_other_search(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def taken(**_kwargs: Any) -> None:
        raise OSError("address in use")

    _on(monkeypatch, _adapter("192.168.1.5"))
    monkeypatch.setattr(mdns, "Zeroconf", taken)
    assert mdns.discover_mdns(0.0) == []
    assert "mdns_unavailable" in caplog.messages
