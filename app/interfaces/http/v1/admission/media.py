"""Serve only logo and cover URLs that live in our own storage.

The web apps' Content Security Policy allows images from our storage only, so an
external (for example Wikimedia) address would be blocked in the browser. Such
addresses are answered as null and the apps draw their monogram instead; the
`admission_mirror_media.py` job copies them into storage.
"""

from app.modules.admission.infrastructure.media_mirror import PREFIX, media_route_base
from app.settings import Settings

_own_base: str | None = None


def configure_served_media(settings: Settings) -> None:
    """Remember the media route prefix; called once by the HTTP process."""
    global _own_base
    _own_base = f"{media_route_base(settings.urls.api)}/{PREFIX}"


def served_media(url: str | None) -> str | None:
    """Return `url` when it is in our storage, else None.

    Before `configure_served_media` runs (unit tests) every URL is kept.
    """
    if not url:
        return None
    if _own_base is None or url.startswith(_own_base):
        return url
    return None
