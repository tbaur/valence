# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""A record of each tap. The last 25 stay in the state file. The log has the rest."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from app.state import MAX_STORED_RUNS, RunRecord, StateStore

RunKind = Literal["scene", "action", "try"]
SourceKind = Literal["", "playlist", "station", "album"]


@dataclass
class Run:
    kind: RunKind
    target_id: str
    name: str
    request_id: str = "-"
    started_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat(timespec="milliseconds")
    )
    ok: bool = False
    message: str = ""
    leader: str = ""
    steps: list[str] = field(default_factory=list)
    down: list[str] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    duration_ms: int = 0
    group: str = ""
    source_kind: SourceKind = ""
    _started: float = field(default_factory=time.monotonic, repr=False)

    def step(self, text: str) -> None:
        self.steps.append(text)

    def finish(self, ok: bool, message: str) -> None:
        self.ok = ok
        self.message = message
        self.duration_ms = int((time.monotonic() - self._started) * 1000)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        del data["_started"]
        return data

    def to_record(self) -> RunRecord:
        return RunRecord.model_validate(self.to_dict())


class RunLog:
    def __init__(self, store: StateStore) -> None:
        self._store = store
        saved = (Run(**record.model_dump()) for record in store.runs())
        self._runs = deque(saved, maxlen=MAX_STORED_RUNS)

    def add(self, run: Run) -> None:
        """Remember the tap. A failure to write it does not change the tap's result."""
        self._runs.appendleft(run)
        self._store.replace_runs([item.to_record() for item in self._runs])

    def recent(self) -> list[dict[str, Any]]:
        return [run.to_dict() for run in self._runs]
