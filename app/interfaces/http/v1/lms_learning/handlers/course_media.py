"""Course covers, banners and badge images: a redirect to a presigned URL.

`GET /v1/lms/courses/{course_id}/cover`, `.../banner` and
`GET /v1/lms/badges/{badge_id}/image`. The image is always the one the course or
badge has now, never a file id from the client; `v` only busts the browser cache.
"""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_container, get_optional_actor
from app.modules.lms.application.media_urls import MEDIA_MAX_AGE, CourseMedia
from app.shared.actor import Actor

from fastapi import Depends, Query
from fastapi.responses import RedirectResponse

SignatureQuery = Annotated[str | None, Query(alias="s", max_length=64)]
VersionQuery = Annotated[str | None, Query(alias="v", max_length=64)]


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(
        url,
        status_code=302,
        headers={
            "Cache-Control": f"private, max-age={MEDIA_MAX_AGE}",
            "Referrer-Policy": "no-referrer",
        },
    )


async def _course_media(
    container: Container,
    viewer: Actor | None,
    course_id: UUID,
    kind: CourseMedia,
    signature: str | None,
) -> RedirectResponse:
    url = await container.lms.learning.get_course_media.execute(
        viewer, course_id, kind, signature
    )
    return _redirect(url)


async def get_course_cover(
    course_id: UUID,
    viewer: Annotated[Actor | None, Depends(get_optional_actor)],
    container: Annotated[Container, Depends(get_container)],
    signature: SignatureQuery = None,
    version: VersionQuery = None,
) -> RedirectResponse:
    """Redirect to the cover; public courses for anyone, others need access."""
    return await _course_media(container, viewer, course_id, "cover", signature)


async def get_course_banner(
    course_id: UUID,
    viewer: Annotated[Actor | None, Depends(get_optional_actor)],
    container: Annotated[Container, Depends(get_container)],
    signature: SignatureQuery = None,
    version: VersionQuery = None,
) -> RedirectResponse:
    """Redirect to the banner; public courses for anyone, others need access."""
    return await _course_media(container, viewer, course_id, "banner", signature)


async def get_badge_image(
    badge_id: UUID,
    container: Annotated[Container, Depends(get_container)],
    signature: SignatureQuery = None,
    version: VersionQuery = None,
) -> RedirectResponse:
    """Redirect to the badge image of a signed URL or a publicly viewable course."""
    url = await container.lms.badges.image_url(badge_id, signature)
    return _redirect(url)
