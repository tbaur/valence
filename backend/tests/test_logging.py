# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""One JSON object on each line of the log."""

from __future__ import annotations

import ast
import io
import json
import logging
from pathlib import Path

import pytest

from app.logging import _EXTRA_FIELDS, configure_logging, request_id_var


def test_a_log_line_is_json_with_its_fields_and_request() -> None:
    root = logging.getLogger()
    saved = (root.level, list(root.handlers))
    stream = io.StringIO()
    token = request_id_var.set("abc123")
    try:
        configure_logging("INFO", stream)
        logger = logging.getLogger("app.test")
        logger.debug("too quiet")
        logger.warning("failed", extra={"outcome": "http_status", "detail": "503"})
        with pytest.raises(RuntimeError):
            try:
                raise RuntimeError("why")
            except RuntimeError:
                logger.exception("broke")
                raise
    finally:
        request_id_var.reset(token)
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]
    failed, broke = (json.loads(line) for line in stream.getvalue().splitlines())
    assert failed.pop("ts").endswith("+00:00")
    assert failed == {
        "level": "WARNING",
        "logger": "app.test",
        "msg": "failed",
        "request_id": "abc123",
        "outcome": "http_status",
        "detail": "503",
    }
    assert "RuntimeError: why" in broke["exc_info"]


def test_every_field_that_the_code_logs_is_written() -> None:
    app = Path(__file__).resolve().parents[1] / "app"
    calls = [
        node.value
        for path in app.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text("utf-8")))
        if isinstance(node, ast.keyword) and node.arg == "extra"
    ]
    fields = [key for call in calls if isinstance(call, ast.Dict) for key in call.keys]
    used = {str(key.value) for key in fields if isinstance(key, ast.Constant)}
    assert used and used <= set(_EXTRA_FIELDS)
