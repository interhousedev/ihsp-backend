"""Ports of the runtime asset store: reading active files, storage and downloads."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from uuid import UUID

from app.modules.lms.domain.runtime_assets import ManifestFile, RuntimeAsset


class RuntimeAssetReader(Protocol):
    """Reads files of the active version of a runtime (the server grader uses it)."""

    async def read_active(self, runtime: str, path: str) -> bytes | None:
        """Return a file of the active version, or None (no version or no file)."""
        ...

    async def active_version(self, runtime: str) -> str | None:
        """Return the active version of a runtime, or None."""
        ...


class RuntimeAssetRepository(Protocol):
    """Stores runtime asset rows; every call is its own transaction."""

    async def list_all(self) -> list[RuntimeAsset]:
        """Every version of every runtime, newest first per runtime."""
        ...

    async def get(self, asset_id: UUID) -> RuntimeAsset | None:
        """One row by id."""
        ...

    async def find(self, runtime: str, version: str) -> RuntimeAsset | None:
        """One row by runtime and version."""
        ...

    async def active(self, runtime: str) -> RuntimeAsset | None:
        """The active version of a runtime."""
        ...

    async def add(self, asset: RuntimeAsset) -> None:
        """Insert a new row."""
        ...

    async def save(self, asset: RuntimeAsset) -> None:
        """Update the row with the asset's fields (not ``active``)."""
        ...

    async def save_if_token(self, asset: RuntimeAsset, token: str) -> bool:
        """Update only while the row still belongs to download ``token``."""
        ...

    async def activate(self, asset_id: UUID, runtime: str) -> None:
        """Make this row the only active version of its runtime."""
        ...


@dataclass(frozen=True, slots=True)
class FetchedSource:
    """A downloaded source written to a temporary file."""

    path: Path
    size: int
    sha256: str


Progress = Callable[[int, int | None], Awaitable[None]]
"""Called with (bytes so far, declared total) while downloading."""


class RuntimeSourceFetcher(Protocol):
    """Downloads an untrusted https URL safely into a file."""

    async def fetch(
        self, url: str, dest: Path, *, max_bytes: int, progress: Progress
    ) -> FetchedSource:
        """Download the URL to ``dest``.

        Raises:
            RuntimeFetchError: The URL is not allowed or the download failed.
        """
        ...


class RuntimeFetchError(Exception):
    """The download failed; the message is shown to the administrator."""


class RuntimeObjectStore(Protocol):
    """The object storage calls the runtime store needs (S3 in production)."""

    async def put_path(self, key: str, path: str, content_type: str) -> None:
        """Write an object from a file on disk."""
        ...

    async def get(self, key: str) -> bytes:
        """Return the whole object."""
        ...

    async def read_range(self, key: str, start: int, end: int) -> bytes:
        """Return bytes ``start..end`` (inclusive) of the object."""
        ...


class RuntimeUnpacker(Protocol):
    """Unpacks a downloaded source into a directory (blocking; run in a thread)."""

    def __call__(
        self, source: Path, dest: Path, file_name: str | None
    ) -> list[ManifestFile]:
        """Extract an archive (``file_name`` None) or place one file under its name.

        Raises:
            RuntimeFetchError: Unsafe, damaged or oversized source.
        """
        ...
