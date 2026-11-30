"""`GET /v1/admission/org-media/{name}`: logos and covers of the catalog.

The mirrored images live in a private bucket (the storage provider ignores
public-read ACLs), so the stored URL is this route; it redirects to a short-lived
presigned GET. The images are public catalog data: no sign-in is needed, and the
name (a sha256 and a raster extension) is the only input.
"""

from typing import Annotated

from app.interfaces.http.v1.admission.deps import ContainerDep
from app.modules.admission.infrastructure.media_mirror import EXTENSIONS, PREFIX

from fastapi import APIRouter, Path, status
from fastapi.responses import RedirectResponse

router = APIRouter(prefix="/v1/admission", tags=["admission"])

PRESIGN_SECONDS = 3600
"""Lifetime of the presigned URL; the redirect is cached a little less."""

_TYPES = {ext: content_type for content_type, ext in EXTENSIONS.items()}
_NAME = r"^[0-9a-f]{64}\.(png|jpg|webp|gif)$"

MediaName = Annotated[str, Path(pattern=_NAME, max_length=72)]


async def get_org_media(name: MediaName, container: ContainerDep) -> RedirectResponse:
    """Redirect to a presigned URL of one mirrored logo or cover."""
    url = await container.files.storage.presign_get(
        f"{PREFIX}{name}",
        filename=name,
        inline=True,
        content_type=_TYPES[name.rsplit(".", 1)[1]],
        expires=PRESIGN_SECONDS,
    )
    return RedirectResponse(
        url,
        status_code=status.HTTP_302_FOUND,
        headers={
            "Cache-Control": f"public, max-age={PRESIGN_SECONDS - 300}",
            "Referrer-Policy": "no-referrer",
        },
    )


router.add_api_route(
    "/org-media/{name}",
    get_org_media,
    methods=["GET"],
    status_code=status.HTTP_302_FOUND,
    response_class=RedirectResponse,
    operation_id="admission_get_org_media",
)
