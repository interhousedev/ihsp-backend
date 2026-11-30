"""Use cases of the runtime asset store: admin changes, the download job, reading.

Saving a runtime's URL or version enqueues ``lms.download_runtime``. The job
downloads the source (SSRF-safe, size cap), extracts it safely, uploads the files
under ``lms-runtimes/<runtime>/<version>/``, records the SHA-256 and the file list,
marks the version ready and activates it. Older versions stay for a rollback.
"""

import asyncio
import mimetypes
import tempfile
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from app.modules.lms.domain.runtime_assets import (
    MAX_DOWNLOAD_BYTES,
    RuntimeAsset,
    RuntimeAssetBusyError,
    RuntimeAssetNotFoundError,
    RuntimeAssetNotReadyError,
    check_entry,
    check_runtime,
    check_source_url,
    check_version,
    kind_of,
    normalize_path,
)
from app.modules.lms.ports.runtime_assets import (
    RuntimeAssetRepository,
    RuntimeFetchError,
    RuntimeObjectStore,
    RuntimeSourceFetcher,
    RuntimeUnpacker,
)
from app.shared.clock import Clock
from app.shared.ids import new_id
from app.shared.tasks import TaskKicker

import structlog

log = structlog.get_logger(__name__)

TASK_NAME = "lms.download_runtime"
STALE_DOWNLOAD = timedelta(minutes=30)
"""A download older than this is considered dead and may be restarted."""

_TYPES = {
    ".wasm": "application/wasm",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".cjs": "text/javascript",
    ".json": "application/json",
    ".map": "application/json",
    ".data": "application/octet-stream",
    ".so": "application/octet-stream",
    ".whl": "application/zip",
    ".zip": "application/zip",
    ".tar": "application/x-tar",
    ".py": "text/x-python",
    ".d.ts": "text/plain",
    ".html": "text/html",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".txt": "text/plain",
}


def content_type(path: str) -> str:
    """The Content-Type of a runtime file (``application/wasm`` for .wasm)."""
    lower = path.lower()
    for suffix, value in _TYPES.items():
        if lower.endswith(suffix):
            return value
    guessed, _ = mimetypes.guess_type(lower)
    return guessed or "application/octet-stream"


@dataclass(frozen=True, slots=True)
class ActiveRuntime:
    """An active runtime version as the browser sees it."""

    runtime: str
    version: str
    base_url: str
    entry: str


@dataclass(frozen=True, slots=True)
class StoredFile:
    """A file of a ready version: its storage key, size and type."""

    key: str
    size: int
    content_type: str


def public_base_url(runtime: str, version: str) -> str:
    """Same-origin URL prefix of a version's files."""
    return f"/v1/lms/runtimes/{runtime}/{version}/"


class RuntimeAssetService:
    """Admin changes, the download job and the readers of runtime files."""

    def __init__(
        self,
        repository: RuntimeAssetRepository,
        storage: RuntimeObjectStore,
        fetcher: RuntimeSourceFetcher,
        unpacker: RuntimeUnpacker,
        clock: Clock,
        kicker: TaskKicker | None,
    ) -> None:
        """Store collaborators."""
        self._repo = repository
        self._storage = storage
        self._fetcher = fetcher
        self._unpack = unpacker
        self._clock = clock
        self._kicker = kicker

    # - - - admin - - -

    async def list_assets(self) -> list[RuntimeAsset]:
        """Every version of every runtime."""
        return await self._repo.list_all()

    async def upsert(
        self, runtime: str, version: str, source_url: str, entry: str
    ) -> RuntimeAsset:
        """Save a runtime version; a new or changed source is downloaded.

        Saving a ready version with the same URL only activates it again.
        """
        check_runtime(runtime)
        check_version(version)
        url = check_source_url(source_url)
        entry = check_entry(entry)
        asset = await self._repo.find(runtime, version)
        if asset is None:
            asset = RuntimeAsset(
                id=new_id(),
                runtime=runtime,
                version=version,
                source_url=url,
                entry=entry,
                kind=kind_of(url),
            )
            await self._repo.add(asset)
            return await self._start(asset)
        if asset.source_url == url and asset.status == "ready":
            if asset.entry != entry:
                if not asset.has_file(entry):
                    raise RuntimeAssetNotReadyError(
                        support_details="entry is not a file of the version"
                    )
                asset.entry = entry
                await self._repo.save(asset)
            await self._repo.activate(asset.id, asset.runtime)
            return await self._require(asset.id)
        if asset.source_url == url and self._running(asset):
            return asset
        asset.source_url = url
        asset.entry = entry
        asset.kind = kind_of(url)
        return await self._start(asset)

    async def retry(self, asset_id: UUID) -> RuntimeAsset:
        """Download a version again (a failed or a stuck one)."""
        asset = await self._require(asset_id)
        if self._running(asset):
            raise RuntimeAssetBusyError()
        return await self._start(asset)

    async def activate(self, asset_id: UUID) -> RuntimeAsset:
        """Switch the runtime to a ready version (rollback included)."""
        asset = await self._require(asset_id)
        if asset.status != "ready":
            raise RuntimeAssetNotReadyError()
        await self._repo.activate(asset.id, asset.runtime)
        return await self._require(asset.id)

    def _running(self, asset: RuntimeAsset) -> bool:
        if asset.status not in ("pending", "downloading"):
            return False
        started = asset.updated_at or asset.created_at
        return started is None or self._clock.now() - started < STALE_DOWNLOAD

    async def _start(self, asset: RuntimeAsset) -> RuntimeAsset:
        token = uuid4().hex
        asset.status = "pending"
        asset.error = None
        asset.bytes_done = 0
        asset.bytes_total = None
        asset.job_token = token
        await self._repo.save(asset)
        if self._kicker is not None:
            await self._kicker.kick(TASK_NAME, asset_id=str(asset.id), token=token)
        return await self._require(asset.id)

    async def _require(self, asset_id: UUID) -> RuntimeAsset:
        asset = await self._repo.get(asset_id)
        if asset is None:
            raise RuntimeAssetNotFoundError(params={"asset_id": str(asset_id)})
        return asset

    # - - - the job - - -

    async def download(self, asset_id: UUID, token: str) -> bool:
        """Download, extract, upload and activate one version.

        Returns False when the row no longer belongs to this job (a newer save
        restarted it) or the download failed; the failure is stored on the row.
        """
        asset = await self._repo.get(asset_id)
        if asset is None or asset.job_token != token:
            return False
        asset.status = "downloading"
        if not await self._repo.save_if_token(asset, token):
            return False
        try:
            with tempfile.TemporaryDirectory(prefix="ihsp-runtime-") as tmp:
                await self._fetch_and_store(asset, token, Path(tmp))
        except RuntimeFetchError as exc:
            return await self._fail(asset, token, str(exc))
        except Exception as exc:  # noqa: BLE001 - stored for the admin, then logged
            log.exception("lms_runtime_download_failed", asset_id=str(asset_id))
            return await self._fail(
                asset, token, f"internal error: {type(exc).__name__}"
            )
        asset.status = "ready"
        asset.error = None
        asset.ready_at = self._clock.now()
        if not await self._repo.save_if_token(asset, token):
            return False
        await self._repo.activate(asset.id, asset.runtime)
        log.info(
            "lms_runtime_ready",
            runtime=asset.runtime,
            version=asset.version,
            files=len(asset.files),
        )
        return True

    async def _fetch_and_store(
        self, asset: RuntimeAsset, token: str, tmp: Path
    ) -> None:
        async def progress(done: int, total: int | None) -> None:
            asset.bytes_done = done
            asset.bytes_total = total
            if not await self._repo.save_if_token(asset, token):
                raise RuntimeFetchError("replaced by a newer download")

        fetched = await self._fetcher.fetch(
            asset.source_url,
            tmp / "source",
            max_bytes=MAX_DOWNLOAD_BYTES,
            progress=progress,
        )
        out = tmp / "out"
        out.mkdir()
        name = None
        if asset.kind == "file":
            name = unquote(urlsplit(asset.source_url).path.rsplit("/", 1)[-1])
        files = await asyncio.to_thread(self._unpack, fetched.path, out, name)
        if not any(f.path == asset.entry for f in files):
            raise RuntimeFetchError(
                f"the entry file {asset.entry} is not in the source"
            )
        for item in files:
            current = await self._repo.get(asset.id)
            if current is None or current.job_token != token:
                raise RuntimeFetchError("replaced by a newer download")
            await self._storage.put_path(
                asset.prefix + item.path, str(out / item.path), content_type(item.path)
            )
        asset.files = files
        asset.sha256 = fetched.sha256
        asset.size = fetched.size

    async def _fail(self, asset: RuntimeAsset, token: str, message: str) -> bool:
        asset.status = "failed"
        asset.error = message[:500]
        await self._repo.save_if_token(asset, token)
        log.warning(
            "lms_runtime_download_error",
            runtime=asset.runtime,
            version=asset.version,
            error=asset.error,
        )
        return False

    # - - - readers - - -

    async def active_list(self) -> list[ActiveRuntime]:
        """The active version of every runtime that has one."""
        return [
            ActiveRuntime(
                a.runtime,
                a.version,
                public_base_url(a.runtime, a.version),
                a.entry,
            )
            for a in await self._repo.list_all()
            if a.active
        ]

    async def stored_file(self, runtime: str, version: str, path: str) -> StoredFile:
        """A file of a ready version (active or not: URLs carry the version).

        Raises:
            RuntimeAssetNotFoundError: No such ready version or file.
        """
        clean = normalize_path(path)
        asset = await self._repo.find(runtime, version)
        size = asset.file_size(clean) if asset and clean else None
        if asset is None or clean is None or size is None:
            raise RuntimeAssetNotFoundError()
        return StoredFile(asset.prefix + clean, size, content_type(clean))

    async def read_range(self, key: str, start: int, end: int) -> bytes:
        """Bytes ``start..end`` (inclusive) of a stored file."""
        return await self._storage.read_range(key, start, end)

    async def read_active(self, runtime: str, path: str) -> bytes | None:
        """A file of the active version, or None."""
        asset = await self._repo.active(runtime)
        clean = normalize_path(path)
        if asset is None or clean is None or not asset.has_file(clean):
            return None
        return await self._storage.get(asset.prefix + clean)

    async def active_version(self, runtime: str) -> str | None:
        """The active version of a runtime, or None."""
        asset = await self._repo.active(runtime)
        return asset.version if asset is not None else None

    async def list_active(self, runtime: str) -> list[str]:
        """Relative paths of every file of the active version (empty: none)."""
        asset = await self._repo.active(runtime)
        return [f.path for f in asset.files] if asset is not None else []
