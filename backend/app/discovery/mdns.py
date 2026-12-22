# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""One-shot mDNS browse for BluOS players."""

from __future__ import annotations

import logging
import socket
import threading
import time

from zeroconf import ServiceBrowser, ServiceStateChange, Zeroconf

from app.discovery.interfaces import home_addresses
from app.endpoints import Endpoint, make_endpoint

logger = logging.getLogger(__name__)

# Primary players (_musc) and secondary zones of a chassis with several players (_musp).
# Stereo-pair slaves (_musz) are left out. Their primary controls them.
BLUOS_SERVICES = ("_musc._tcp.local.", "_musp._tcp.local.")
_RESOLVE_TIMEOUT_MS = 1000


def discover_mdns(timeout: float) -> list[Endpoint]:
    """Browse for ``timeout`` seconds and return every player endpoint that resolved."""
    found: set[Endpoint] = set()
    lock = threading.Lock()
    interfaces = home_addresses()
    if not interfaces:
        logger.warning("mdns_unavailable", extra={"error": "no home network interface"})
        return []
    try:
        # Unicast mode never binds port 5353, so it works beside mDNSResponder and beside
        # another program's zeroconf, which macOS lets share that port only under one uid.
        # Loopback is left out because multicast sends to it fail on macOS.
        zc = Zeroconf(interfaces=interfaces, unicast=True)
    except OSError as exc:
        logger.warning("mdns_unavailable", extra={"error": str(exc)})
        return []

    def on_change(
        zeroconf: Zeroconf, service_type: str, name: str, state_change: ServiceStateChange
    ) -> None:
        # zeroconf passes keyword arguments, so the first parameter must be named zeroconf.
        if state_change not in (ServiceStateChange.Added, ServiceStateChange.Updated):
            return
        info = zeroconf.get_service_info(service_type, name, timeout=_RESOLVE_TIMEOUT_MS)
        if info is None:
            return
        for raw in info.addresses:
            endpoint = make_endpoint(socket.inet_ntoa(raw), info.port)
            if endpoint is not None:
                with lock:
                    found.add(endpoint)

    browsers = [ServiceBrowser(zc, kind, handlers=[on_change]) for kind in BLUOS_SERVICES]
    try:
        time.sleep(timeout)
    finally:
        for browser in browsers:
            browser.cancel()
        zc.close()
    with lock:
        return sorted(found)
