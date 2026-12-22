# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Routes under /v1. A GET never plays, scans, or reads more than it must, because any
web page can make a browser send one."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from app import __version__
from app.api.answers import wants_json
from app.apple_music.catalog import Snapshot, Source, SourceKind
from app.config.models import SourceRef, ValenceConfig
from app.ids import is_valid_id
from app.logging import request_id_var
from app.play.actions import run_action
from app.play.checks import check_scene, group_report, scene_health
from app.play.errors import not_found, source_not_listed
from app.play.runs import Run
from app.runtime import Runtime

router = APIRouter(prefix="/v1")
_MAX_QUERY = 100


def get_runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


@router.post("/play/{item_id}")
async def play(item_id: str, request: Request, runtime: RuntimeDep) -> Response:
    return await _run(request, lambda rid: runtime.engine.play_scene(_checked(item_id), rid))


@router.post("/actions/{item_id}")
async def action(item_id: str, request: Request, runtime: RuntimeDep) -> Response:
    return await _run(request, lambda rid: run_action(runtime.engine, _checked(item_id), rid))


@router.post("/try/{kind}/{source_id}")
async def try_source(
    kind: str,
    source_id: str,
    request: Request,
    runtime: RuntimeDep,
    group: Annotated[str, Query(max_length=_MAX_QUERY)] = "",
) -> Response:
    """Play a listed source in a group, so the Sources page can try it before it is a scene."""
    try:
        ref = SourceRef.model_validate({"kind": kind, "id": source_id})
    except ValidationError:
        raise source_not_listed() from None
    engine = runtime.engine
    group_key = group or next(iter(engine.config.groups), "")
    return await _run(request, lambda rid: engine.try_source(ref, group_key, rid))


@router.get("/scenes")
async def scenes(runtime: RuntimeDep) -> list[dict[str, Any]]:
    engine = runtime.engine
    if not engine.catalog.snapshot.sections:
        # Right after a start, the background read may not have finished yet.
        await runtime.refresh_catalog()
    return [scene_health(engine, sid, scene) for sid, scene in engine.config.scenes.items()]


@router.post("/scenes/{item_id}/check")
async def scene_check(item_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    if item_id not in runtime.engine.config.scenes:
        raise not_found()
    return await check_scene(runtime.engine, item_id)


@router.get("/groups")
async def groups(runtime: RuntimeDep) -> list[dict[str, Any]]:
    engine = runtime.engine
    reports = await asyncio.gather(*(group_report(engine, key) for key in engine.config.groups))
    return [report.to_dict() for report in reports]


@router.get("/config")
async def config(runtime: RuntimeDep) -> dict[str, Any]:
    """The config as Valence loaded it. Asks no player."""
    loaded = runtime.engine.config
    return {
        "groups": [
            {"key": key, "leaders": group.leaders, "rooms": group.rooms}
            for key, group in loaded.groups.items()
        ],
        "scenes": [
            {"id": scene_id, **scene.model_dump()} for scene_id, scene in loaded.scenes.items()
        ],
        "actions": _actions(loaded),
    }


@router.get("/rooms")
async def rooms(runtime: RuntimeDep) -> dict[str, Any]:
    return _room_list(runtime)


@router.post("/rooms/scan")
async def scan_rooms(runtime: RuntimeDep) -> dict[str, Any]:
    await runtime.engine.directory.scan()
    return _room_list(runtime)


@router.get("/sources")
async def sources(
    runtime: RuntimeDep,
    kind: SourceKind | None = None,
    q: Annotated[str, Query(max_length=_MAX_QUERY)] = "",
) -> dict[str, Any]:
    return _source_list(runtime, await runtime.refresh_catalog(), kind, q)


@router.post("/sources/refresh")
async def refresh_sources(runtime: RuntimeDep) -> dict[str, Any]:
    if not runtime.engine.catalog_readers():
        # No player is known yet, so look for some first.
        await runtime.engine.directory.scan()
    return _source_list(runtime, await runtime.refresh_catalog(force=True))


@router.get("/actions")
async def actions(runtime: RuntimeDep) -> list[dict[str, Any]]:
    return _actions(runtime.engine.config)


@router.get("/runs")
async def runs(runtime: RuntimeDep) -> list[dict[str, Any]]:
    return runtime.engine.runs.recent()


@router.api_route("/healthz", methods=["GET", "HEAD"])
async def healthz() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.api_route("/readyz", methods=["GET", "HEAD"])
async def readyz(runtime: RuntimeDep) -> JSONResponse:
    ready = runtime.engine.directory.has_rooms
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"status": "ready" if ready else "no rooms found yet"},
    )


def _checked(item_id: str) -> str:
    if not is_valid_id(item_id):
        raise not_found()
    return item_id


async def _run(request: Request, work: Callable[[str], Awaitable[Run]]) -> Response:
    """204 on success, or the run as JSON when the client asks for it. A failure is
    answered by the app's handler for RunFailure."""
    run = await work(request_id_var.get())
    return JSONResponse(run.to_dict()) if wants_json(request) else Response(status_code=204)


def _actions(config: ValenceConfig) -> list[dict[str, Any]]:
    return [{"id": item_id, **item.model_dump()} for item_id, item in config.actions.items()]


def _room_list(runtime: Runtime) -> dict[str, Any]:
    return {"rooms": [room.model_dump() for room in runtime.engine.directory.rooms()]}


def _source_list(
    runtime: Runtime, snapshot: Snapshot, kind: SourceKind | None = None, q: str = ""
) -> dict[str, Any]:
    needle = q.strip().lower()
    found = [
        _source_dict(source)
        for source in snapshot.sources
        if (kind is None or source.kind == kind) and (not needle or needle in source.name.lower())
    ]
    return {
        "sources": found,
        "failed_sections": snapshot.failed_sections,
        "cut_sections": snapshot.cut_sections,
        # An empty list means something else when there was no player to ask.
        "has_players": bool(runtime.engine.catalog_readers()),
    }


def _source_dict(source: Source) -> dict[str, str]:
    return {
        "kind": source.kind,
        "id": source.id,
        "name": source.name,
        "subtitle": source.subtitle,
        "category": source.category,
        "image": source.image,
    }
