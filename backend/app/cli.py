# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The `valence` command: serve, check, and drive scenes and actions from a shell.

Only one process may own the state file. While the service runs, `play` and `action` ask
it to do the work, and the other commands read the state without writing it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from ipaddress import ip_address
from pathlib import Path

import httpx
from pydantic import ValidationError

from app.config.loader import ConfigError, load_config
from app.config.models import ValenceConfig
from app.ids import new_id
from app.logging import configure_logging
from app.play.actions import run_action
from app.play.checks import check_scene
from app.play.errors import RunFailure
from app.play.runs import Run
from app.runtime import Runtime, open_runtime
from app.settings import Settings, get_settings, unknown_settings
from app.state import StateInUseError, own_state

EXIT_PROBLEMS = 1
EXIT_CONFIG = 2
EXIT_INTERRUPTED = 130
# How long a stop waits for a running tap. launchd and systemd wait longer than this.
_SHUTDOWN_SECONDS = 10
# Longer than the library read and the longest tap together, so the service answers first.
_SERVICE_SECONDS = 150.0
_NO_PLAYERS = (
    "No BluOS players were found. This computer must be on their network, and its firewall must "
    "let in UDP port 11430. See docs/troubleshooting.md."
)

Command = Callable[[Runtime, argparse.Namespace], Awaitable[int]]


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(_parser().parse_args(argv))
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


def _run(args: argparse.Namespace) -> int:
    command: str = args.command or "serve"
    if command == "new-id":
        print(new_id())
        return 0
    try:
        settings = get_settings()
    except ValidationError as exc:
        return _refuse(*(_setting_problem(error["loc"], error["msg"]) for error in exc.errors()))
    is_serving = command == "serve"
    is_quiet = not is_serving and not args.verbose
    configure_logging(
        "WARNING" if is_quiet else settings.log_level if is_serving else "INFO",
        stream=sys.stdout if is_serving else sys.stderr,
    )
    for name in unknown_settings():
        print(f"{name} is not a setting, so Valence ignores it.", file=sys.stderr)
    try:
        config = load_config(settings.config_path)
    except ConfigError as exc:
        is_first_config = not settings.config_path.exists()
        if command != "rooms" or not is_first_config:
            problems = [f"{settings.config_path}: {problem}" for problem in exc.problems]
            if command != "rooms":
                return _refuse(*problems)
            print("\n".join(problems), file=sys.stderr)
        # `rooms` runs without a config, because people use its output to write one. The rooms
        # to keep are not known then, so none is forgotten.
        config = None
    if is_serving and config is not None:
        return _serve(settings, config, reload=getattr(args, "reload", False))
    if command == "check" and not args.live:
        print(f"{settings.config_path}: config is valid")
        return 0
    try:
        with own_state(settings.state_path) as is_owner:
            if not is_owner and command in _SERVICE_PATHS:
                # The service may run as another user, so ask it. If it does not answer, run here.
                code = _ask_service(settings, f"{_SERVICE_PATHS[command]}/{args.id}")
                if code is not None:
                    return code
            return asyncio.run(
                _with_runtime(command, args, settings, config, read_only=not is_owner)
            )
    except StateInUseError:
        if command in _SERVICE_PATHS:
            code = _ask_service(settings, f"{_SERVICE_PATHS[command]}/{args.id}")
            if code is None:
                base = _service_address(settings)
                print(f"Another Valence runs, but not at {base}.", file=sys.stderr)
            return EXIT_PROBLEMS if code is None else code
        return asyncio.run(_with_runtime(command, args, settings, config, read_only=True))


def _refuse(*problems: str) -> int:
    print("\n".join(problems), file=sys.stderr)
    return EXIT_CONFIG


def _setting_problem(loc: tuple[int | str, ...], message: str) -> str:
    text = message.removeprefix("Value error, ")
    return f"VALENCE_{str(loc[0]).upper()}: {text}" if loc else text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="valence")
    parser.add_argument("-v", "--verbose", action="store_true", help="log at INFO")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="run the web service (the default)")
    serve.add_argument("--reload", action="store_true", help="for development: restart on changes")
    commands.add_parser("new-id", help="print a fresh id for a scene or action")
    check = commands.add_parser("check", help="check the config, and with --live the players")
    check.add_argument("--live", action="store_true", help="also read every room and source")
    commands.add_parser("rooms", help="scan the network and list the rooms")
    sources = commands.add_parser(
        "sources", help="list Apple Music playlists, albums, and stations"
    )
    sources.add_argument("--kind", choices=["playlist", "album", "station"])
    for name in ("play", "action"):
        sub = commands.add_parser(name, help=f"run a {'scene' if name == 'play' else name} by id")
        sub.add_argument("id")
    return parser


def _serve(settings: Settings, config: ValenceConfig, *, reload: bool) -> int:
    import uvicorn

    from app.main import create_app

    try:
        with own_state(settings.state_path):
            uvicorn.run(
                "app.main:build_app" if reload else create_app(settings, config),
                factory=reload,
                reload=reload,
                reload_dirs=[str(Path(__file__).parent)] if reload else None,
                host=settings.host,
                port=settings.port,
                log_config=None,
                proxy_headers=False,
                server_header=False,
                timeout_graceful_shutdown=_SHUTDOWN_SECONDS,
            )
    except StateInUseError:
        return _refuse(f"{settings.state_path}: another Valence is running with this state file")
    except SystemExit:
        # uvicorn has logged why it could not start, for example that the port is in use.
        return EXIT_PROBLEMS
    return 0


async def _with_runtime(
    command: str,
    args: argparse.Namespace,
    settings: Settings,
    config: ValenceConfig | None,
    *,
    read_only: bool,
) -> int:
    async with open_runtime(settings, config, read_only=read_only) as runtime:
        await runtime.ensure_rooms()
        return await _COMMANDS[command](runtime, args)


def _ask_service(settings: Settings, path: str) -> int | None:
    """Have the running service do it. Two processes on one state file lose each other's
    changes, and only the service knows which groups are busy. None when it does not answer."""
    try:
        response = httpx.post(
            f"{_service_address(settings)}{path}",
            headers={"accept": "application/json"},
            timeout=_SERVICE_SECONDS,
            trust_env=False,
        )
    except httpx.ConnectError:
        return None
    except httpx.HTTPError as exc:
        print(f"The running Valence did not finish: {type(exc).__name__}.", file=sys.stderr)
        return EXIT_PROBLEMS
    try:
        answer = response.json()
    except ValueError:
        answer = {"message": response.text.strip()}
    if response.is_success:
        print(json.dumps(answer, indent=2))
        return 0
    message = answer.get("message") if isinstance(answer, dict) else None
    print(message or f"Valence answered {response.status_code}.", file=sys.stderr)
    return EXIT_PROBLEMS


def _service_address(settings: Settings) -> str:
    return f"http://{_reachable(settings.host)}:{settings.port}"


def _reachable(host: str) -> str:
    """The address to call for a service that listens on ``host``."""
    if host == "localhost":
        return host
    address = ip_address(host)
    if address.is_unspecified:
        return "127.0.0.1" if address.version == 4 else "[::1]"
    return host if address.version == 4 else f"[{host}]"


async def _check(runtime: Runtime, _args: argparse.Namespace) -> int:
    engine = runtime.engine
    if not engine.config.scenes:
        print("The config has no scenes to check.")
        return 0
    await engine.directory.scan(reuse_recent=True)
    # Read once for all scenes. A large library takes seconds.
    await runtime.refresh_catalog(force=True)
    problems = 0
    for scene_id, scene in engine.config.scenes.items():
        result = await check_scene(engine, scene_id, is_new_read=False)
        mark = "ok " if result["ok"] else "BAD"
        print(f"{mark} {scene_id} {scene.name}")
        for line in (*result["problems"], *result["notes"]):
            print(f"    {line}")
        problems += 0 if result["ok"] else 1
    return EXIT_PROBLEMS if problems else 0


async def _rooms(runtime: Runtime, _args: argparse.Namespace) -> int:
    rooms = await runtime.engine.directory.scan(reuse_recent=True)
    for room in rooms:
        flag = "  (missing)" if room.missing else ""
        print(f"{room.name:32} {room.ip}:{room.port}  {room.model}{flag}")
    if all(room.missing for room in rooms):
        print(_NO_PLAYERS, file=sys.stderr)
        return EXIT_PROBLEMS
    return 0


async def _sources(runtime: Runtime, args: argparse.Namespace) -> int:
    if not runtime.engine.catalog_readers():
        print(_NO_PLAYERS, file=sys.stderr)
        return EXIT_PROBLEMS
    snapshot = await runtime.refresh_catalog()
    for source in snapshot.sources:
        if args.kind and source.kind != args.kind:
            continue
        print(f"{source.kind:8} {source.category:14} {source.id:28} {source.name}")
    for section in snapshot.failed_sections:
        print(f"could not read {section}", file=sys.stderr)
    for section in snapshot.cut_sections:
        print(f"{section} is longer than Valence reads, so some are not listed", file=sys.stderr)
    return EXIT_PROBLEMS if snapshot.failed_sections or snapshot.cut_sections else 0


async def _play(runtime: Runtime, args: argparse.Namespace) -> int:
    return await _report(lambda: runtime.engine.play_scene(args.id))


async def _action(runtime: Runtime, args: argparse.Namespace) -> int:
    return await _report(lambda: run_action(runtime.engine, args.id))


async def _report(work: Callable[[], Awaitable[Run]]) -> int:
    try:
        run = await work()
    except RunFailure as failure:
        print(failure.message, file=sys.stderr)
        return EXIT_PROBLEMS
    print(json.dumps(run.to_dict(), indent=2))
    return 0


_COMMANDS: dict[str, Command] = {
    "check": _check,
    "rooms": _rooms,
    "sources": _sources,
    "play": _play,
    "action": _action,
}
_SERVICE_PATHS = {"play": "/v1/play", "action": "/v1/actions"}


if __name__ == "__main__":
    sys.exit(main())
