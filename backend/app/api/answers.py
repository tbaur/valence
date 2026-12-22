# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""How a request that failed is answered: one line of text, or JSON when asked for it."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.logging import request_id_var


def wants_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def error_answer(
    message: str, status: int, *, wants_json: bool, headers: dict[str, str] | None = None
) -> Response:
    """A Shortcut shows the text as it is. The page reads ``message`` from the JSON."""
    if not wants_json:
        return PlainTextResponse(message, status_code=status, headers=headers)
    content = {"message": message, "code": status, "request_id": request_id_var.get()}
    return JSONResponse(content, status_code=status, headers=headers)
