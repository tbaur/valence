# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The link that plays an album, with the album taken out.

Players list only the albums in Recently Added. To play one that has left it, Valence
remembers what such a link looks like and puts the album's id into it.
"""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode

_PLACEHOLDER = "{albumid}"
# The query names of a Play now link for an album. Anything else is left out.
_NAMES = frozenset({"albumid", "playnow", "service", "shuffle", "where", "clear"})
_MAX_LENGTH = 2000


def template_from(link: str, album_id: str) -> str | None:
    """The link with its album id taken out, or None when it does not play that album."""
    template = _with_album(link, album_id, _PLACEHOLDER)
    return template if template is not None and len(template) <= _MAX_LENGTH else None


def fill(template: str, album_id: str) -> str | None:
    """The link that plays this album, or None when ``template`` is not a template."""
    return _with_album(template, _PLACEHOLDER, album_id)


def is_template(value: object) -> bool:
    """True for exactly what ``template_from`` returns, so a saved one can be trusted."""
    return isinstance(value, str) and template_from(value, _PLACEHOLDER) == value


def _with_album(link: str, expected: str, replacement: str) -> str | None:
    base, _, query = link.partition("?")
    pairs = [
        (name, value) for name, value in parse_qsl(query, keep_blank_values=True) if name in _NAMES
    ]
    albums = {value for name, value in pairs if name == "albumid"}
    services = {value for name, value in pairs if name == "service"}
    if base != "/Add" or albums != {expected} or not services <= {"AppleMusic"}:
        return None
    filled = [(name, replacement if name == "albumid" else value) for name, value in pairs]
    return f"{base}?{urlencode(filled, safe='{}')}"
