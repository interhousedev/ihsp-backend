"""Approved embed providers: URL validation, normalisation and frame origins.

An HTML block with ``source="embed"`` and an ``<iframe>`` in a text block frame a
page of one of these providers directly in the lesson, or a page of an origin
that staff added to the approved list at runtime (``custom``; checked when the
lesson renders, so removing an origin turns its frames into links). An uploaded
widget may frame a subset of the built-in origins (its ``allowed_sources``).
Every embed also has a link that opens the page in a new tab. The Scratch editor
answers ``X-Frame-Options: SAMEORIGIN``, so it is a link only; the TurboWarp
editor (a Scratch mod) may be framed.
"""

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final
from urllib.parse import parse_qs, urlsplit


class EmbedUrlError(ValueError):
    """The URL is not a page of an approved embed provider."""


@dataclass(frozen=True, slots=True)
class Embed:
    """A normalised embed: what the frame loads and what the link opens."""

    provider: str
    embed_url: str
    open_url: str
    frame_origin: str


@dataclass(frozen=True, slots=True)
class EmbedProvider:
    """A provider: its hosts, the origin it is framed from, and its URL parser."""

    id: str
    label: str
    hosts: frozenset[str]
    frame_origin: str
    parse: Callable[[str, dict[str, list[str]]], Embed | None]
    url_patterns: tuple[str, ...] = ()


_SCRATCH_PATH = re.compile(
    r"^/projects/(\d{1,12})(?:/(?:embed|editor|fullscreen|remixes))?/?$"
)
_YOUTUBE_ID = r"([A-Za-z0-9_-]{11})"
_YOUTUBE_PATH = re.compile(rf"^/(?:embed|shorts|live|v)/{_YOUTUBE_ID}/?$")
_VIMEO_PATH = re.compile(r"^/(?:video/)?(\d{1,12})(?:/([0-9a-f]{6,20}))?/?$")
_VIMEO_HASH = re.compile(r"^[0-9a-f]{6,20}$")
_GEOGEBRA_PATH = re.compile(
    r"^/(?:m|calculator|classic|graphing|geometry|3d|material/iframe/id)"
    r"/([A-Za-z0-9]{4,20})(?:/.*)?$"
)
_DESMOS_PATH = re.compile(r"^/calculator/([A-Za-z0-9]{4,20})/?$")
_SCRATCH_EDITOR = re.compile(r"^/projects/editor/?$")
_TURBOWARP_PROJECT = re.compile(r"^/(\d{1,12})(?:/(embed|fullscreen|editor))?/?$")
_TURBOWARP_EDITOR = re.compile(r"^/(?:editor/?)?$")
_TUTORIAL = re.compile(r"[\w-]{1,64}")
_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _scratch(path: str, query: dict[str, list[str]]) -> Embed | None:
    """``/projects/{id}`` (page, editor, embed or fullscreen) -> the embed player.

    The bare editor (``/projects/editor/``, ``?tutorial=`` kept) is accepted as a
    link: Scratch forbids framing it (``X-Frame-Options: SAMEORIGIN``).
    """
    if _SCRATCH_EDITOR.match(path):
        tutorial = (query.get("tutorial") or [""])[0]
        suffix = f"?tutorial={tutorial}" if _TUTORIAL.fullmatch(tutorial) else ""
        editor = f"https://scratch.mit.edu/projects/editor/{suffix}"
        return Embed("scratch", editor, editor, SCRATCH_ORIGIN)
    match = _SCRATCH_PATH.match(path)
    if not match:
        return None
    base = f"https://scratch.mit.edu/projects/{match[1]}"
    return Embed("scratch", f"{base}/embed", f"{base}/editor/", SCRATCH_ORIGIN)


def _turbowarp(path: str, _query: dict[str, list[str]]) -> Embed | None:
    """A TurboWarp project (player or editor) or the empty editor; all framable."""
    if _TURBOWARP_EDITOR.match(path):
        editor = f"{TURBOWARP_ORIGIN}/editor"
        return Embed("turbowarp", editor, editor, TURBOWARP_ORIGIN)
    match = _TURBOWARP_PROJECT.match(path)
    if not match:
        return None
    base = f"{TURBOWARP_ORIGIN}/{match[1]}"
    frame = f"{base}/editor" if match[2] == "editor" else f"{base}/embed"
    return Embed("turbowarp", frame, f"{base}/editor", TURBOWARP_ORIGIN)


def _youtube_embed(video_id: str) -> Embed:
    """The privacy-enhanced player of a YouTube video."""
    return Embed(
        "youtube",
        f"https://www.youtube-nocookie.com/embed/{video_id}",
        f"https://www.youtube.com/watch?v={video_id}",
        YOUTUBE_ORIGIN,
    )


def _youtube(path: str, query: dict[str, list[str]]) -> Embed | None:
    """``/watch?v=``, ``/embed/``, ``/shorts/`` and ``/live/`` links."""
    if path.rstrip("/") == "/watch":
        video_id = (query.get("v") or [""])[0]
        if re.fullmatch(_YOUTUBE_ID, video_id):
            return _youtube_embed(video_id)
        return None
    match = _YOUTUBE_PATH.match(path)
    return _youtube_embed(match[1]) if match else None


def _youtu_be(path: str, _query: dict[str, list[str]]) -> Embed | None:
    """``youtu.be/{id}`` short links."""
    match = re.fullmatch(rf"/{_YOUTUBE_ID}/?", path)
    return _youtube_embed(match[1]) if match else None


def _vimeo(path: str, query: dict[str, list[str]]) -> Embed | None:
    """``vimeo.com/{id}`` and ``player.vimeo.com/video/{id}``; keeps the hash."""
    match = _VIMEO_PATH.match(path)
    if not match:
        return None
    video_id, secret = match[1], match[2] or (query.get("h") or [""])[0]
    suffix = f"?h={secret}" if secret and _VIMEO_HASH.match(secret) else ""
    page = f"https://vimeo.com/{video_id}" + (f"/{secret}" if suffix else "")
    player = f"https://player.vimeo.com/video/{video_id}{suffix}"
    return Embed("vimeo", player, page, VIMEO_ORIGIN)


def _geogebra(path: str, _query: dict[str, list[str]]) -> Embed | None:
    """A GeoGebra material (``/m/{id}`` and the app links of a material)."""
    match = _GEOGEBRA_PATH.match(path)
    if not match:
        return None
    material = match[1]
    return Embed(
        "geogebra",
        f"https://www.geogebra.org/material/iframe/id/{material}",
        f"https://www.geogebra.org/m/{material}",
        GEOGEBRA_ORIGIN,
    )


def _desmos(path: str, _query: dict[str, list[str]]) -> Embed | None:
    """A saved Desmos graph ``/calculator/{id}``."""
    match = _DESMOS_PATH.match(path)
    if not match:
        return None
    page = f"https://www.desmos.com/calculator/{match[1]}"
    return Embed("desmos", f"{page}?embed", page, DESMOS_ORIGIN)


SCRATCH_ORIGIN: Final = "https://scratch.mit.edu"
YOUTUBE_ORIGIN: Final = "https://www.youtube-nocookie.com"
VIMEO_ORIGIN: Final = "https://player.vimeo.com"
GEOGEBRA_ORIGIN: Final = "https://www.geogebra.org"
DESMOS_ORIGIN: Final = "https://www.desmos.com"
TURBOWARP_ORIGIN: Final = "https://turbowarp.org"

PROVIDERS: Final[tuple[EmbedProvider, ...]] = (
    EmbedProvider(
        "scratch",
        "Scratch",
        frozenset({"scratch.mit.edu", "www.scratch.mit.edu"}),
        SCRATCH_ORIGIN,
        _scratch,
        ("https://scratch.mit.edu/projects/<id>[/embed|/editor|/fullscreen]",),
    ),
    EmbedProvider(
        "youtube",
        "YouTube",
        frozenset(
            {
                "youtube.com",
                "www.youtube.com",
                "m.youtube.com",
                "youtube-nocookie.com",
                "www.youtube-nocookie.com",
            }
        ),
        YOUTUBE_ORIGIN,
        _youtube,
        (
            "https://www.youtube.com/watch?v=<id>",
            "https://www.youtube.com/(embed|shorts|live)/<id>",
        ),
    ),
    EmbedProvider(
        "youtube",
        "YouTube",
        frozenset({"youtu.be"}),
        YOUTUBE_ORIGIN,
        _youtu_be,
        ("https://youtu.be/<id>",),
    ),
    EmbedProvider(
        "vimeo",
        "Vimeo",
        frozenset({"vimeo.com", "www.vimeo.com", "player.vimeo.com"}),
        VIMEO_ORIGIN,
        _vimeo,
        ("https://vimeo.com/<id>[/<hash>]", "https://player.vimeo.com/video/<id>"),
    ),
    EmbedProvider(
        "geogebra",
        "GeoGebra",
        frozenset({"geogebra.org", "www.geogebra.org"}),
        GEOGEBRA_ORIGIN,
        _geogebra,
        (
            "https://www.geogebra.org/(m|calculator|classic|graphing|geometry|3d)/<id>",
            "https://www.geogebra.org/material/iframe/id/<id>",
        ),
    ),
    EmbedProvider(
        "desmos",
        "Desmos",
        frozenset({"desmos.com", "www.desmos.com"}),
        DESMOS_ORIGIN,
        _desmos,
        ("https://www.desmos.com/calculator/<id>",),
    ),
    EmbedProvider(
        "turbowarp",
        "TurboWarp",
        frozenset({"turbowarp.org", "www.turbowarp.org"}),
        TURBOWARP_ORIGIN,
        _turbowarp,
        (
            "https://turbowarp.org/<id>[/embed|/editor]",
            "https://turbowarp.org/editor",
        ),
    ),
)


def approved_frame_origins() -> tuple[str, ...]:
    """Every origin a lesson may frame, sorted (for ``frame-src``)."""
    return tuple(sorted({provider.frame_origin for provider in PROVIDERS}))


def normalize_embed(url: str, *, allow_custom: bool = False) -> Embed:
    """Return the embed of a provider page, editor or player URL.

    Only ``https`` (or ``http``, upgraded) URLs without credentials or ports on
    an approved host are accepted. With ``allow_custom`` an ``https`` page of any
    other host is kept as is (provider ``custom``): whether its origin is approved
    is decided when the lesson renders, against the runtime list.

    Raises:
        EmbedUrlError: The URL is not a recognised page of an approved provider.
    """
    raw = url.strip()
    if not raw or len(raw) > 2000:
        raise EmbedUrlError("an embed needs a URL of at most 2000 characters")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise EmbedUrlError("the embed URL is malformed") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("https", "http") or parts.username or port:
        raise EmbedUrlError("an embed URL must be a plain https link")
    provider = next((p for p in PROVIDERS if host in p.hosts), None)
    if provider is not None:
        embed = provider.parse(parts.path or "/", parse_qs(parts.query))
        if embed is None:
            raise EmbedUrlError(
                f"not a {provider.label} page that can be embedded: {raw}"
            )
        return embed
    if allow_custom and parts.scheme.lower() == "https" and _HOST.match(host):
        return Embed("custom", raw, raw, f"https://{host}")
    names = ", ".join(sorted({p.label for p in PROVIDERS}))
    raise EmbedUrlError(f"embeds are limited to {names}")


def normalize_custom_origin(origin: str) -> str:
    """Return ``https://host`` for an origin staff want to approve.

    A bare host or a page URL is reduced to its origin. Only ``https`` hostnames
    (no IP, port, credentials) are accepted.

    Raises:
        EmbedUrlError: The value is not an https origin.
    """
    raw = origin.strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise EmbedUrlError(f"not an https origin: {origin}") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() != "https" or parts.username or port:
        raise EmbedUrlError(f"not an https origin: {origin}")
    if not _HOST.match(host):
        raise EmbedUrlError(f"not an https origin: {origin}")
    return f"https://{host}"


_IFRAME_SRC = re.compile(r'(<iframe\b[^>]*?\bsrc=")([^"]*)(")')


def normalize_iframes(text: str) -> str:
    """Rewrite each sanitized ``<iframe src>`` of a provider to its embed URL.

    A pasted YouTube watch page, Scratch project page or TurboWarp page becomes
    the player that may be framed; other sources stay as they are (approved or
    not when the lesson renders).
    """

    def replace(match: re.Match[str]) -> str:
        try:
            embed = normalize_embed(html.unescape(match[2]))
        except EmbedUrlError:
            return match[0]
        return f"{match[1]}{html.escape(embed.embed_url)}{match[3]}"

    return _IFRAME_SRC.sub(replace, text)


def normalize_frame_origin(origin: str) -> str:
    """Return an approved origin in canonical form.

    Raises:
        EmbedUrlError: The origin is not one of ``approved_frame_origins()``.
    """
    candidate = origin.strip().rstrip("/").lower()
    if candidate not in approved_frame_origins():
        raise EmbedUrlError(f"not an approved frame source: {origin}")
    return candidate
