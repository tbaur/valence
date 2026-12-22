# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Service settings from the environment. Prefix: VALENCE_.

House data (rooms, groups, scenes, actions) is not here. It lives in the
config file that ``config_path`` names.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from ipaddress import IPv4Network, ip_address, ip_network
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.endpoints import Endpoint, parse_endpoint

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ENV_FILE = str(_REPO_ROOT / ".env")
_PATHS = ("config_path", "state_path", "static_dir")
_HOST_NAME = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*\.?")
_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class Settings(BaseSettings):
    """Environment-backed settings, checked at startup."""

    model_config = SettingsConfigDict(
        env_prefix="VALENCE_",
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = Field(default=8785, ge=1, le=65535)
    log_level: str = "INFO"

    config_path: Path = _REPO_ROOT / "config.yaml"
    state_path: Path = _REPO_ROOT / "state.json"
    static_dir: Path = _REPO_ROOT / "frontend" / "dist"

    # Client networks allowed to call Valence, comma-separated. Loopback is always allowed,
    # so an empty list means this machine only.
    allowed_networks: str = ""
    # Names that Valence is opened under, comma-separated, such as the name in front of a
    # reverse proxy. Addresses and names that only exist at home need no entry.
    allowed_hosts: str = ""
    # Peers whose X-Forwarded-For is believed. nginx on the same machine.
    trusted_proxies: str = "127.0.0.1"

    # Players that a scan cannot find, such as ones on another subnet: "ip" or "ip:port",
    # comma-separated. Every scan asks these too.
    players: str = ""

    device_timeout: float = Field(default=3.0, ge=0.5, le=30.0)
    # Starts once a tap holds the group. The library read before it has its own 20 s. The
    # web UI and the reverse proxy must wait longer than both together.
    run_deadline_seconds: float = Field(default=65.0, ge=5.0, le=120.0)
    # A live station stayed in "connecting" for 4 s before it played.
    play_confirm_seconds: float = Field(default=10.0, ge=0.5, le=20.0)
    # How long a sync change may take to show. AddSlave and RemoveSlave answer before the
    # room has moved, and a live join took over 3 s. deadline_fits_two_leaders adds up what
    # a tap may wait, and with this and play_confirm_seconds at their highest that is 120.
    sync_settle_seconds: float = Field(default=6.0, ge=0.1, le=13.0)
    discovery_timeout: float = Field(default=3.0, ge=1.0, le=30.0)
    scan_interval_seconds: float = Field(default=600.0, ge=30.0, le=86_400.0)
    catalog_ttl_seconds: float = Field(default=600.0, ge=0.0, le=86_400.0)

    max_xml_size: int = Field(default=2_097_152, ge=1024, le=10_485_760)
    max_xml_depth: int = Field(default=20, ge=2, le=100)
    max_xml_elements: int = Field(default=20_000, ge=100, le=200_000)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        value = value.strip()
        if value == "localhost":
            return value
        ip_address(value)
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        level = value.strip().upper()
        if level not in _LOG_LEVELS:
            raise ValueError(f"log_level must be one of {sorted(_LOG_LEVELS)}")
        return level

    @field_validator("allowed_networks", "trusted_proxies")
    @classmethod
    def validate_networks(cls, value: str) -> str:
        for part in _split(value):
            _ipv4_network(part)
        return value

    @field_validator("allowed_hosts")
    @classmethod
    def validate_hosts(cls, value: str) -> str:
        for name in _split(value):
            if not _HOST_NAME.fullmatch(name):
                raise ValueError(f"only names without a scheme or port, not {name}")
        return value

    @field_validator("players")
    @classmethod
    def validate_players(cls, value: str) -> str:
        for part in _split(value):
            if parse_endpoint(part) is None:
                raise ValueError(f"only home network addresses, not {part}")
        return value

    @model_validator(mode="after")
    def deadline_fits_two_leaders(self) -> Settings:
        # For each leader: the rooms leave (1), join (1), and get a second try (0.5), then the
        # music starts. The rest is for reading the rooms and the calls themselves.
        needed = 2 * (self.sync_settle_seconds * 2.5 + self.play_confirm_seconds) + 15
        if self.run_deadline_seconds < needed:
            raise ValueError(
                "VALENCE_RUN_DEADLINE_SECONDS must be at least "
                f"{needed:.0f}, so that two leaders can each group the rooms and start the music"
            )
        return self

    def allowed_network_list(self) -> list[IPv4Network]:
        return [_ipv4_network(part) for part in _split(self.allowed_networks)]

    def allowed_host_names(self) -> frozenset[str]:
        return frozenset(name.lower().rstrip(".") for name in _split(self.allowed_hosts))

    def player_list(self) -> list[Endpoint]:
        found = (parse_endpoint(part) for part in _split(self.players))
        return [endpoint for endpoint in found if endpoint is not None]

    def trusted_proxy_list(self) -> list[IPv4Network]:
        return [_ipv4_network(part) for part in _split(self.trusted_proxies)]


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _ipv4_network(value: str) -> IPv4Network:
    """Valence and the players use IPv4 only, so nginx in front must listen on IPv4."""
    network = ip_network(value, strict=False)
    if not isinstance(network, IPv4Network):
        raise ValueError(f"{value} is not an IPv4 network. Valence answers IPv4 clients only.")
    return network


@lru_cache
def get_settings() -> Settings:
    return Settings(**_paths_from_the_file())


def _paths_from_the_file() -> dict[str, Any]:
    """Relative paths in ``.env`` start at the checkout, where that file is. A path from the
    environment starts where the command was given, as it does for any other program."""
    file = _env_file()
    if file is None:
        return {}
    found: dict[str, Any] = {}
    for key, value in dotenv_values(file).items():
        name = key.lower().removeprefix("valence_")
        if name in _PATHS and value and key.upper() not in os.environ:
            found[name] = file.parent / value
    return found


def _env_file() -> Path | None:
    name = Settings.model_config.get("env_file")
    return Path(name) if isinstance(name, str) else None


def unknown_settings() -> list[str]:
    """Names that start with ``VALENCE_`` and are no setting, such as a typo."""
    known = {f"VALENCE_{name.upper()}" for name in Settings.model_fields}
    file = _env_file()
    names = {name.upper() for name in (*os.environ, *(dotenv_values(file) if file else ()))}
    return sorted(name for name in names - known if name.startswith("VALENCE_"))
