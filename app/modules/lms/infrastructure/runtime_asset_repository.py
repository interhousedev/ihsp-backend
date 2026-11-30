"""SQL repository of lms.runtime_assets; every call runs in its own transaction."""

from typing import Any, cast
from uuid import UUID

from app.modules.lms.domain.runtime_assets import (
    AssetKind,
    AssetStatus,
    ManifestFile,
    RuntimeAsset,
)
from app.modules.lms.infrastructure.orm.runtime_asset import RuntimeAssetRow

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _to_domain(row: RuntimeAssetRow) -> RuntimeAsset:
    return RuntimeAsset(
        id=row.id,
        runtime=row.runtime,
        version=row.version,
        source_url=row.source_url,
        entry=row.entry,
        kind=cast(AssetKind, row.kind),
        status=cast(AssetStatus, row.status),
        error=row.error,
        sha256=row.sha256,
        size=row.size,
        bytes_done=row.bytes_done,
        bytes_total=row.bytes_total,
        files=[ManifestFile(str(f["path"]), int(f["size"])) for f in row.files or []],
        active=row.active,
        job_token=row.job_token,
        created_at=row.created_at,
        updated_at=row.updated_at,
        ready_at=row.ready_at,
    )


def _values(asset: RuntimeAsset) -> dict[str, Any]:
    return {
        "source_url": asset.source_url,
        "entry": asset.entry,
        "kind": asset.kind,
        "status": asset.status,
        "error": asset.error,
        "sha256": asset.sha256,
        "size": asset.size,
        "bytes_done": asset.bytes_done,
        "bytes_total": asset.bytes_total,
        "files": [{"path": f.path, "size": f.size} for f in asset.files],
        "job_token": asset.job_token,
        "ready_at": asset.ready_at,
    }


class SqlRuntimeAssetRepository:
    """Rows of runtime asset versions."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        """Store the session factory."""
        self._sessionmaker = sessionmaker

    async def list_all(self) -> list[RuntimeAsset]:
        """Every version, by runtime then newest first."""
        async with self._sessionmaker() as session:
            rows = await session.scalars(
                select(RuntimeAssetRow).order_by(
                    RuntimeAssetRow.runtime, RuntimeAssetRow.created_at.desc()
                )
            )
            return [_to_domain(row) for row in rows]

    async def get(self, asset_id: UUID) -> RuntimeAsset | None:
        """One row by id."""
        async with self._sessionmaker() as session:
            row = await session.get(RuntimeAssetRow, asset_id)
            return _to_domain(row) if row is not None else None

    async def find(self, runtime: str, version: str) -> RuntimeAsset | None:
        """One row by runtime and version."""
        async with self._sessionmaker() as session:
            row = await session.scalar(
                select(RuntimeAssetRow).where(
                    RuntimeAssetRow.runtime == runtime,
                    RuntimeAssetRow.version == version,
                )
            )
            return _to_domain(row) if row is not None else None

    async def active(self, runtime: str) -> RuntimeAsset | None:
        """The active version of a runtime."""
        async with self._sessionmaker() as session:
            row = await session.scalar(
                select(RuntimeAssetRow).where(
                    RuntimeAssetRow.runtime == runtime, RuntimeAssetRow.active
                )
            )
            return _to_domain(row) if row is not None else None

    async def add(self, asset: RuntimeAsset) -> None:
        """Insert a new row."""
        async with self._sessionmaker() as session:
            session.add(
                RuntimeAssetRow(
                    id=asset.id,
                    runtime=asset.runtime,
                    version=asset.version,
                    active=False,
                    **_values(asset),
                )
            )
            await session.commit()

    async def save(self, asset: RuntimeAsset) -> None:
        """Update the row's fields (``active`` changes only through activate)."""
        async with self._sessionmaker() as session:
            await session.execute(
                update(RuntimeAssetRow)
                .where(RuntimeAssetRow.id == asset.id)
                .values(**_values(asset))
            )
            await session.commit()

    async def save_if_token(self, asset: RuntimeAsset, token: str) -> bool:
        """Update only while the row still belongs to download ``token``."""
        async with self._sessionmaker() as session:
            result = await session.execute(
                update(RuntimeAssetRow)
                .where(
                    RuntimeAssetRow.id == asset.id, RuntimeAssetRow.job_token == token
                )
                .values(**_values(asset))
            )
            await session.commit()
            return bool(getattr(result, "rowcount", 0))

    async def activate(self, asset_id: UUID, runtime: str) -> None:
        """Deactivate the runtime's other versions, then activate this one."""
        async with self._sessionmaker() as session:
            await session.execute(
                update(RuntimeAssetRow)
                .where(
                    RuntimeAssetRow.runtime == runtime,
                    RuntimeAssetRow.active,
                    RuntimeAssetRow.id != asset_id,
                )
                .values(active=False)
            )
            await session.execute(
                update(RuntimeAssetRow)
                .where(RuntimeAssetRow.id == asset_id)
                .values(active=True)
            )
            await session.commit()
