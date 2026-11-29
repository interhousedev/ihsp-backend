"""Admin routes of the runtime asset store and the public runtime file routes.

Admin (ADMIN only): ``GET/PUT /v1/admin/lms/runtimes``, ``POST .../{id}/retry``,
``POST .../{id}/activate``. Public (no auth, same origin): ``GET /v1/lms/runtimes``
and ``GET /v1/lms/runtimes/{runtime}/{version}/{path}`` (immutable cache).
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_container, require_roles
from app.modules.lms.application.runtime_assets import RuntimeAssetService
from app.modules.lms.domain.runtime_assets import (
    DEFAULT_SOURCES,
    RUNTIME_KEYS,
    RuntimeAsset,
    RuntimeAssetNotFoundError,
)
from app.shared.actor import Actor, Role

from fastapi import APIRouter, Depends
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

admin_router = APIRouter(prefix="/v1/admin/lms/runtimes", tags=["admin-lms-runtimes"])
public_router = APIRouter(prefix="/v1/lms/runtimes", tags=["lms-runtimes"])

IMMUTABLE = "public, max-age=31536000, immutable"
_CHUNK = 4 * 1024 * 1024


def _service(container: Container) -> RuntimeAssetService:
    service: RuntimeAssetService | None = container.lms.runtime_assets
    if service is None:
        raise RuntimeAssetNotFoundError(support_details="runtime store not wired")
    return service


class RuntimeAssetResponse(BaseModel):
    """One runtime version and the state of its download."""

    id: UUID
    runtime: str
    version: str
    source_url: str
    entry: str
    kind: str
    status: str
    error: str | None
    sha256: str | None
    size: int | None
    bytes_done: int
    bytes_total: int | None
    file_count: int
    active: bool
    created_at: datetime | None
    updated_at: datetime | None
    ready_at: datetime | None

    @classmethod
    def of(cls, a: RuntimeAsset) -> "RuntimeAssetResponse":
        """Convert the domain object."""
        return cls(
            id=a.id,
            runtime=a.runtime,
            version=a.version,
            source_url=a.source_url,
            entry=a.entry,
            kind=a.kind,
            status=a.status,
            error=a.error,
            sha256=a.sha256,
            size=a.size,
            bytes_done=a.bytes_done,
            bytes_total=a.bytes_total,
            file_count=len(a.files),
            active=a.active,
            created_at=a.created_at,
            updated_at=a.updated_at,
            ready_at=a.ready_at,
        )


class RuntimeSuggestion(BaseModel):
    """A documented default source (not downloaded until saved)."""

    runtime: str
    version: str
    source_url: str
    entry: str
    note: str


class RuntimeAssetListResponse(BaseModel):
    """Every version, the known runtimes and the suggested sources."""

    items: list[RuntimeAssetResponse]
    runtimes: list[str]
    suggestions: list[RuntimeSuggestion]


class RuntimeAssetUpsert(BaseModel):
    """Set a runtime's source; a new or changed source is downloaded."""

    runtime: str = Field(max_length=32)
    version: str = Field(max_length=64)
    source_url: str = Field(max_length=2000)
    entry: str = Field(max_length=512)


class ActiveRuntimeResponse(BaseModel):
    """An active runtime version for the browser loader."""

    runtime: str
    version: str
    base_url: str
    entry: str


AdminActor = Annotated[Actor, Depends(require_roles(Role.ADMIN))]
ContainerDep = Annotated[Container, Depends(get_container)]


@admin_router.get("", response_model=RuntimeAssetListResponse)
async def list_runtime_assets(
    actor: AdminActor, container: ContainerDep
) -> RuntimeAssetListResponse:
    """Every runtime version with status and progress, plus suggestions."""
    items = await _service(container).list_assets()
    return RuntimeAssetListResponse(
        items=[RuntimeAssetResponse.of(a) for a in items],
        runtimes=list(RUNTIME_KEYS),
        suggestions=[
            RuntimeSuggestion(
                runtime=s.runtime,
                version=s.version,
                source_url=s.source_url,
                entry=s.entry,
                note=s.note,
            )
            for s in DEFAULT_SOURCES
        ],
    )


@admin_router.put("", response_model=RuntimeAssetResponse)
async def upsert_runtime_asset(
    body: RuntimeAssetUpsert, actor: AdminActor, container: ContainerDep
) -> RuntimeAssetResponse:
    """Save a runtime version; downloading starts in the background."""
    asset = await _service(container).upsert(
        body.runtime, body.version, body.source_url, body.entry
    )
    return RuntimeAssetResponse.of(asset)


@admin_router.post("/{asset_id}/retry", response_model=RuntimeAssetResponse)
async def retry_runtime_asset(
    asset_id: UUID, actor: AdminActor, container: ContainerDep
) -> RuntimeAssetResponse:
    """Download a version again."""
    return RuntimeAssetResponse.of(await _service(container).retry(asset_id))


@admin_router.post("/{asset_id}/activate", response_model=RuntimeAssetResponse)
async def activate_runtime_asset(
    asset_id: UUID, actor: AdminActor, container: ContainerDep
) -> RuntimeAssetResponse:
    """Switch the runtime to a ready version (rollback)."""
    return RuntimeAssetResponse.of(await _service(container).activate(asset_id))


@public_router.get("", response_model=list[ActiveRuntimeResponse])
async def list_active_runtimes(container: ContainerDep) -> list[ActiveRuntimeResponse]:
    """The active version of every runtime that has one."""
    return [
        ActiveRuntimeResponse(
            runtime=a.runtime, version=a.version, base_url=a.base_url, entry=a.entry
        )
        for a in await _service(container).active_list()
    ]


@public_router.get(
    "/{runtime}/{version}/{path:path}",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def get_runtime_file(
    runtime: str, version: str, path: str, container: ContainerDep
) -> StreamingResponse:
    """Stream one runtime file from object storage (versioned, immutable)."""
    service = _service(container)
    stored = await service.stored_file(runtime, version, path)

    async def body() -> AsyncIterator[bytes]:
        start = 0
        while start < stored.size:
            end = min(start + _CHUNK, stored.size) - 1
            yield await service.read_range(stored.key, start, end)
            start = end + 1

    return StreamingResponse(
        body(), media_type=stored.content_type, headers=_file_headers(stored.size)
    )


@public_router.head("/{runtime}/{version}/{path:path}", include_in_schema=False)
async def head_runtime_file(
    runtime: str, version: str, path: str, container: ContainerDep
) -> Response:
    """Size of one runtime file: webR's lazy file system asks with HEAD first."""
    stored = await _service(container).stored_file(runtime, version, path)
    return Response(media_type=stored.content_type, headers=_file_headers(stored.size))


def _file_headers(size: int) -> dict[str, str]:
    return {
        "Cache-Control": IMMUTABLE,
        "Content-Length": str(size),
        "X-Content-Type-Options": "nosniff",
        # Sandboxed runner frames have an opaque ("null") origin; the files
        # are public and fetched without credentials.
        "Access-Control-Allow-Origin": "*",
        "Cross-Origin-Resource-Policy": "cross-origin",
    }
