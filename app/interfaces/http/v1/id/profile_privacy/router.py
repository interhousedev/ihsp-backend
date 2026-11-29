"""Routes /v1/id/me/profile-privacy (a student only)."""

from typing import Annotated, Any

from app.interfaces.http.v1.id.dependencies import ActorDep, ContainerDep
from app.interfaces.http.v1.id.profile_privacy.schemas import (
    InterestsDraftResponse,
    ProfilePrivacyBody,
    ProfilePrivacyResponse,
)
from app.modules.identity.application.profile_privacy import ProfilePrivacyChange

from fastapi import APIRouter, Header

router = APIRouter(prefix="/v1/id/me/profile-privacy", tags=["id-profile-privacy"])
_STUDENT_ONLY: dict[int | str, dict[str, Any]] = {
    403: {"description": "identity/profile-privacy-student-only"}
}


def _locale(header: str | None) -> str:
    """First supported language of Accept-Language (default en)."""
    for part in (header or "").split(","):
        code = part.split(";")[0].strip().lower()[:2]
        if code in ("uz", "ru", "en"):
            return code
    return "en"


async def get_profile_privacy(
    actor: ActorDep, container: ContainerDep
) -> ProfilePrivacyResponse:
    """Return the caller's privacy (defaults until the first save)."""
    return ProfilePrivacyResponse.of(
        await container.identity.profile_privacy.get(actor)
    )


async def put_profile_privacy(
    body: ProfilePrivacyBody, actor: ActorDep, container: ContainerDep
) -> ProfilePrivacyResponse:
    """Save the choices and confirm them."""
    saved = await container.identity.profile_privacy.save(
        actor, ProfilePrivacyChange(**body.model_dump())
    )
    return ProfilePrivacyResponse.of(saved)


async def import_admission_interests(
    actor: ActorDep,
    container: ContainerDep,
    accept_language: Annotated[str | None, Header()] = None,
) -> InterestsDraftResponse:
    """Draft interests from the caller's admission application; nothing is saved."""
    text = await container.identity.profile_privacy.import_admission(
        actor, _locale(accept_language)
    )
    return InterestsDraftResponse(interests=text)


router.add_api_route(
    "",
    get_profile_privacy,
    methods=["GET"],
    response_model=ProfilePrivacyResponse,
    responses=_STUDENT_ONLY,
)
router.add_api_route(
    "",
    put_profile_privacy,
    methods=["PUT"],
    response_model=ProfilePrivacyResponse,
    responses=_STUDENT_ONLY,
)
router.add_api_route(
    "/interests/import-admission",
    import_admission_interests,
    methods=["POST"],
    response_model=InterestsDraftResponse,
    responses={**_STUDENT_ONLY, 404: {"description": "identity/no-admission-data"}},
)
