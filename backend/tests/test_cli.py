# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The valence command, against the simulated house."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from app import cli, runtime
from app.apple_music import catalog
from app.bluos.client import BluOSClient
from app.cli import EXIT_CONFIG, EXIT_INTERRUPTED, EXIT_PROBLEMS, main
from app.config.loader import load_config
from app.ids import is_valid_id
from app.settings import Settings, get_settings
from app.state import StateInUseError, StateStore, own_state
from tests.fakes import (
    CONFIG,
    LIBRARY_KEY,
    SCENE_A,
    SCENE_GONE,
    STOP_ALL,
    FakeHouse,
)

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = logging.getLogger()
    saved = (root.level, list(root.handlers))
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    for name in [name for name in os.environ if name.startswith("VALENCE_")]:
        monkeypatch.delenv(name)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("VALENCE_CONFIG_PATH", str(config))
    monkeypatch.setenv("VALENCE_STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setenv("VALENCE_PLAY_CONFIRM_SECONDS", "0.5")
    monkeypatch.setenv("VALENCE_SYNC_SETTLE_SECONDS", "0.3")
    get_settings.cache_clear()
    try:
        yield config
    finally:
        get_settings.cache_clear()
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]


@pytest.fixture
def players(config_file: Path, house: FakeHouse, monkeypatch: pytest.MonkeyPatch) -> FakeHouse:
    """The commands find and call this house and nothing else."""

    def client(settings: Settings) -> BluOSClient:
        return BluOSClient(settings, httpx.AsyncClient(transport=house.transport()))

    monkeypatch.setattr(runtime, "BluOSClient", client)
    monkeypatch.setattr(cli, "open_runtime", partial(runtime.open_runtime, scanner=house.scan))
    return house


Output = pytest.CaptureFixture[str]


def test_new_id_prints_one_id(capsys: Output) -> None:
    assert main(["new-id"]) == 0
    assert is_valid_id(capsys.readouterr().out.strip())


def test_check_accepts_a_valid_file(config_file: Path, capsys: Output) -> None:
    assert main(["check"]) == 0
    assert "config is valid" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"groups: [\n", "not valid YAML"),
        (b"\xff", "the file could not be read"),
        (b"x" * 1_100_000, "the file is larger than 1 MB"),
        (None, "the file does not exist. Copy examples/config.example.yaml to start."),
    ],
)
def test_a_config_that_cannot_be_used_names_the_file(
    config_file: Path, capsys: Output, content: bytes | None, problem: str
) -> None:
    if content is None:
        config_file.unlink()
    else:
        config_file.write_bytes(content)
    for command in (["check"], ["serve"], [], ["play", SCENE_A]):
        assert main(command) == EXIT_CONFIG
        assert f"{config_file}: {problem}" in capsys.readouterr().err


def test_a_setting_that_cannot_be_used_is_named(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    monkeypatch.setenv("VALENCE_PORT", "http")
    monkeypatch.setenv("VALENCE_PLAYERS", "8.8.8.8")
    assert main(["check"]) == EXIT_CONFIG
    lines = capsys.readouterr().err.splitlines()
    assert lines[0].startswith("VALENCE_PORT: ")
    assert lines[1] == "VALENCE_PLAYERS: only home network addresses, not 8.8.8.8"


def test_a_short_deadline_is_rejected() -> None:
    def deadline(seconds: float) -> Settings:
        return Settings(
            run_deadline_seconds=seconds, sync_settle_seconds=6, play_confirm_seconds=10
        )

    # Twice: 6 s to leave, 6 s to join, 3 s for a second try, 10 s to start. Then 15 s spare.
    assert deadline(65).run_deadline_seconds == 65
    with pytest.raises(ValueError, match="VALENCE_RUN_DEADLINE_SECONDS must be at least 65"):
        deadline(64)


def test_rooms_lists_the_players_before_there_is_a_config(
    players: FakeHouse, config_file: Path, capsys: Output
) -> None:
    """A first config is written from these names."""
    config_file.unlink()
    assert main(["rooms"]) == 0
    listed = capsys.readouterr().out
    assert all(player.name in listed for player in players.players.values())
    assert "192.168.1.10:11010" in listed


@pytest.mark.parametrize("command", ["rooms", "sources"])
def test_finding_no_players_is_not_a_success(
    players: FakeHouse, capsys: Output, command: str
) -> None:
    players.players.clear()
    assert main([command]) == EXIT_PROBLEMS
    shown = capsys.readouterr()
    assert shown.out == "" and "No BluOS players were found." in shown.err


def test_rooms_marks_a_missing_player(players: FakeHouse, capsys: Output) -> None:
    assert main(["rooms"]) == 0
    capsys.readouterr()
    players.player("Zone Six").down = True
    assert main(["rooms"]) == 0
    missing = [line for line in capsys.readouterr().out.splitlines() if "(missing)" in line]
    assert len(missing) == 1 and missing[0].startswith("Zone Six")


def test_a_command_scans_once(players: FakeHouse, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.discovery import directory

    monkeypatch.setattr(directory, "_RECENT_SCAN_SECONDS", 60.0)
    scans: list[float] = []

    def scan(timeout: float) -> list[Any]:
        scans.append(timeout)
        return players.scan(timeout)

    monkeypatch.setattr(cli, "open_runtime", partial(runtime.open_runtime, scanner=scan))
    assert main(["rooms"]) == 0
    assert len(scans) == 1


def test_sources_lists_what_the_players_see(players: FakeHouse, capsys: Output) -> None:
    assert main(["sources", "--kind", "station"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines and all(line.startswith("station") for line in lines)
    players.browse_status[LIBRARY_KEY] = 500
    assert main(["sources"]) == EXIT_PROBLEMS
    assert "could not read library" in capsys.readouterr().err


def test_check_live_names_what_is_wrong(players: FakeHouse, capsys: Output) -> None:
    assert main(["check", "--live"]) == EXIT_PROBLEMS
    shown = capsys.readouterr().out
    assert f"ok  {SCENE_A} Playlist A" in shown
    assert f"BAD {SCENE_GONE} Gone\n    The playlist p.ZZZZZZZZZZ9 is not in the library." in shown
    assert players.commands("/Add", "/Load", "/Play", "/AddSlave") == []


def test_check_live_reads_the_config_once(
    players: FakeHouse, config_file: Path, capsys: Output, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A draft can come from a pipe, which is empty the second time."""
    reads: list[Path] = []
    real = load_config

    def once(path: Path) -> Any:
        reads.append(path)
        return real(path)

    monkeypatch.setattr(cli, "load_config", once)
    main(["check", "--live"])
    assert reads == [config_file]
    assert SCENE_A in capsys.readouterr().out


def test_play_and_action_run_here_when_no_service_does(players: FakeHouse, capsys: Output) -> None:
    assert main(["play", SCENE_A]) == 0
    assert json.loads(capsys.readouterr().out)["leader"] == "Zone One"
    assert main(["action", STOP_ALL]) == 0
    assert main(["play", "zzzzzzzz"]) == EXIT_PROBLEMS
    assert "not in the Valence config" in capsys.readouterr().err


Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def service(
    players: FakeHouse, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[list[httpx.Request]]:
    """A running service: it holds the state, and answers the scene link."""
    asked: list[httpx.Request] = []

    def post(
        url: str, *, headers: dict[str, str], timeout: float, trust_env: bool
    ) -> httpx.Response:
        request = httpx.Request("POST", url, headers=headers)
        asked.append(request)
        assert timeout >= 120 and trust_env is False
        if url.endswith(SCENE_A):
            return httpx.Response(200, json={"leader": "Zone One"}, request=request)
        if url.endswith(STOP_ALL):
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(404, json={"message": "Not in the config."}, request=request)

    monkeypatch.setattr(httpx, "post", post)
    with own_state(tmp_path / "state.json"):
        yield asked


def test_play_asks_the_service_that_runs(
    service: list[httpx.Request], players: FakeHouse, capsys: Output
) -> None:
    """Two processes on one state file lose each other's changes."""
    assert main(["play", SCENE_A]) == 0
    assert str(service[0].url) == f"http://127.0.0.1:8785/v1/play/{SCENE_A}"
    assert json.loads(capsys.readouterr().out) == {"leader": "Zone One"}
    assert players.calls == []
    assert main(["play", "zzzzzzzz"]) == EXIT_PROBLEMS
    assert capsys.readouterr().err == "Not in the config.\n"
    assert main(["action", STOP_ALL]) == EXIT_PROBLEMS
    assert "not at http://127.0.0.1:8785" in capsys.readouterr().err


def test_other_commands_leave_the_state_of_the_service_alone(
    service: list[httpx.Request], players: FakeHouse, tmp_path: Path
) -> None:
    assert main(["rooms"]) == 0
    assert not (tmp_path / "state.json").exists()


def test_a_second_service_does_not_start(
    service: list[httpx.Request], capsys: Output, tmp_path: Path
) -> None:
    assert main(["serve"]) == EXIT_CONFIG
    assert f"{tmp_path / 'state.json'}: another Valence is running" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("host", "address"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("localhost", "localhost"),
        ("0.0.0.0", "127.0.0.1"),  # noqa: S104 - a setting, nothing listens
        ("::", "[::1]"),
        ("192.168.1.5", "192.168.1.5"),
        ("::1", "[::1]"),
    ],
)
def test_the_service_is_called_where_it_listens(host: str, address: str) -> None:
    assert cli._reachable(host) == address


def test_serve_starts_the_app_and_holds_the_state(
    config_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[tuple[Any, dict[str, Any]]] = []

    def run(app: Any, **options: Any) -> None:
        with pytest.raises(StateInUseError), own_state(tmp_path / "state.json"):
            pass
        started.append((app, options))

    monkeypatch.setattr(uvicorn, "run", run)
    assert main([]) == 0
    app, options = started[0]
    assert isinstance(app, FastAPI)
    assert (options["host"], options["port"], options["reload"]) == ("127.0.0.1", 8785, False)
    # systemd waits 90 s and launchd 20 s before they kill a service that does not stop.
    assert options["timeout_graceful_shutdown"] < 20
    assert options["proxy_headers"] is False
    assert main(["serve", "--reload"]) == 0
    assert started[1][0] == "app.main:build_app" and started[1][1]["factory"] is True


def test_the_command_works_from_another_folder_and_through_a_link(
    config_file: Path, tmp_path: Path
) -> None:
    """`valence check` with a relative path, started by a link in a folder on PATH."""
    venv_bin = tmp_path / "backend" / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    (tmp_path / "backend" / "app").symlink_to(BACKEND / "app")
    (venv_bin / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (venv_bin / "valence").write_text((BACKEND / "valence.sh").read_text())
    for name in ("python", "valence"):
        (venv_bin / name).chmod(0o755)
    elsewhere = tmp_path / "elsewhere"
    # A folder named app here must not be mistaken for Valence.
    (elsewhere / "app").mkdir(parents=True)
    (elsewhere / "app" / "__init__.py").write_text("raise SystemExit('the wrong app')")
    (elsewhere / "draft.yaml").write_text(CONFIG)
    (elsewhere / "valence").symlink_to("../backend/.venv/bin/valence")
    done = subprocess.run(  # noqa: S603 - our own script
        [str(elsewhere / "valence"), "check"],
        cwd=elsewhere,
        env={**os.environ, "VALENCE_CONFIG_PATH": "draft.yaml"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == "draft.yaml: config is valid\n"


def test_a_read_only_store_is_what_the_service_left(players: FakeHouse, tmp_path: Path) -> None:
    assert main(["rooms"]) == 0
    names = {room.name for room in StateStore(tmp_path / "state.json").rooms()}
    assert names == {player.name for player in players.players.values()}


def test_check_live_reads_the_library_once(players: FakeHouse) -> None:
    main(["check", "--live"])
    keys = [query["key"][0] for _, _, query in players.commands("/Browse")]
    assert len(keys) == len(set(keys))


def test_check_live_without_scenes_says_so(
    players: FakeHouse, config_file: Path, capsys: Output
) -> None:
    config_file.write_text("groups:\n  house: { rooms: [Zone One] }\nscenes:\n")
    assert main(["check", "--live"]) == 0
    assert capsys.readouterr().out == "The config has no scenes to check.\n"


def test_rooms_says_what_is_wrong_with_a_config(
    players: FakeHouse, config_file: Path, capsys: Output
) -> None:
    config_file.write_text("groups: 5\n")
    assert main(["rooms"]) == 0
    shown = capsys.readouterr()
    assert "Zone One" in shown.out
    assert shown.err.startswith(f"{config_file}: line 1, groups")


def test_a_text_answer_from_the_service_is_shown(
    service: list[httpx.Request], monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    def proxy(url: str, **_options: object) -> httpx.Response:
        return httpx.Response(403, text="Not from here.\n", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", proxy)
    assert main(["play", SCENE_A]) == EXIT_PROBLEMS
    assert capsys.readouterr().err == "Not from here.\n"


@pytest.mark.parametrize("is_running", [True, False])
def test_a_command_from_another_user(
    players: FakeHouse,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: Output,
    is_running: bool,
) -> None:
    """The lock belongs to the user of the service. It may run or not."""

    def post(url: str, **_options: object) -> httpx.Response:
        request = httpx.Request("POST", url)
        if not is_running:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200, json={"leader": "Zone One"}, request=request)

    monkeypatch.setattr(httpx, "post", post)
    lock = tmp_path / "state.json.lock"
    lock.touch()
    lock.chmod(0o000)
    assert main(["play", SCENE_A]) == 0
    assert json.loads(capsys.readouterr().out)["leader"] == "Zone One"
    assert bool(players.commands("/Add")) is not is_running
    assert not (tmp_path / "state.json").exists()


def test_only_the_env_file_of_the_checkout_counts(
    config_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / ".env").write_text(
        "VALENCE_PORT=9001\nVALENCE_CONFIG_PATH=mine/config.yaml\nVALENCE_STATE_PATH=state.json\n"
        "VALENCE_STATIC_DIR=ui\n"
    )
    (tmp_path / ".env").write_text("VALENCE_PORT=9999\n")
    monkeypatch.setitem(Settings.model_config, "env_file", str(checkout / ".env"))
    monkeypatch.delenv("VALENCE_CONFIG_PATH")
    monkeypatch.setenv("VALENCE_STATE_PATH", "here/state.json")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.port == 9001
    # A path in that file starts at the checkout. One from the environment starts here.
    assert settings.config_path == checkout / "mine/config.yaml"
    assert settings.state_path == Path("here/state.json")
    assert settings.static_dir == checkout / "ui"
    assert cast(str, Settings.model_config["env_file"]).endswith("checkout/.env")


def test_the_env_file_is_the_one_in_the_checkout() -> None:
    assert Settings.model_config["env_file"] == str(BACKEND.parent / ".env")


def test_sources_says_when_a_list_is_cut(
    players: FakeHouse, monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    monkeypatch.setattr(catalog, "PAGE_LIMIT", 1)
    assert main(["sources"]) == EXIT_PROBLEMS
    assert "library is longer than Valence reads" in capsys.readouterr().err


def test_a_service_that_does_not_finish_is_not_a_service_that_is_gone(
    service: list[httpx.Request], monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    def slow(url: str, **_options: object) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", slow)
    assert main(["play", SCENE_A]) == EXIT_PROBLEMS
    assert capsys.readouterr().err == "The running Valence did not finish: ReadTimeout.\n"


def test_a_service_that_cannot_start_is_a_problem(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """uvicorn has an exit code of its own for a port that is in use."""

    def no_port(*_args: Any, **_options: Any) -> None:
        raise SystemExit(3)

    monkeypatch.setattr(uvicorn, "run", no_port)
    assert main(["serve"]) == EXIT_PROBLEMS


def test_ctrl_c_ends_a_command_without_a_traceback(
    players: FakeHouse, monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    async def interrupted(*_args: Any) -> int:
        signal.raise_signal(signal.SIGINT)
        await asyncio.sleep(5)
        return 0

    monkeypatch.setitem(cli._COMMANDS, "rooms", interrupted)
    # A shell starts a job in the background with Ctrl-C ignored, and a test run can be one.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        assert main(["rooms"]) == EXIT_INTERRUPTED
    finally:
        signal.signal(signal.SIGINT, before)
    assert "Traceback" not in capsys.readouterr().err


def test_a_misspelled_setting_is_named(
    config_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Output
) -> None:
    file = tmp_path / ".env"
    file.write_text("VALENCE_ALLOWED_NETWORK=192.168.1.0/24\nVALENCE_PORT=9001\nOTHER=1\n")
    monkeypatch.setitem(Settings.model_config, "env_file", str(file))
    monkeypatch.setenv("VALENCE_HOSTS", "192.168.1.5")
    assert main(["check"]) == 0
    assert capsys.readouterr().err.splitlines() == [
        "VALENCE_ALLOWED_NETWORK is not a setting, so Valence ignores it.",
        "VALENCE_HOSTS is not a setting, so Valence ignores it.",
    ]


def test_every_allowed_time_fits_in_the_longest_deadline() -> None:
    """A value that is allowed must not ask for a deadline that is not."""

    def highest(name: str) -> float:
        return max(getattr(rule, "le", 0.0) for rule in Settings.model_fields[name].metadata)

    settings = Settings(
        sync_settle_seconds=highest("sync_settle_seconds"),
        play_confirm_seconds=highest("play_confirm_seconds"),
        run_deadline_seconds=highest("run_deadline_seconds"),
    )
    # The page and the command wait this long, and a read of Apple Music comes first.
    assert settings.run_deadline_seconds + catalog._REFRESH_SECONDS < cli._SERVICE_SECONDS


@pytest.mark.parametrize(
    ("arguments", "level"),
    [(["rooms"], "WARNING"), (["-v", "rooms"], "INFO"), (["serve"], "ERROR")],
)
def test_how_much_a_command_logs(
    players: FakeHouse, monkeypatch: pytest.MonkeyPatch, arguments: list[str], level: str
) -> None:
    levels: list[str] = []
    monkeypatch.setattr(cli, "configure_logging", lambda level, stream: levels.append(level))
    monkeypatch.setattr(uvicorn, "run", lambda *_args, **_options: None)
    monkeypatch.setenv("VALENCE_LOG_LEVEL", "error")
    main(arguments)
    assert levels == [level]


def test_check_live_shows_a_room_that_is_off(players: FakeHouse, capsys: Output) -> None:
    players.player("Zone Four").down = True
    main(["check", "--live"])
    shown = capsys.readouterr().out
    note = "    Zone Four does not answer, so it would be left out."
    assert f"ok  {SCENE_A} Playlist A\n{note}" in shown
