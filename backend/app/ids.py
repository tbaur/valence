# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""Random ids for scenes and actions. An id goes in a shortcut URL and never changes."""

from __future__ import annotations

import re
import secrets

# Lowercase letters and digits without the look-alikes l, 1, o, and 0.
ID_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
ID_LENGTH = 8
_LETTERS = "".join(character for character in ID_ALPHABET if character.isalpha())
ID_PATTERN = re.compile(rf"^[{ID_ALPHABET}]{{{ID_LENGTH}}}$")


def new_id() -> str:
    """Starts with a letter, because YAML reads an id of digits alone as a number."""
    rest = "".join(secrets.choice(ID_ALPHABET) for _ in range(ID_LENGTH - 1))
    return secrets.choice(_LETTERS) + rest


def is_valid_id(value: str) -> bool:
    return bool(ID_PATTERN.fullmatch(value))
