"""Absolute API URLs of course covers, banners and badge images.

A view used to return ``/files/<id>``, which no host serves. It now returns the
API route that redirects to a short-lived presigned URL of the image the course
or badge currently has: ``{api}/v1/lms/courses/<id>/cover?v=<file>&s=<sig>``.
``v`` busts the browser cache when the image changes; ``s`` is an HMAC of the
route and the file, so the ``<img>`` of a signed-in viewer (which sends no
Bearer token) loads an image of a private course. Only views that already
checked the viewer's access emit a signature, and it opens only that image.

The API origin and key are set once per process by `configure_media_urls` (LMS
wiring); the defaults serve tests and scripts that never wire the module.
"""

import hashlib
import hmac
from typing import Final, Literal
from uuid import UUID

MEDIA_URL_SECONDS: Final = 900
"""Lifetime of the presigned URL the routes redirect to."""

MEDIA_MAX_AGE: Final = 840
"""Browser cache of the redirect, a little under the presigned lifetime."""

CourseMedia = Literal["cover", "banner"]


class MediaUrls:
    """Builds and checks the signed image URLs."""

    def __init__(self, api_base: str, key: bytes) -> None:
        """Store the API origin and the signing key."""
        self.api_base = api_base.rstrip("/")
        self.key = key

    def _sign(self, subject: str, owner_id: UUID, file_id: UUID) -> str:
        message = f"{subject}:{owner_id}:{file_id}".encode()
        return hmac.new(self.key, message, hashlib.sha256).hexdigest()[:32]

    def valid(
        self, subject: str, owner_id: UUID, file_id: UUID, signature: str | None
    ) -> bool:
        """Tell whether ``signature`` was issued for this image."""
        if not signature:
            return False
        expected = self._sign(subject, owner_id, file_id)
        return hmac.compare_digest(expected, signature)

    def course(
        self, course_id: UUID, kind: CourseMedia, file_id: UUID | None
    ) -> str | None:
        """Return the URL of the course cover or banner, None without one."""
        if file_id is None:
            return None
        sig = self._sign(kind, course_id, file_id)
        return f"{self.api_base}/v1/lms/courses/{course_id}/{kind}?v={file_id}&s={sig}"

    def badge(self, badge_id: UUID, file_id: UUID | None) -> str | None:
        """Return the URL of the badge image, None without one."""
        if file_id is None:
            return None
        sig = self._sign("badge", badge_id, file_id)
        return f"{self.api_base}/v1/lms/badges/{badge_id}/image?v={file_id}&s={sig}"


_urls = MediaUrls("http://localhost:8000", b"ihsp-lms-media-test-key")


def configure_media_urls(urls: MediaUrls) -> None:
    """Set the API origin and key of this process (called by the LMS wiring)."""
    global _urls
    _urls = urls


def media_urls() -> MediaUrls:
    """Return the URL builder of this process."""
    return _urls
