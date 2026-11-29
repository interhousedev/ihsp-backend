"""Runtime assets: the files of a code runtime kept in our object storage.

An administrator gives a source URL (one file, or a tar/tgz/tbz/zip archive) and a
version per runtime. The worker downloads it, extracts it under
``lms-runtimes/<runtime>/<version>/`` and activates that version; older versions
stay for a rollback. The browser loads the files from our origin.
"""

import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal
from uuid import UUID

from app.modules.lms.domain.runtimes import RUNTIMES
from app.shared.base_error import ConflictError, NotFoundError, ValidationFailedError

AssetStatus = Literal["pending", "downloading", "ready", "failed"]
AssetKind = Literal["file", "archive"]

MAX_DOWNLOAD_BYTES: Final = 300 * 1024 * 1024
"""Cap of one downloaded source (archive or file)."""
MAX_EXTRACTED_BYTES: Final = 1024 * 1024 * 1024
"""Cap of everything extracted from one archive (a zip bomb stops here)."""
MAX_FILES: Final = 20_000
"""Cap of the files in one archive."""
STORAGE_PREFIX: Final = "lms-runtimes"

SERVER_RUNTIMES: Final[tuple[str, ...]] = ("cpython-wasi", "quickjs-wasi")
"""Runtimes only the server grader runs (WASI modules under wasmtime)."""
RUNTIME_KEYS: Final[tuple[str, ...]] = tuple(
    dict.fromkeys(
        [p.asset_key for p in RUNTIMES.values() if p.asset_key is not None]
        + list(SERVER_RUNTIMES)
    )
)
"""Every runtime whose files the administrator downloads, in display order."""

_VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")
_SEGMENT = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,255}$")


class RuntimeAssetNotFoundError(NotFoundError):
    """No such runtime asset (or file of it)."""

    code = "lms/runtime-asset-not-found"
    message_key = "lms-runtime-asset-not-found"


class RuntimeAssetInvalidError(ValidationFailedError):
    """The runtime, version, URL or entry is not acceptable."""

    code = "lms/runtime-asset-invalid"
    message_key = "lms-runtime-asset-invalid"


class RuntimeAssetNotReadyError(ConflictError):
    """Only a downloaded version can be activated."""

    code = "lms/runtime-asset-not-ready"
    message_key = "lms-runtime-asset-not-ready"


class RuntimeAssetBusyError(ConflictError):
    """The version is being downloaded right now."""

    code = "lms/runtime-asset-busy"
    message_key = "lms-runtime-asset-busy"


@dataclass(frozen=True, slots=True)
class RuntimeSource:
    """A suggested source of a runtime (pinned version, official download)."""

    runtime: str
    version: str
    source_url: str
    entry: str
    note: str


DEFAULT_SOURCES: Final[tuple[RuntimeSource, ...]] = (
    RuntimeSource(
        "sqljs",
        "1.17.0",
        "https://github.com/sql-js/sql.js/releases/download/v1.17.0/sqljs-wasm.zip",
        "sql-wasm.js",
        "sql.js (SQLite compiled to WebAssembly), GitHub release",
    ),
    RuntimeSource(
        "pyodide",
        "314.0.8",
        "https://github.com/pyodide/pyodide/releases/download/314.0.8/"
        "pyodide-core-314.0.8.tar.bz2",
        "pyodide.mjs",
        "Pyodide core, GitHub release",
    ),
    RuntimeSource(
        "clang",
        "22.0.0-git20695-13",
        "https://registry.npmjs.org/@yowasp/clang/-/clang-22.0.0-git20695-13.tgz",
        "gen/bundle.js",
        "YoWASP Clang/LLD for WebAssembly (npm package, pilot)",
    ),
    RuntimeSource(
        "webr",
        "0.6.1",
        "https://github.com/r-wasm/webr/releases/download/v0.6.1/webr-0.6.1.tar.gz",
        "webr.mjs",
        "webR, GitHub release",
    ),
    RuntimeSource(
        "xeus-haskell",
        "0.3.0",
        "https://repo.prefix.dev/emscripten-forge-4x/emscripten-wasm32/"
        "xeus-haskell-0.3.0-hb88d4a0_0.tar.bz2",
        "bin/xhaskell.js",
        "xeus-haskell, emscripten-forge package (pilot)",
    ),
    RuntimeSource(
        "quickjs-wasi",
        "0.18.0",
        "https://github.com/quickjs-ng/quickjs/releases/download/v0.18.0/qjs-wasi.wasm",
        "qjs-wasi.wasm",
        "QuickJS-NG WASI command, GitHub release (server grading)",
    ),
    RuntimeSource(
        "cpython-wasi",
        "3.15.2",
        "https://github.com/brettcannon/cpython-wasi-build/releases/download/"
        "v3.15.2/python-3.15.2-wasi_sdk-33.zip",
        "python.wasm",
        "CPython WASI build by Brett Cannon, GitHub release (server grading)",
    ),
)
"""Suggestions shown on the admin page; nothing is downloaded until saved."""


@dataclass(frozen=True, slots=True)
class ManifestFile:
    """One stored file of a version."""

    path: str
    size: int


@dataclass(slots=True)
class RuntimeAsset:
    """One version of one runtime and the state of its download."""

    id: UUID
    runtime: str
    version: str
    source_url: str
    entry: str
    kind: AssetKind = "archive"
    status: AssetStatus = "pending"
    error: str | None = None
    sha256: str | None = None
    size: int | None = None
    bytes_done: int = 0
    bytes_total: int | None = None
    files: list[ManifestFile] = field(default_factory=list)
    active: bool = False
    job_token: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    ready_at: datetime | None = None

    @property
    def prefix(self) -> str:
        """Object storage prefix of the files, ending with a slash."""
        return storage_prefix(self.runtime, self.version)

    def has_file(self, path: str) -> bool:
        """True when the version contains this file."""
        return any(f.path == path for f in self.files)

    def file_size(self, path: str) -> int | None:
        """Size of a stored file, or None when it is not in the version."""
        for item in self.files:
            if item.path == path:
                return item.size
        return None


def storage_prefix(runtime: str, version: str) -> str:
    """Return ``lms-runtimes/<runtime>/<version>/``."""
    return f"{STORAGE_PREFIX}/{runtime}/{version}/"


def check_runtime(runtime: str) -> str:
    """Return a known runtime key or raise."""
    if runtime not in RUNTIME_KEYS:
        raise RuntimeAssetInvalidError(
            params={"field": "runtime"}, support_details=f"unknown runtime {runtime!r}"
        )
    return runtime


def check_version(version: str) -> str:
    """Return a version usable in a URL and a storage key, or raise."""
    if not _VERSION.fullmatch(version) or ".." in version:
        raise RuntimeAssetInvalidError(
            params={"field": "version"}, support_details="bad version"
        )
    return version


def normalize_path(path: str) -> str | None:
    """Return a clean relative path of a runtime file, or None when unsafe.

    Refuses absolute paths, ``..`` and empty segments and odd characters, so an
    archive member or a request path can never leave the version's prefix.
    """
    if not path or path.startswith("/") or "\\" in path or "\x00" in path:
        return None
    parts = path.split("/")
    if any(p in ("", ".", "..") or not _SEGMENT.fullmatch(p) for p in parts):
        return None
    clean = posixpath.normpath(path)
    return clean if clean == path else None


def check_entry(entry: str) -> str:
    """Return a safe entry path or raise."""
    clean = normalize_path(entry.strip())
    if clean is None:
        raise RuntimeAssetInvalidError(
            params={"field": "entry"}, support_details="bad entry path"
        )
    return clean


def check_source_url(url: str) -> str:
    """Return the URL when it is plain https; the fetcher checks the host later."""
    value = url.strip()
    if not value.startswith("https://") or len(value) > 2000 or " " in value:
        raise RuntimeAssetInvalidError(
            params={"field": "source_url"}, support_details="not an https url"
        )
    return value


ARCHIVE_SUFFIXES: Final[tuple[str, ...]] = (
    ".zip",
    ".tar",
    ".tgz",
    ".tar.gz",
    ".tbz",
    ".tbz2",
    ".tar.bz2",
    ".txz",
    ".tar.xz",
)


def kind_of(url: str) -> AssetKind:
    """An archive when the URL path ends with an archive suffix, else one file."""
    path = url.split("?", 1)[0].split("#", 1)[0].lower()
    return "archive" if path.endswith(ARCHIVE_SUFFIXES) else "file"
