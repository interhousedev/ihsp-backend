"""Safe extraction of a runtime archive (zip, tar, tar.gz, tar.bz2, tar.xz).

Nothing is extracted with ``extractall``: every member is checked by hand. Absolute
paths, ``..``, odd characters, links, devices and FIFOs are skipped; the number of
files and the extracted size are capped (a zip bomb stops at the cap). When every
file sits under one top-level directory (``pyodide/``, npm's ``package/``), that
directory is dropped so the entry paths stay short.
"""

import shutil
import tarfile
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from app.modules.lms.domain.runtime_assets import (
    MAX_EXTRACTED_BYTES,
    MAX_FILES,
    ManifestFile,
    normalize_path,
)
from app.modules.lms.ports.runtime_assets import RuntimeFetchError

_CHUNK = 1024 * 1024


@dataclass(frozen=True, slots=True)
class _Member:
    path: str
    size: int
    open: "_Opener"


class _Opener:
    """Opens one member lazily (the archive stays open while we copy)."""

    def __init__(
        self, archive: zipfile.ZipFile | tarfile.TarFile, item: object
    ) -> None:
        self._archive = archive
        self._item = item

    def __call__(self) -> IO[bytes]:
        if isinstance(self._archive, zipfile.ZipFile):
            assert isinstance(self._item, zipfile.ZipInfo)
            return self._archive.open(self._item)
        assert isinstance(self._item, tarfile.TarInfo)
        handle = self._archive.extractfile(self._item)
        if handle is None:
            raise RuntimeFetchError("cannot read an archive member")
        return handle


def _zip_members(archive: zipfile.ZipFile) -> Iterator[tuple[str, int, _Opener]]:
    for info in archive.infolist():
        if info.is_dir():
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if mode not in (0, 0o100000):  # symlinks and other special files
            continue
        yield info.filename, info.file_size, _Opener(archive, info)


def _tar_members(archive: tarfile.TarFile) -> Iterator[tuple[str, int, _Opener]]:
    for info in archive:
        if not info.isreg():  # directories, links, devices, FIFOs
            continue
        yield info.name, info.size, _Opener(archive, info)


def _common_top(paths: list[str]) -> str | None:
    tops = {p.split("/", 1)[0] for p in paths}
    if len(tops) == 1 and all("/" in p for p in paths):
        return tops.pop() + "/"
    return None


def _collect(raw: Iterator[tuple[str, int, _Opener]]) -> list[_Member]:
    members: list[_Member] = []
    total = 0
    for name, size, opener in raw:
        clean = normalize_path(name.removeprefix("./"))
        if clean is None:
            continue
        members.append(_Member(clean, size, opener))
        total += size
        if len(members) > MAX_FILES:
            raise RuntimeFetchError(f"the archive has more than {MAX_FILES} files")
        if total > MAX_EXTRACTED_BYTES:
            raise RuntimeFetchError("the archive expands beyond the size cap")
    if not members:
        raise RuntimeFetchError("the archive has no files")
    return members


def _write(members: list[_Member], dest: Path) -> list[ManifestFile]:
    top = _common_top([m.path for m in members])
    written: list[ManifestFile] = []
    seen: set[str] = set()
    total = 0
    for member in members:
        rel = member.path[len(top) :] if top else member.path
        if rel in seen:
            continue
        seen.add(rel)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with member.open() as src, target.open("wb") as out:
            while chunk := src.read(_CHUNK):
                size += len(chunk)
                total += len(chunk)
                if size > member.size or total > MAX_EXTRACTED_BYTES:
                    raise RuntimeFetchError("the archive expands beyond the size cap")
                out.write(chunk)
        written.append(ManifestFile(rel, size))
    return written


def extract_archive(source: Path, dest: Path) -> list[ManifestFile]:
    """Extract an archive into ``dest`` (blocking: run it in a thread).

    Raises:
        RuntimeFetchError: Not an archive, too big or too many files.
    """
    if zipfile.is_zipfile(source):
        try:
            with zipfile.ZipFile(source) as archive:
                return _write(_collect(_zip_members(archive)), dest)
        except (zipfile.BadZipFile, OSError, EOFError) as exc:
            raise RuntimeFetchError("the zip archive is damaged") from exc
    try:
        with tarfile.open(source, mode="r:*") as archive:
            return _write(_collect(_tar_members(archive)), dest)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise RuntimeFetchError("not a readable tar or zip archive") from exc


def place_file(source: Path, name: str, dest: Path) -> list[ManifestFile]:
    """Store a single downloaded file under its name (blocking).

    Raises:
        RuntimeFetchError: The name is not a safe file name.
    """
    clean = normalize_path(name)
    if clean is None or "/" in clean:
        raise RuntimeFetchError("the URL does not end with a usable file name")
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest / clean)
    return [ManifestFile(clean, (dest / clean).stat().st_size)]


def unpack(source: Path, dest: Path, file_name: str | None) -> list[ManifestFile]:
    """Extract an archive (``file_name`` None) or place one file (blocking)."""
    if file_name is None:
        return extract_archive(source, dest)
    return place_file(source, file_name, dest)
