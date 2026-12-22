# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""A run that cannot finish. The message is one sentence that a person can read."""

from __future__ import annotations


class RunFailure(Exception):
    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


def not_found() -> RunFailure:
    return RunFailure(404, "This shortcut's link is not in the Valence config.")


def source_not_listed() -> RunFailure:
    return RunFailure(404, "This source is no longer listed. Read the list again.")


def group_not_found(group_key: str) -> RunFailure:
    if not group_key:
        return RunFailure(404, "The Valence config has no groups.")
    return RunFailure(404, f"The Valence config has no group named {group_key}.")
