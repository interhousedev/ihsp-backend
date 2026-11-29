"""`ExternalSourceReader` over the shared SSRF-safe fetcher.

Only links that `parse_source` accepts are read, and the request URL is always
rebuilt from the parsed parts, so the first hop goes to api.github.com,
raw.githubusercontent.com, drive.google.com, docs.google.com or www.googleapis.com.
Redirects are followed by hand to the allowlisted hosts only (Google's downloads
land on drive.usercontent.google.com or ``*.googleusercontent.com``); every hop must
resolve to public addresses. A file is capped at 1 MB and read as UTF-8 text; a
binary file comes back with a note instead of text. The GitHub token and the Drive
API key travel only in a header of the first request and are never logged.
"""

import json
import time
from typing import Any, Final
from urllib.parse import quote, urlencode

from app.shared.contracts.external_sources import (
    MAX_FILE_BYTES,
    MAX_LIST_ENTRIES,
    SOURCE_HOSTS,
    ExternalSourceFolderError,
    ExternalSourceNotAllowedError,
    ExternalSourceTooLargeError,
    ExternalSourceUnavailableError,
    SourceEntry,
    SourceFile,
    SourceListing,
    SourceRef,
    clean_path,
    parse_source,
    valid_ref,
)
from app.shared.safe_fetch import (
    FetchedBody,
    FetchPolicy,
    Resolver,
    SafeFetcher,
    host_or_subdomain_of,
    system_resolver,
)

import httpx

MAX_API_BYTES: Final = 4 * 1024 * 1024
"""A GitHub tree or a Drive listing may be larger than one file."""
_FETCHED_HOSTS: Final = frozenset(h for h in SOURCE_HOSTS if h != "github.com")
_PUBLIC_TTL_SECONDS: Final = 300.0
"""How long a repository's public/private answer is reused."""
_GOOGLE_CONTENT = host_or_subdomain_of("googleusercontent.com")
_USER_AGENT: Final = "IHSP-external-source-reader"
_BINARY_PREFIXES: Final = ("image/", "audio/", "video/", "font/")
_BINARY_TYPES: Final = frozenset(
    {
        "application/octet-stream",
        "application/pdf",
        "application/zip",
        "application/gzip",
        "application/x-tar",
    }
)
_FOLDER_MIME: Final = "application/vnd.google-apps.folder"
_DOC_URLS: Final = {
    "application/vnd.google-apps.document": "https://docs.google.com/document/d/{}",
    "application/vnd.google-apps.spreadsheet": (
        "https://docs.google.com/spreadsheets/d/{}"
    ),
    "application/vnd.google-apps.presentation": (
        "https://docs.google.com/presentation/d/{}"
    ),
}
SKIP_BINARY: Final = "binary file, not read"
SKIP_NOT_TEXT: Final = "not UTF-8 text, not read"
SKIP_DRIVE_PAGE: Final = "Google Drive did not serve the file directly"


def _allowed_host(host: str) -> bool:
    return host in _FETCHED_HOSTS or _GOOGLE_CONTENT(host)


def _policy(max_bytes: int) -> FetchPolicy:
    return FetchPolicy(
        schemes=frozenset({"https"}),
        ports=frozenset({443}),
        allowed_hosts=_allowed_host,
        redirect_policy="revalidate_any",
        mime_allow_list=None,
        max_bytes=max_bytes,
        total_timeout=20.0,
        connect_timeout=5.0,
        max_redirects=4,
    )


def _unsafe(details: str) -> Exception:
    return ExternalSourceNotAllowedError(params={"url": ""}, support_details=details)


def _failed(details: str) -> Exception:
    if details == "file too large":
        return ExternalSourceTooLargeError(params={"max_bytes": MAX_FILE_BYTES})
    return ExternalSourceUnavailableError(support_details=details)


def as_text(data: bytes, content_type: str) -> tuple[str, str]:
    """The text of a body and an empty note, or no text and why it was skipped."""
    if content_type.startswith(_BINARY_PREFIXES) or content_type in _BINARY_TYPES:
        if b"\x00" in data[:8192] or not _utf8(data):
            return "", SKIP_BINARY
    if b"\x00" in data[:8192]:
        return "", SKIP_BINARY
    text = _utf8(data)
    if text is None:
        return "", SKIP_NOT_TEXT
    return text, ""


def _utf8(data: bytes) -> str | None:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


class HttpExternalSourceReader:
    """Reads public GitHub repositories and Google Drive links (read-only)."""

    def __init__(
        self,
        *,
        github_token: str | None = None,
        drive_api_key: str | None = None,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """Keep the optional keys; the resolver and transport are replaceable."""
        self._github_token = github_token or None
        self._drive_api_key = drive_api_key or None
        self._files = SafeFetcher(
            _policy(MAX_FILE_BYTES),
            unsafe=_unsafe,
            failed=_failed,
            resolver=resolver,
            transport=transport,
        )
        self._api = SafeFetcher(
            _policy(MAX_API_BYTES),
            unsafe=_unsafe,
            failed=_failed,
            resolver=resolver,
            transport=transport,
        )
        self._public: dict[tuple[str, str], tuple[float, bool]] = {}

    # - - - Listing - - -

    async def list_repo(
        self, url: str, *, ref: str | None = None, path: str | None = None
    ) -> SourceListing:
        """List a repository (or one folder of it) or a Drive folder."""
        source = parse_source(url)
        if source.kind == "github":
            return await self._github_tree(source, ref, path)
        if source.kind == "drive_folder":
            return await self._drive_folder(source)
        entry = SourceEntry(
            name=source.label, path=source.file_id, kind="file", url=url.strip()
        )
        return SourceListing(source=source.label, entries=(entry,))

    async def _github_tree(
        self, source: SourceRef, ref: str | None, path: str | None
    ) -> SourceListing:
        tree_ref = valid_ref(ref) if ref else (source.ref or "HEAD")
        prefix = clean_path(path) if path is not None else source.path
        await self._require_public_repo(source)
        body = await self._api.fetch(
            f"https://api.github.com/repos/{quote(source.owner)}/"
            f"{quote(source.repo)}/git/trees/{quote(tree_ref, safe='/')}?recursive=1",
            headers=self._github_headers(),
        )
        data = _json(body)
        shown_ref = source.ref or ref or "HEAD"
        entries: list[SourceEntry] = []
        truncated = bool(data.get("truncated"))
        for item in data.get("tree") or []:
            item_path = str(item.get("path") or "")
            kind = {"blob": "file", "tree": "dir"}.get(str(item.get("type")))
            if kind is None or not item_path:
                continue
            if prefix and not item_path.startswith(prefix + "/"):
                continue
            if len(entries) >= MAX_LIST_ENTRIES:
                truncated = True
                break
            view = "blob" if kind == "file" else "tree"
            size = item.get("size")
            entries.append(
                SourceEntry(
                    name=item_path.rsplit("/", 1)[-1],
                    path=item_path,
                    kind="file" if kind == "file" else "dir",
                    url=(
                        f"https://github.com/{source.owner}/{source.repo}/{view}/"
                        f"{shown_ref}/{quote(item_path)}"
                    ),
                    size=size if isinstance(size, int) else None,
                )
            )
        label = f"{source.owner}/{source.repo}" + (f"/{prefix}" if prefix else "")
        return SourceListing(source=label, entries=tuple(entries), truncated=truncated)

    async def _drive_folder(self, source: SourceRef) -> SourceListing:
        if self._drive_api_key is None:
            raise ExternalSourceFolderError()
        query = urlencode(
            {
                "q": f"'{source.file_id}' in parents and trashed = false",
                "fields": "files(id,name,mimeType,size)",
                "pageSize": str(MAX_LIST_ENTRIES),
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
        )
        body = await self._api.fetch(
            f"https://www.googleapis.com/drive/v3/files?{query}",
            headers={"X-goog-api-key": self._drive_api_key, "User-Agent": _USER_AGENT},
        )
        entries: list[SourceEntry] = []
        for item in _json(body).get("files") or []:
            file_id, name = str(item.get("id") or ""), str(item.get("name") or "")
            mime = str(item.get("mimeType") or "")
            if not file_id:
                continue
            if mime == _FOLDER_MIME:
                link, kind = f"https://drive.google.com/drive/folders/{file_id}", "dir"
            elif mime in _DOC_URLS:
                link, kind = _DOC_URLS[mime].format(file_id), "file"
            else:
                link, kind = f"https://drive.google.com/file/d/{file_id}/view", "file"
            size = item.get("size")
            entries.append(
                SourceEntry(
                    name=name or file_id,
                    path=file_id,
                    kind="dir" if kind == "dir" else "file",
                    url=link,
                    size=int(size) if str(size or "").isdigit() else None,
                )
            )
        return SourceListing(
            source=source.label,
            entries=tuple(entries[:MAX_LIST_ENTRIES]),
            truncated=len(entries) > MAX_LIST_ENTRIES,
        )

    # - - - Reading - - -

    async def read_file(
        self, url: str, *, path: str | None = None, ref: str | None = None
    ) -> SourceFile:
        """Read one GitHub file, Drive file or Google Doc as text."""
        source = parse_source(url)
        if source.kind == "github":
            return await self._github_file(source, path, ref)
        if source.kind == "drive_folder":
            raise ExternalSourceNotAllowedError(
                params={"url": url[:200]}, support_details="a folder is listed"
            )
        target = _drive_download(source)
        body = await self._files.fetch(target, headers={"User-Agent": _USER_AGENT})
        if source.kind == "drive_file" and body.content_type == "text/html":
            return SourceFile(
                name=source.label,
                url=url.strip(),
                source=source.label,
                content_type=body.content_type,
                skipped=SKIP_DRIVE_PAGE,
            )
        text, skipped = as_text(body.data, body.content_type)
        return SourceFile(
            name=source.label,
            url=url.strip(),
            source=source.label,
            content_type=body.content_type or "text/plain",
            text=text,
            skipped=skipped,
        )

    async def _github_file(
        self, source: SourceRef, path: str | None, ref: str | None
    ) -> SourceFile:
        file_path = clean_path(path) if path else source.path
        if not file_path:
            raise ExternalSourceNotAllowedError(
                params={"url": f"{source.owner}/{source.repo}"},
                support_details="no file path",
            )
        file_ref = valid_ref(ref) if ref else (source.ref or "HEAD")
        body = await self._files.fetch(
            f"https://raw.githubusercontent.com/{quote(source.owner)}/"
            f"{quote(source.repo)}/{quote(file_ref, safe='/')}/{quote(file_path)}",
            headers={"User-Agent": _USER_AGENT},
        )
        text, skipped = as_text(body.data, body.content_type)
        label = f"{source.owner}/{source.repo}/{file_path}"
        return SourceFile(
            name=file_path.rsplit("/", 1)[-1],
            url=(
                f"https://github.com/{source.owner}/{source.repo}/blob/"
                f"{file_ref}/{quote(file_path)}"
            ),
            source=label,
            content_type=body.content_type or "text/plain",
            text=text,
            skipped=skipped,
        )

    async def _require_public_repo(self, source: SourceRef) -> None:
        """Refuse a repository unless GitHub reports it public.

        The tree request carries the server token, which may see private
        repositories; their file names must never reach a course user.
        """
        key = (source.owner.lower(), source.repo.lower())
        now = time.monotonic()
        cached = self._public.get(key)
        if cached is None or now - cached[0] > _PUBLIC_TTL_SECONDS:
            body = await self._api.fetch(
                f"https://api.github.com/repos/{quote(source.owner)}/"
                f"{quote(source.repo)}",
                headers=self._github_headers(),
            )
            data = _json(body)
            public = data.get("private") is False and (
                data.get("visibility") in (None, "public")
            )
            self._public[key] = (now, public)
            cached = self._public[key]
        if not cached[1]:
            raise ExternalSourceUnavailableError(
                support_details="repository is not public"
            )

    def _github_headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": _USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._github_token:
            headers["Authorization"] = f"Bearer {self._github_token}"
        return headers


def _drive_download(source: SourceRef) -> str:
    file_id = source.file_id
    if source.kind == "doc":
        return f"https://docs.google.com/document/d/{file_id}/export?format=txt"
    if source.kind == "sheet":
        return f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=csv"
    if source.kind == "slides":
        return f"https://docs.google.com/presentation/d/{file_id}/export/txt"
    return f"https://drive.google.com/uc?export=download&id={file_id}"


def _json(body: FetchedBody) -> dict[str, Any]:
    try:
        data = json.loads(body.data)
    except ValueError as exc:
        raise ExternalSourceUnavailableError(support_details="bad json") from exc
    if not isinstance(data, dict):
        raise ExternalSourceUnavailableError(support_details="bad json")
    return data
