# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""FastAPI app: the API under /v1 and the built web UI at /."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import GZipMiddleware

from app.api.access import AccessMiddleware
from app.api.answers import error_answer, wants_json
from app.api.routes import router
from app.config.loader import load_config
from app.config.models import ValenceConfig
from app.logging import configure_logging
from app.play.errors import RunFailure
from app.runtime import Runtime, open_runtime
from app.settings import Settings, get_settings

logger = logging.getLogger(__name__)

RuntimeFactory = Callable[[Settings, ValenceConfig], AbstractAsyncContextManager[Runtime]]
_UI_NOT_BUILT = "The web UI is not built. Run `make build`, then reload this page."
_READS = ["GET", "HEAD"]
_TOP_LEVEL_FILES = frozenset({"favicon.svg", "apple-touch-icon.png"})
_POST_ONLY_PREFIXES = ("v1/play/", "v1/actions/", "v1/try/")
_POST_ONLY = (
    "This link plays only when a Shortcut sends it a POST, "
    "so a browser visit or a link preview never starts music."
)
# A scan at boot can find nothing, for example before the firewall lets the replies in.
_EMPTY_SCAN_RETRY_SECONDS = 30.0


async def _background(runtime: Runtime) -> None:
    """Read Apple Music and scan at start and on a timer, so a tap rarely waits for them."""
    is_first = True
    while True:
        try:
            # With known players the list is ready before the scan is. The second read does
            # nothing then, and reads the list through players that the scan just found.
            await runtime.refresh_catalog()
            await runtime.engine.directory.scan(reuse_recent=is_first)
            await runtime.refresh_catalog()
        except Exception:
            logger.exception("background_refresh_failed")
        is_first = False
        await asyncio.sleep(_next_scan_seconds(runtime))


def _next_scan_seconds(runtime: Runtime) -> float:
    """Until a scan finds a room, look again soon instead of after the full interval."""
    interval = runtime.settings.scan_interval_seconds
    if runtime.engine.directory.has_present_rooms:
        return interval
    return min(interval, _EMPTY_SCAN_RETRY_SECONDS)


def create_app(
    settings: Settings, config: ValenceConfig, factory: RuntimeFactory = open_runtime
) -> FastAPI:

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with factory(settings, config) as runtime:
            app.state.runtime = runtime
            await runtime.ensure_rooms()
            task = asyncio.create_task(_background(runtime))
            logger.info("app_started", extra={"rooms": len(runtime.engine.directory.rooms())})
            try:
                yield
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                logger.info("app_stopped")

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    # Added last, so it sees each request first.
    app.add_middleware(
        AccessMiddleware,
        allowed=settings.allowed_network_list(),
        trusted_proxies=settings.trusted_proxy_list(),
        allowed_hosts=settings.allowed_host_names(),
    )
    _add_error_handlers(app)
    app.include_router(router)
    _mount_ui(app, settings.static_dir)
    return app


def _add_error_handlers(app: FastAPI) -> None:
    def answer(
        request: Request, message: str, status: int, headers: dict[str, str] | None = None
    ) -> Response:
        return error_answer(message, status, wants_json=wants_json(request), headers=headers)

    @app.exception_handler(RunFailure)
    async def run_failure(request: Request, exc: RunFailure) -> Response:
        return answer(request, exc.message, exc.status)

    @app.exception_handler(RequestValidationError)
    async def bad_parameter(request: Request, exc: RequestValidationError) -> Response:
        names = sorted({str(error["loc"][-1]) for error in exc.errors()})
        return answer(request, f"The value of {' and '.join(names)} is not valid.", 422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        # The web UI's route takes every GET, so any other method on an unknown path lands here
        # as a 405. Only the play and action links have a method that would work. A POST that
        # lands here has a link that is cut short.
        is_link = request.url.path.lstrip("/").startswith(_POST_ONLY_PREFIXES)
        if exc.status_code == 405 and is_link and request.method != "POST":
            return answer(request, _POST_ONLY, 405, {"Allow": "POST"})
        return answer(request, "Not found", 404)


class BuiltFiles(StaticFiles):
    """The built scripts and styles. A changed file gets a new name, so a copy never goes stale.

    Without this a browser guesses how long a file is fresh, and a reload can wait on the
    server for a script that it already has.
    """

    def __init__(self, directory: Path) -> None:
        # The web UI may be built while the service runs, so the folder can be missing.
        super().__init__(directory=directory, check_dir=False)

    async def check_config(self) -> None:
        """A folder that is not there yet has no files, which answers 404."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _checked_file(path: Path, request: Request) -> Response:
    """A file whose name stays the same, so the browser asks each time whether it changed.
    StaticFiles answers that with an empty 304 when it did not."""
    response = StaticFiles().file_response(path, path.stat(), request.scope)
    response.headers["Cache-Control"] = "no-cache"
    return response


def _mount_ui(app: FastAPI, static_dir: Path) -> None:
    index = static_dir / "index.html"
    app.mount("/assets", BuiltFiles(static_dir / "assets"), name="assets")

    @app.api_route("/{name}", methods=_READS)
    async def top_level(name: str, request: Request) -> Response:
        """The icon files, which browsers and phones ask for by name. Else the page."""
        if name in _TOP_LEVEL_FILES:
            file = static_dir / name
            if file.is_file():
                return _checked_file(file, request)
            raise StarletteHTTPException(404)
        return await ui(name, request)

    @app.api_route("/{path:path}", methods=_READS)
    async def ui(path: str, request: Request) -> Response:
        if path.startswith(_POST_ONLY_PREFIXES):
            raise StarletteHTTPException(405)
        if path.startswith("v1/") or path == "v1":
            raise StarletteHTTPException(404)
        if index.is_file():
            return _checked_file(index, request)
        return PlainTextResponse(_UI_NOT_BUILT, status_code=503)


def build_app() -> FastAPI:
    """Factory for uvicorn's reload, which starts a new process for each change."""
    settings = get_settings()
    configure_logging(settings.log_level)
    return create_app(settings, load_config(settings.config_path))
