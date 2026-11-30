"""External sources: public GitHub repositories and Google Drive share links.

Provider: `app/bootstrap/adapters/external_sources.py` (SSRF-safe, read-only, no
user credentials). Consumers: the LMS AI reviewer and the LMS MCP tool
`read_external_source`.

A link is parsed here into a `SourceRef`; the reader never fetches the link as
given, it rebuilds the request URL from the parsed parts, so only the fixed hosts
below are ever contacted. Everything read is untrusted (student work or a stranger's
repository) and must reach a model only inside tags.
"""

import re
from dataclasses import dataclass
from typing import Final, Literal, Protocol
from urllib.parse import parse_qs, unquote, urlsplit

from app.shared.base_error import BaseError, ValidationFailedError

SourceKind = Literal["github", "drive_file", "drive_folder", "doc", "sheet", "slides"]
EntryKind = Literal["file", "dir"]

MAX_FILE_BYTES: Final = 1024 * 1024
"""Largest file the reader downloads (1 MB); a larger one is refused."""
MAX_LIST_ENTRIES: Final = 300
"""Entries a listing gives back at most (``truncated`` is then set)."""

SOURCE_HOSTS: Final = (
    "github.com",
    "api.github.com",
    "raw.githubusercontent.com",
    "drive.google.com",
    "docs.google.com",
    "www.googleapis.com",
    "drive.usercontent.google.com",
)
"""Hosts a source link may name (the reader also follows Google's export redirects
to ``*.googleusercontent.com``)."""

_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_REF = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")
_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{10,200}$")
_LINK = re.compile(
    r"https://(?:github\.com|raw\.githubusercontent\.com|drive\.google\.com"
    r"|docs\.google\.com)/[^\s<>\"'`)\]]+",
    re.IGNORECASE,
)
_DOC_KINDS: Final[dict[str, SourceKind]] = {
    "document": "doc",
    "spreadsheets": "sheet",
    "presentation": "slides",
}


class ExternalSourceNotAllowedError(ValidationFailedError):
    """The link is not a public GitHub or Drive link we may read (params: url)."""

    code = "external-source/not-allowed"
    message_key = "external-source-not-allowed"


class ExternalSourceUnavailableError(BaseError):
    """The source could not be read: private, missing, rate limited or down."""

    code = "external-source/unavailable"
    status = 502
    message_key = "external-source-unavailable"


class ExternalSourceTooLargeError(ValidationFailedError):
    """The file is larger than the reader takes (params: max_bytes)."""

    code = "external-source/too-large"
    message_key = "external-source-too-large"


class ExternalSourceFolderError(ValidationFailedError):
    """A Drive folder cannot be listed: no Drive API key is configured."""

    code = "external-source/folder-unsupported"
    message_key = "external-source-folder-unsupported"


@dataclass(frozen=True, slots=True)
class SourceRef:
    """A parsed source link; request URLs are built from these parts only."""

    kind: SourceKind
    owner: str = ""  # GitHub
    repo: str = ""  # GitHub
    ref: str = ""  # GitHub branch, tag or commit; "" = default branch
    path: str = ""  # GitHub path inside the repository
    file_id: str = ""  # Drive or Docs id

    @property
    def key(self) -> str:
        """What one link grants: a whole GitHub repository or one Drive item."""
        if self.kind == "github":
            return f"github:{self.owner}/{self.repo}".lower()
        return f"drive:{self.file_id}"

    @property
    def label(self) -> str:
        """A short human name of the source (shown to the learner)."""
        if self.kind == "github":
            base = f"{self.owner}/{self.repo}"
            return f"{base}/{self.path}" if self.path else base
        return f"Google {_KIND_LABEL[self.kind]} {self.file_id[:8]}"


_KIND_LABEL: Final[dict[SourceKind, str]] = {
    "github": "GitHub",
    "drive_file": "Drive file",
    "drive_folder": "Drive folder",
    "doc": "Doc",
    "sheet": "Sheet",
    "slides": "Slides",
}


@dataclass(frozen=True, slots=True)
class SourceEntry:
    """One file or folder of a listing; ``url`` can be passed to ``read_file``."""

    name: str
    path: str
    kind: EntryKind
    url: str
    size: int | None = None


@dataclass(frozen=True, slots=True)
class SourceListing:
    """The files of a repository (or a folder of it) or of a Drive folder."""

    source: str
    entries: tuple[SourceEntry, ...]
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class SourceFile:
    """One file read as text; ``skipped`` explains why ``text`` is empty."""

    name: str
    url: str
    source: str
    content_type: str
    text: str = ""
    skipped: str = ""


class ExternalSourceReader(Protocol):
    """Reads public GitHub repositories and Google Drive share links."""

    async def list_repo(
        self, url: str, *, ref: str | None = None, path: str | None = None
    ) -> SourceListing:
        """List a repository (optionally one folder and ref) or a Drive folder.

        Raises ExternalSourceNotAllowedError, ExternalSourceFolderError,
        ExternalSourceTooLargeError or ExternalSourceUnavailableError.
        """
        ...

    async def read_file(
        self, url: str, *, path: str | None = None, ref: str | None = None
    ) -> SourceFile:
        """Read one file as text: a GitHub file, a Drive file or a Google Doc.

        ``path`` and ``ref`` pick a file of a repository link. A binary file comes
        back with ``skipped`` set. Raises the errors of ``list_repo``.
        """
        ...


def _not_allowed(url: str) -> ExternalSourceNotAllowedError:
    return ExternalSourceNotAllowedError(params={"url": url[:200]})


def clean_path(path: str) -> str:
    """A repository path without leading or trailing slashes; refuses ``..``."""
    parts = [p for p in unquote(path).strip().split("/") if p]
    if any(p in (".", "..") or "\\" in p for p in parts):
        raise _not_allowed(path)
    return "/".join(parts)


def parse_source(url: str) -> SourceRef:  # noqa: C901 - one branch per link form
    """Parse a public GitHub or Google Drive link; anything else is refused."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError as exc:
        raise _not_allowed(url) from exc
    if parts.scheme != "https" or parts.username or parts.password:
        raise _not_allowed(url)
    if port not in (None, 443):
        raise _not_allowed(url)
    segments = [unquote(s) for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    if host in ("github.com", "www.github.com"):
        return _github(url, segments, raw=False)
    if host == "raw.githubusercontent.com":
        return _github(url, segments, raw=True)
    if host == "docs.google.com" and len(segments) >= 3 and segments[1] == "d":
        kind = _DOC_KINDS.get(segments[0])
        if kind is not None:
            return _drive(url, kind, segments[2])
    if host == "drive.google.com":
        if "folders" in segments:
            index = segments.index("folders")
            if index + 1 < len(segments):
                return _drive(url, "drive_folder", segments[index + 1])
        if len(segments) >= 3 and segments[0] == "file" and segments[1] == "d":
            return _drive(url, "drive_file", segments[2])
        if segments[:1] in (["open"], ["uc"]) and query.get("id"):
            return _drive(url, "drive_file", query["id"][0])
    raise _not_allowed(url)


def _github(url: str, segments: list[str], *, raw: bool) -> SourceRef:
    if len(segments) < 2:
        raise _not_allowed(url)
    owner, repo = segments[0], segments[1].removesuffix(".git")
    if not _OWNER.match(owner) or not _REPO.match(repo) or repo in (".", ".."):
        raise _not_allowed(url)
    ref, path = _github_ref(url, segments, raw=raw)
    return SourceRef(
        kind="github", owner=owner, repo=repo, ref=ref, path=clean_path(path)
    )


def _github_ref(url: str, segments: list[str], *, raw: bool) -> tuple[str, str]:
    """The ref and the path inside the repository of a GitHub link."""
    ref, path = "", ""
    if raw and len(segments) >= 3:
        ref, path = segments[2], "/".join(segments[3:])
    elif not raw and len(segments) >= 4 and segments[2] in ("tree", "blob"):
        ref, path = segments[3], "/".join(segments[4:])
    elif not raw and len(segments) > 2:
        raise _not_allowed(url)
    if ref:
        try:
            ref = valid_ref(ref)
        except ExternalSourceNotAllowedError as exc:
            raise _not_allowed(url) from exc
    return ref, path


def _drive(url: str, kind: SourceKind, file_id: str) -> SourceRef:
    if not _DRIVE_ID.match(file_id):
        raise _not_allowed(url)
    return SourceRef(kind=kind, file_id=file_id)


def valid_ref(ref: str) -> str:
    """A GitHub ref given apart from the link; refuses odd characters and ``..``."""
    ref = ref.strip()
    if not _REF.match(ref) or ".." in ref:
        raise ExternalSourceNotAllowedError(params={"url": ref[:200]})
    return ref


def find_source_links(*texts: str) -> list[str]:
    """Every GitHub or Google Drive link in the texts that parses, in order, unique."""
    found: dict[str, None] = {}
    for text in texts:
        for match in _LINK.finditer(text or ""):
            link = match.group(0).rstrip(".,;:!?")
            try:
                parse_source(link)
            except ExternalSourceNotAllowedError:
                continue
            found.setdefault(link, None)
    return list(found)
