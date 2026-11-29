"""LMS-RUNTIME: the runtime asset store on real Postgres and S3, through HTTP."""

import io
import tarfile
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from app.interfaces.http.dependencies import get_actor
from app.interfaces.http.v1.lms_runtimes import ROUTERS
from app.modules.files.infrastructure.s3.storage import S3Storage
from app.modules.lms.application.runtime_assets import RuntimeAssetService
from app.modules.lms.infrastructure.runtime_archive import unpack
from app.modules.lms.infrastructure.runtime_asset_repository import (
    SqlRuntimeAssetRepository,
)
from app.modules.lms.ports.runtime_assets import FetchedSource, Progress
from app.settings import Settings
from app.shared.actor import Actor, Role
from tests.conftest import HttpClientFactory
from tests.fakes.clock import FixedClock
from tests.fakes.tasks import FakeTaskKicker

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

WASM = b"\0asm\x01\0\0\0" + b"w" * 64
ENTRY = "pyodide.js"


def _tgz(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class _FakeFetcher:
    """Serves a canned archive per URL instead of touching the network."""

    def __init__(self) -> None:
        self.bodies: dict[str, bytes] = {}

    async def fetch(
        self, url: str, dest: Path, *, max_bytes: int, progress: Progress
    ) -> FetchedSource:
        data = self.bodies[url]
        dest.write_bytes(data)
        await progress(len(data), len(data))
        return FetchedSource(path=dest, size=len(data), sha256="a" * 64)


@pytest_asyncio.fixture
async def storage(settings: Settings, s3_bucket: str) -> AsyncIterator[S3Storage]:
    """S3Storage on the test bucket of the compose S3 server."""
    store = S3Storage(
        endpoint_url=settings.s3.endpoint_url,
        public_endpoint_url=settings.s3.public_endpoint_url,
        region=settings.s3.region,
        access_key=settings.s3.access_key,
        secret_key=settings.s3.secret_key.get_secret_value(),
        bucket=s3_bucket,
    )
    try:
        yield store
    finally:
        await store.close()


@pytest.fixture
def fetcher() -> _FakeFetcher:
    """The fake downloader."""
    return _FakeFetcher()


@pytest.fixture
def service(
    sessionmaker_in_tx: async_sessionmaker[AsyncSession],
    storage: S3Storage,
    fetcher: _FakeFetcher,
    clock: FixedClock,
    kicker: FakeTaskKicker,
) -> RuntimeAssetService:
    """The service on SQL rows (rolled back after the test) and real S3."""
    return RuntimeAssetService(
        SqlRuntimeAssetRepository(sessionmaker_in_tx),
        storage,
        fetcher,
        unpack,
        clock,
        kicker,
    )


@pytest.fixture
def caller(make_actor: Callable[..., Actor]) -> dict[str, Actor]:
    """The actor of the next request; an administrator by default."""
    return {"actor": make_actor(Role.ADMIN)}


@pytest_asyncio.fixture
async def client(
    http_client: HttpClientFactory,
    service: RuntimeAssetService,
    caller: dict[str, Actor],
) -> AsyncClient:
    """The runtime routes with a switchable caller."""
    client: AsyncClient = await http_client(
        ROUTERS,
        {get_actor: lambda: caller["actor"]},
        lms=SimpleNamespace(runtime_assets=service),
    )
    return client


async def _save(
    client: AsyncClient,
    kicker: FakeTaskKicker,
    service: RuntimeAssetService,
    fetcher: _FakeFetcher,
    version: str,
    files: dict[str, bytes],
) -> dict[str, Any]:
    """PUT a version, run the job the kicker recorded and return the row."""
    url = f"https://cdn.example/pyodide-{version}.tgz"
    fetcher.bodies[url] = _tgz(files)
    response = await client.put(
        "/v1/admin/lms/runtimes",
        json={
            "runtime": "cpython-wasi",
            "version": version,
            "source_url": url,
            "entry": ENTRY,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "pending"
    task, kwargs = kicker.calls[-1]
    assert task == "lms.download_runtime"
    assert await service.download(UUID(kwargs["asset_id"]), kwargs["token"])
    return dict(response.json())


async def test_download_activates_and_serves_the_files(
    client: AsyncClient,
    service: RuntimeAssetService,
    fetcher: _FakeFetcher,
    kicker: FakeTaskKicker,
) -> None:
    """LMS-RUNTIME: PUT -> job -> ready+active -> listed -> files same-origin."""
    saved = await _save(
        client,
        kicker,
        service,
        fetcher,
        "1.0",
        {"pyodide/pyodide.js": b"js", "pyodide/lib/py.wasm": WASM},
    )
    listing = (await client.get("/v1/admin/lms/runtimes")).json()
    row = next(i for i in listing["items"] if i["id"] == saved["id"])
    assert (row["status"], row["active"], row["file_count"]) == ("ready", True, 2)
    assert row["sha256"] == "a" * 64 and "cpython-wasi" in listing["runtimes"]

    public = await client.get("/v1/lms/runtimes")
    assert public.status_code == 200
    assert {
        "runtime": "cpython-wasi",
        "version": "1.0",
        "base_url": "/v1/lms/runtimes/cpython-wasi/1.0/",
        "entry": ENTRY,
    } in public.json()

    wasm = await client.get("/v1/lms/runtimes/cpython-wasi/1.0/lib/py.wasm")
    assert wasm.status_code == 200 and wasm.content == WASM
    assert wasm.headers["content-type"].startswith("application/wasm")
    assert "immutable" in wasm.headers["cache-control"]
    assert wasm.headers["content-length"] == str(len(WASM))
    assert wasm.headers["x-content-type-options"] == "nosniff"

    for path in ("nope.js", "lib/missing.wasm"):
        missing = await client.get(f"/v1/lms/runtimes/cpython-wasi/1.0/{path}")
        assert missing.status_code == 404
    assert (
        await client.get("/v1/lms/runtimes/cpython-wasi/9.9/pyodide.js")
    ).status_code == 404


async def test_activating_an_older_version_is_a_rollback(
    client: AsyncClient,
    service: RuntimeAssetService,
    fetcher: _FakeFetcher,
    kicker: FakeTaskKicker,
) -> None:
    """LMS-RUNTIME: only one version is active; the old one's files stay served."""
    old = await _save(client, kicker, service, fetcher, "1.0", {"pyodide.js": b"old"})
    new = await _save(client, kicker, service, fetcher, "2.0", {"pyodide.js": b"new"})

    def active_versions(items: list[dict[str, Any]]) -> list[str]:
        return [i["version"] for i in items if i["active"]]

    items = (await client.get("/v1/admin/lms/runtimes")).json()["items"]
    assert active_versions(items) == ["2.0"]

    back = await client.post(f"/v1/admin/lms/runtimes/{old['id']}/activate")
    assert back.status_code == 200 and back.json()["active"] is True
    items = (await client.get("/v1/admin/lms/runtimes")).json()["items"]
    assert active_versions(items) == ["1.0"]
    public = (await client.get("/v1/lms/runtimes")).json()
    assert [r["version"] for r in public if r["runtime"] == "cpython-wasi"] == ["1.0"]
    for version, body in (("1.0", b"old"), ("2.0", b"new")):
        got = await client.get(f"/v1/lms/runtimes/cpython-wasi/{version}/pyodide.js")
        assert got.content == body
    assert new["id"] != old["id"]


async def test_a_version_that_is_not_ready_cannot_be_activated(
    client: AsyncClient, kicker: FakeTaskKicker
) -> None:
    """LMS-RUNTIME: a pending version answers 409 and stays inactive."""
    response = await client.put(
        "/v1/admin/lms/runtimes",
        json={
            "runtime": "cpython-wasi",
            "version": "3.0",
            "source_url": "https://cdn.example/x.tgz",
            "entry": ENTRY,
        },
    )
    asset_id = response.json()["id"]
    refused = await client.post(f"/v1/admin/lms/runtimes/{asset_id}/activate")
    assert refused.status_code == 409
    assert (await client.get("/v1/lms/runtimes")).json() == []


async def test_a_missing_entry_fails_the_download(
    client: AsyncClient,
    service: RuntimeAssetService,
    fetcher: _FakeFetcher,
    kicker: FakeTaskKicker,
) -> None:
    """LMS-RUNTIME: an archive without the entry file is stored as failed."""
    fetcher.bodies["https://cdn.example/bad.tgz"] = _tgz({"other.js": b"x"})
    response = await client.put(
        "/v1/admin/lms/runtimes",
        json={
            "runtime": "cpython-wasi",
            "version": "4.0",
            "source_url": "https://cdn.example/bad.tgz",
            "entry": ENTRY,
        },
    )
    _, kwargs = kicker.calls[-1]
    assert not await service.download(UUID(kwargs["asset_id"]), kwargs["token"])
    items = (await client.get("/v1/admin/lms/runtimes")).json()["items"]
    row = next(i for i in items if i["id"] == response.json()["id"])
    assert row["status"] == "failed" and ENTRY in row["error"]
    assert row["active"] is False


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/v1/admin/lms/runtimes"),
        ("PUT", "/v1/admin/lms/runtimes"),
        ("POST", "/v1/admin/lms/runtimes/00000000-0000-0000-0000-000000000001/retry"),
        (
            "POST",
            "/v1/admin/lms/runtimes/00000000-0000-0000-0000-000000000001/activate",
        ),
    ],
)
async def test_non_admins_get_403_on_admin_routes(
    client: AsyncClient,
    caller: dict[str, Actor],
    make_actor: Callable[..., Actor],
    method: str,
    path: str,
) -> None:
    """LMS-RUNTIME: only an administrator manages runtimes."""
    body = {
        "runtime": "cpython-wasi",
        "version": "1",
        "source_url": "https://cdn.example/x.tgz",
        "entry": ENTRY,
    }
    for role in (Role.STUDENT, Role.TEACHER):
        caller["actor"] = make_actor(role)
        response = await client.request(
            method, path, json=body if method == "PUT" else None
        )
        assert response.status_code == 403, (role, response.text)
