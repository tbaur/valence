# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text

"""The documents, the page, and the code say the same thing.

These tests read the documents as text. When one fails, change the document in the same
pull request as the code. CONTRIBUTING.md has the list of what belongs where.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from app.api.access import CROSS_SITE_MESSAGE, DENIED_MESSAGE, HOST_MESSAGE, PROXY_MESSAGE
from app.api.routes import router
from app.apple_music.catalog import PAGE_LIMIT, SECTIONS
from app.cli import _parser
from app.config.models import AddRoomsAction, GroupConfig, SceneConfig
from app.main import _POST_ONLY
from app.play.checks import GroupReport, MemberReport, NowPlaying
from app.play.errors import not_found
from app.play.runs import Run
from app.settings import Settings
from app.state import RoomRecord

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = {f"VALENCE_{name.upper()}": field for name, field in Settings.model_fields.items()}
# Their defaults are paths in the checkout, which the documents describe in words.
PATHS = {"VALENCE_CONFIG_PATH", "VALENCE_STATE_PATH", "VALENCE_STATIC_DIR"}


def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def as_text(value: object) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def test_every_setting_is_in_the_server_guide_with_its_default() -> None:
    rows = dict(re.findall(r"^\| `(VALENCE_\w+)` \| ([^|]+) \|", read("docs/server.md"), re.M))
    assert rows.keys() == SETTINGS.keys()
    for name, field in SETTINGS.items():
        if name not in PATHS:
            assert rows[name] == (f"`{as_text(field.default)}`" if field.default else "empty"), name


def test_every_number_in_the_server_guide_has_its_range() -> None:
    guide = read("docs/server.md")
    for name, field in SETTINGS.items():
        lowest = next((rule.ge for rule in field.metadata if hasattr(rule, "ge")), None)
        highest = next((rule.le for rule in field.metadata if hasattr(rule, "le")), None)
        if lowest is not None and highest is not None:
            ends = f"From {float(lowest):.15g} to {float(highest):.15g}. |"
            assert re.search(rf"^\| `{name}` .*{re.escape(ends)}$", guide, re.M), name


def test_every_setting_is_in_the_example_with_its_default() -> None:
    lines = re.findall(r"^(# )?(VALENCE_\w+)=(.*)$", read(".env.example"), re.M)
    assert {name for _, name, _ in lines} == SETTINGS.keys()
    # These show how to write a value, because the default is empty.
    shown = PATHS | {"VALENCE_ALLOWED_NETWORKS", "VALENCE_ALLOWED_HOSTS", "VALENCE_PLAYERS"}
    for _, name, value in lines:
        if name not in shown:
            assert value == as_text(SETTINGS[name].default), name


def test_the_example_settings_can_be_used(monkeypatch: pytest.MonkeyPatch) -> None:
    text = re.sub(r"^# (?=VALENCE_)", "", read(".env.example"), flags=re.M)
    for name, value in re.findall(r"^(VALENCE_\w+)=(.+)$", text, re.M):
        monkeypatch.setenv(name, value)
    settings = Settings(_env_file=None)  # type: ignore[call-arg] # pydantic-settings takes it
    assert settings.allowed_host_names() == {"valence.example.com"}
    assert len(settings.player_list()) == 2


def test_every_route_is_in_the_api_document() -> None:
    documented = set(re.findall(r"^\| `(GET|POST) (/v1/[^`?]+)", read("docs/api.md"), re.M))
    routes = {
        (method, re.sub(r"\{item_id\}", "{id}", route.path))
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in (route.methods or set()) - {"HEAD"}
    }
    assert documented == routes


def test_every_field_of_an_answer_is_in_the_api_document() -> None:
    document = read("docs/api.md")
    fields = {
        *GroupReport.__dataclass_fields__,
        *MemberReport.__dataclass_fields__,
        *NowPlaying.__dataclass_fields__,
        *(name for name in Run.__dataclass_fields__ if not name.startswith("_")),
        *RoomRecord.model_fields,
        *SceneConfig.model_fields,
    }
    types = read("frontend/src/api/types.ts")
    for interface in ("Scene", "SceneCheck", "Source", "SourceList"):
        body = re.search(rf"^export interface {interface} \{{\n(.*?)^\}}", types, re.M | re.S)
        assert body is not None
        fields |= set(re.findall(r"^  (\w+)\??:", body[1], re.M))
    for name in fields:
        assert f"`{name}`" in document, name


def test_every_command_is_in_the_server_guide() -> None:
    commands = next(a for a in _parser()._actions if isinstance(a.choices, dict)).choices
    assert isinstance(commands, dict)
    guide = read("docs/server.md")
    for name in commands:
        assert f"`valence {name}" in guide, name


def test_every_config_key_is_in_the_reference() -> None:
    reference = read("docs/config.md")
    for model in (GroupConfig, SceneConfig):
        for name in model.model_fields:
            assert f"| `{name}`" in reference or f"| `{name}." in reference, name
    for action in ("add-rooms", "remove-rooms", "stop-all", "break-all"):
        assert f"| `{action}` |" in reference
    assert set(AddRoomsAction.model_fields) == {"name", "do", "group", "rooms"}


LINK_MESSAGES = [
    _POST_ONLY,
    not_found().message,
    DENIED_MESSAGE,
    CROSS_SITE_MESSAGE,
    HOST_MESSAGE,
    PROXY_MESSAGE,
    "Not found",
]


@pytest.mark.parametrize("name", ["docs/shortcuts.md", "frontend/src/components/ShortcutsPage.tsx"])
def test_the_help_for_a_notification_quotes_the_real_message(name: str) -> None:
    """Somebody searches for the words on their phone. A long one may be cut with an ellipsis."""
    text = read(name)
    shown = [cut.strip() for cut in re.findall(r"[^|'\"\n]{12,}…", text)]
    for message in LINK_MESSAGES:
        assert message in text or any(message.startswith(cut[:-1]) for cut in shown), message


def test_the_sample_failures_on_the_page_are_real() -> None:
    page = read("frontend/src/components/ShortcutsPage.tsx")
    first, last = page.index("function sceneTarget"), page.index("export function ShortcutsPage")
    samples = re.findall(r"['`]([A-Z$][^'`]*\.)['`]", page[first:last])
    code = "".join(path.read_text("utf-8") for path in (ROOT / "backend/app").rglob("*.py"))
    assert len(samples) >= 3
    for sample in samples:
        for part in re.split(r"\$\{.*?\}", sample):
            assert part.strip(" .,") in code, sample


def test_the_troubleshooting_guide_quotes_real_messages() -> None:
    code = "".join(
        path.read_text(encoding="utf-8")
        for folder, pattern in (("backend/app", "*.py"), ("frontend/src", "*.ts*"))
        for path in (ROOT / folder).rglob(pattern)
    )
    code = re.sub(r'"\s*\n\s*f?"', "", code)
    guide = read("docs/troubleshooting.md")
    quoted = re.findall(r"^\| `([^`]+)` \|", guide, re.M)
    assert len(quoted) > 10
    for message in quoted:
        for part in message.split("…"):
            assert part.strip(" .,") in code, message
    assert f"more than {PAGE_LIMIT} pages" in guide


@pytest.mark.parametrize(
    ("interface", "fields"),
    [
        ("GroupReport", set(GroupReport.__dataclass_fields__)),
        ("Run", {name for name in Run.__dataclass_fields__ if not name.startswith("_")}),
        ("Room", set(RoomRecord.model_fields)),
        ("ConfigScene", {"id", *SceneConfig.model_fields}),
        ("ConfigGroup", {"key", *GroupConfig.model_fields}),
    ],
)
def test_the_page_knows_the_fields_that_the_api_sends(interface: str, fields: set[str]) -> None:
    types = read("frontend/src/api/types.ts")
    body = re.search(rf"^export interface {interface} \{{\n(.*?)^\}}", types, re.M | re.S)
    assert body is not None
    known = set(re.findall(r"^  (\w+)\??:", body[1], re.M))
    # The page leaves out what it does not show about a room.
    assert known <= fields if interface == "Room" else known == fields


def test_the_page_has_words_for_each_list() -> None:
    labels = read("frontend/src/lib/format.ts")
    for section in SECTIONS:
        assert re.search(rf"^  '?{section.category}'?: '", labels, re.M), section.category


def test_links_between_documents_lead_somewhere() -> None:
    documents = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md"), *ROOT.glob(".github/**/*.md")]
    assert len(documents) > 8
    for document in documents:
        for target in re.findall(r"\]\((?!https?:)([^)\s]+)\)", document.read_text("utf-8")):
            name, _, anchor = target.partition("#")
            file = (document.parent / name).resolve() if name else document
            assert file.exists(), f"{document.name}: {target}"
            if anchor:
                headings = re.findall(r"^#+ (.+)$", file.read_text("utf-8"), re.M)
                slugs = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}
                assert anchor in slugs, f"{document.name}: {target}"


def test_versions_are_the_same_everywhere() -> None:
    readme, contributing = read("README.md"), read("CONTRIBUTING.md")
    python = re.search(r'requires-python = ">=([\d.]+)"', read("backend/pyproject.toml"))
    node = re.search(r'"node": ">=(\d+)"', read("frontend/package.json"))
    assert python is not None and node is not None
    for text in (readme, contributing):
        assert f"Python {python[1]} or newer" in text
        assert f"Node.js {node[1]} or newer" in text
    assert read(".nvmrc").strip().lstrip("v").split(".")[0] == node[1]
    assert f'"{python[1]}"' in read(".github/workflows/test.yml")


def test_every_source_file_starts_with_the_license_header() -> None:
    header = re.compile(
        r"Copyright \(c\) 20\d\d tbaur\W+"
        r"Licensed under the Apache License, Version 2\.0\W+"
        r"See LICENSE file for full license text"
    )
    kinds = {".py", ".ts", ".tsx", ".js", ".css", ".html", ".sh"}
    folders = ("backend/app", "backend/tests", "frontend/src", "frontend/tests")
    files = [path for folder in folders for path in (ROOT / folder).rglob("*")]
    files += [*(ROOT / "backend").glob("*"), *(ROOT / "frontend").glob("*")]
    sources = [path for path in files if path.suffix in kinds]
    assert len(sources) > 90
    assert [str(path) for path in sources if not header.search(path.read_text("utf-8")[:400])] == []
