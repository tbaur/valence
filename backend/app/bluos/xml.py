# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""XML parsing for player responses, with limits on size, depth, and element count.

A document that declares a DOCTYPE is refused as soon as the parser meets it, in
any encoding. Without one there are no entities to expand and nothing to fetch.
The limits apply while parsing, so a document that breaks one is never built.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from xml.parsers import expat

_MAX_ATTRIBUTES = 200
# The longest name or title that Valence keeps. Real ones are far shorter, and any device on
# the network can send one that would fill the state file and the log.
MAX_TEXT_LENGTH = 500
# A link: scheme, optional user info, then address and path up to a query or fragment. The
# user info ends at the last @, because a password can hold one. The scheme has a longest
# length, because without one a long text with no link in it takes minutes to search.
_LINK = re.compile(r"\b([a-z][a-z0-9+.-]{0,31}://)(?:[^\s/?#]*@)?([^\s?#]*)\S*", re.IGNORECASE)


@dataclass(frozen=True)
class XmlLimits:
    max_size: int
    max_depth: int
    max_elements: int


class _Refused(ValueError):
    """The document has a DOCTYPE or breaks a limit."""


def parse_xml(data: bytes, limits: XmlLimits) -> ET.Element | None:
    """Parse a player response, or return None when it is empty, malformed, or refused."""
    if not data.strip() or len(data) > limits.max_size:
        return None
    try:
        return _LimitedTree(limits).parse(data)
    except (expat.ExpatError, ValueError, LookupError):
        # ValueError and LookupError also come from an encoding that expat cannot read.
        return None


class _LimitedTree:
    def __init__(self, limits: XmlLimits) -> None:
        self._limits = limits
        self._builder = ET.TreeBuilder()
        self._depth = 0
        self._count = 0

    def parse(self, data: bytes) -> ET.Element:
        parser = expat.ParserCreate()
        parser.buffer_text = True
        parser.StartDoctypeDeclHandler = self._refuse_doctype
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._builder.data
        parser.Parse(data, True)
        return self._builder.close()

    def _refuse_doctype(self, *_declaration: object) -> None:
        raise _Refused("the document has a DOCTYPE")

    def _start(self, tag: str, attributes: dict[str, str]) -> None:
        self._count += 1
        limits = self._limits
        if self._depth >= limits.max_depth or self._count > limits.max_elements:
            raise _Refused("the document is too deep or has too many elements")
        if len(attributes) > _MAX_ATTRIBUTES:
            raise _Refused("an element has too many attributes")
        self._depth += 1
        self._builder.start(tag, attributes)

    def _end(self, tag: str) -> None:
        self._depth -= 1
        self._builder.end(tag)


def error_message(root: ET.Element) -> str:
    """The text of a player error document, with its whitespace squeezed.

    The text can sit in the element itself or in children. Seen live from a failed
    Apple Music call: ``<error service="AppleMusic"><message>...</message></error>``.
    """
    return clean_links(" ".join(" ".join(root.itertext()).split()))


def clean_links(text: str) -> str:
    """Text that is safe to log: a link keeps its address and path and loses its user
    info, query, and fragment, which can carry a token."""
    return _LINK.sub(r"\1\2", text)


def short_text(text: str | None) -> str:
    """A name or a title from a player, cut when it is too long to be a real one."""
    return (text or "").strip()[:MAX_TEXT_LENGTH]


def child_text(element: ET.Element, tag: str) -> str:
    return (element.findtext(tag) or "").strip()


def attribute(element: ET.Element, name: str) -> str:
    return element.get(name, "").strip()
