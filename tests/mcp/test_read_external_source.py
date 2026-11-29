"""`read_external_source`: public GitHub and Drive links read as untrusted text."""

import dataclasses
from typing import Any

from app.interfaces.mcp.constants import SCOPES_BY_SERVER
from app.shared.contracts.external_sources import (
    ExternalSourceNotAllowedError,
    SourceEntry,
    SourceFile,
    SourceListing,
    clean_path,
)
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

import pytest

REPO = "https://github.com/owner/repo"


class FakeReader:
    """Records calls; returns fixed listings and files."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.text = "print('hi')\n"

    async def list_repo(
        self, url: str, *, ref: str | None = None, path: str | None = None
    ) -> SourceListing:
        self.calls.append(("list", url, path))
        entry = SourceEntry(
            name="main.py",
            path="src/main.py",
            kind="file",
            url=f"{REPO}/blob/HEAD/src/main.py",
            size=12,
        )
        return SourceListing(source="owner/repo", entries=(entry,))

    async def read_file(
        self, url: str, *, path: str | None = None, ref: str | None = None
    ) -> SourceFile:
        self.calls.append(("read", url, path))
        return SourceFile(
            name="main.py",
            url=url,
            source="owner/repo",
            content_type="text/x-python",
            text=self.text,
        )


@pytest.fixture
def reader(world: World, monkeypatch: pytest.MonkeyPatch) -> FakeReader:
    fake = FakeReader()
    original = world.deps

    def deps(**kwargs: Any) -> Any:  # noqa: ANN401
        return dataclasses.replace(original(**kwargs), external_sources=fake)

    monkeypatch.setattr(world, "deps", deps)
    return fake


async def test_repository_link_returns_a_listing(
    world: World, reader: FakeReader
) -> None:
    token, _ = world.connector_token("lms", *SCOPES_BY_SERVER["lms"])
    async with world.session("lms", token) as session:
        data = data_of(await call(session, "read_external_source", url=REPO))

    assert data["entries"][0]["path"] == "src/main.py"
    assert data["truncated"] is False
    assert "entries[].name" in data["untrusted_fields"]
    assert reader.calls == [("list", REPO, None)]


async def test_file_path_returns_text(world: World, reader: FakeReader) -> None:
    token, _ = world.connector_token("lms", *SCOPES_BY_SERVER["lms"])
    async with world.session("lms", token) as session:
        data = data_of(
            await call(session, "read_external_source", url=REPO, path="src/main.py")
        )

    assert data["text"] == "print('hi')\n"
    assert data["mime"] == "text/x-python"
    assert data["truncated"] is False
    assert reader.calls == [("read", REPO, "src/main.py")]


async def test_long_text_is_cut_and_flagged(world: World, reader: FakeReader) -> None:
    reader.text = "x" * 70_000
    token, _ = world.connector_token("lms", *SCOPES_BY_SERVER["lms"])
    async with world.session("lms", token) as session:
        data = data_of(
            await call(session, "read_external_source", url=REPO, path="a.txt")
        )

    assert data["truncated"] is True
    assert len(data["text"]) <= 60_001


async def test_foreign_host_is_refused_before_the_reader(
    world: World, reader: FakeReader
) -> None:
    token, _ = world.connector_token("lms", *SCOPES_BY_SERVER["lms"])
    async with world.session("lms", token) as session:
        result = await call(
            session, "read_external_source", url="https://evil.example/x"
        )

    assert result.isError, text_of(result)
    assert reader.calls == []


async def test_scope_is_required(world: World, reader: FakeReader) -> None:
    token, _ = world.connector_token("lms", "lms.courses.write")
    async with world.session("lms", token) as session:
        result = await call(session, "read_external_source", url=REPO)

    assert result.isError
    assert reader.calls == []


def test_path_traversal_is_refused() -> None:
    with pytest.raises(ExternalSourceNotAllowedError):
        clean_path("a/../b")
