"""LMS-RUNTIME: the runtime downloader refuses unsafe URLs and caps the body."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from app.modules.lms.infrastructure.runtime_fetch import SafeRuntimeFetcher
from app.modules.lms.ports.runtime_assets import RuntimeFetchError

import httpx
import pytest

PUBLIC = "93.184.216.34"


async def _progress(done: int, total: int | None) -> None:
    return None


def _resolver(
    table: dict[str, list[str]], calls: list[str] | None = None
) -> Callable[[str], Awaitable[list[str]]]:
    async def resolve(host: str) -> list[str]:
        if calls is not None:
            calls.append(host)
        return table.get(host, [PUBLIC])

    return resolve


def _fetcher(
    handler: Callable[[httpx.Request], httpx.Response],
    table: dict[str, list[str]] | None = None,
) -> SafeRuntimeFetcher:
    return SafeRuntimeFetcher(
        resolver=_resolver(table or {}), transport=httpx.MockTransport(handler)
    )


def _boom(request: httpx.Request) -> httpx.Response:
    raise AssertionError("no request may be sent")


@pytest.mark.parametrize(
    "url",
    [
        "http://cdn.example/a.tgz",
        "https://user:pw@cdn.example/a.tgz",
        "https://cdn.example:8443/a.tgz",
        "https://127.0.0.1/a.tgz",
        "https://10.0.0.5/a.tgz",
        "https://[::1]/a.tgz",
        "ftp://cdn.example/a.tgz",
    ],
)
async def test_unsafe_urls_are_rejected_before_any_request(
    tmp_path: Path, url: str
) -> None:
    """LMS-RUNTIME: http, credentials, odd ports and IP literals never connect."""
    with pytest.raises(RuntimeFetchError):
        await _fetcher(_boom).fetch(
            url, tmp_path / "f", max_bytes=1000, progress=_progress
        )


@pytest.mark.parametrize(
    "addresses",
    [
        ["10.0.0.1"],
        ["127.0.0.1"],
        ["169.254.169.254"],
        ["::1"],
        [PUBLIC, "192.168.1.1"],
        [],
    ],
)
async def test_a_host_resolving_to_a_private_address_is_rejected(
    tmp_path: Path, addresses: list[str]
) -> None:
    """LMS-RUNTIME: every resolved address must be public."""
    fetcher = _fetcher(_boom, {"cdn.example": addresses})
    with pytest.raises(RuntimeFetchError, match="non-public"):
        await fetcher.fetch(
            "https://cdn.example/a.tgz",
            tmp_path / "f",
            max_bytes=1000,
            progress=_progress,
        )


async def test_a_redirect_to_a_private_host_is_rejected(tmp_path: Path) -> None:
    """LMS-RUNTIME: every redirect hop is resolved and checked again."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["host"])
        return httpx.Response(302, headers={"location": "https://internal.example/x"})

    fetcher = _fetcher(handler, {"internal.example": ["10.1.2.3"]})
    with pytest.raises(RuntimeFetchError, match="non-public"):
        await fetcher.fetch(
            "https://cdn.example/a.tgz",
            tmp_path / "f",
            max_bytes=1000,
            progress=_progress,
        )
    assert seen == ["cdn.example"]


async def test_a_redirect_to_http_or_an_ip_is_rejected(tmp_path: Path) -> None:
    """LMS-RUNTIME: a redirect cannot downgrade to http or name an IP."""
    for location in ("http://cdn.example/x", "https://169.254.169.254/x"):

        def handler(request: httpx.Request, loc: str = location) -> httpx.Response:
            return httpx.Response(301, headers={"location": loc})

        with pytest.raises(RuntimeFetchError):
            await _fetcher(handler).fetch(
                "https://cdn.example/a.tgz",
                tmp_path / "f",
                max_bytes=1000,
                progress=_progress,
            )


async def test_the_connection_goes_to_the_checked_address(tmp_path: Path) -> None:
    """LMS-RUNTIME: the request targets the resolved IP with the name as Host."""
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(200, content=b"hello")

    fetched = await _fetcher(handler, {"cdn.example": ["8.8.8.8"]}).fetch(
        "https://cdn.example/a.bin", tmp_path / "f", max_bytes=1000, progress=_progress
    )
    assert seen == [("8.8.8.8", "cdn.example")]
    assert fetched.size == 5 and (tmp_path / "f").read_bytes() == b"hello"
    assert len(fetched.sha256) == 64


async def test_a_public_redirect_is_followed(tmp_path: Path) -> None:
    """LMS-RUNTIME: a redirect to another public host reaches the file."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "cdn.example":
            return httpx.Response(
                302, headers={"location": "https://files.example/real.bin"}
            )
        assert request.url.path == "/real.bin"
        return httpx.Response(200, content=b"data")

    fetched = await _fetcher(handler).fetch(
        "https://cdn.example/a.bin", tmp_path / "f", max_bytes=1000, progress=_progress
    )
    assert fetched.size == 4


async def test_redirect_loops_stop(tmp_path: Path) -> None:
    """LMS-RUNTIME: more than the redirect budget fails."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://cdn.example/again"})

    with pytest.raises(RuntimeFetchError, match="too many redirects"):
        await _fetcher(handler).fetch(
            "https://cdn.example/a", tmp_path / "f", max_bytes=1000, progress=_progress
        )


async def test_the_size_cap_stops_the_download(tmp_path: Path) -> None:
    """LMS-RUNTIME: a body over the cap fails, declared or streamed."""

    def declared(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 101)

    with pytest.raises(RuntimeFetchError, match="larger than 100"):
        await _fetcher(declared).fetch(
            "https://cdn.example/a", tmp_path / "f1", max_bytes=100, progress=_progress
        )

    def streamed(request: httpx.Request) -> httpx.Response:
        async def chunks():  # type: ignore[no-untyped-def]
            for _ in range(10):
                yield b"x" * 30

        return httpx.Response(200, content=chunks())

    with pytest.raises(RuntimeFetchError, match="larger than 100"):
        await _fetcher(streamed).fetch(
            "https://cdn.example/a", tmp_path / "f2", max_bytes=100, progress=_progress
        )
    assert (tmp_path / "f2").stat().st_size <= 100

    def exact(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 100)

    fetched = await _fetcher(exact).fetch(
        "https://cdn.example/a", tmp_path / "f3", max_bytes=100, progress=_progress
    )
    assert fetched.size == 100


async def test_a_non_200_answer_fails(tmp_path: Path) -> None:
    """LMS-RUNTIME: an error status is reported with its code."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with pytest.raises(RuntimeFetchError, match="HTTP 404"):
        await _fetcher(handler).fetch(
            "https://cdn.example/a", tmp_path / "f", max_bytes=100, progress=_progress
        )
