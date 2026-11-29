"""Routes /v1/lms/embed-origins: the sites LMS lessons may frame.

Reading is public (guests open public lessons too). Only administrators change the
list: it is a platform-wide trust list.
"""

from typing import Annotated
from urllib.parse import urlsplit

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_container, require_roles
from app.modules.admin.application.embed_origins import (
    EDITOR_ROLES,
    LABEL_MAX_LENGTH,
    MAX_ORIGINS,
    EmbedOrigin,
)
from app.shared.actor import Actor

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/v1/lms/embed-origins", tags=["lms-embed-origins"])

ContainerDep = Annotated[Container, Depends(get_container)]
EditorActor = Annotated[Actor, Depends(require_roles(*EDITOR_ROLES))]


class EmbedOriginItem(BaseModel):
    """One approved origin."""

    model_config = ConfigDict(extra="forbid")

    origin: str = Field(max_length=300, description="`https://host`.")
    label: str = Field(default="", max_length=LABEL_MAX_LENGTH)


class EmbedOriginResponse(EmbedOriginItem):
    """An approved origin; `builtin` ones cannot be removed."""

    builtin: bool

    @classmethod
    def of(cls, item: EmbedOrigin) -> "EmbedOriginResponse":
        """Build from the service value."""
        return cls(origin=item.origin, label=item.label, builtin=item.builtin)


class EmbedOriginsBody(BaseModel):
    """The full list of added origins (built-in ones are implied)."""

    model_config = ConfigDict(extra="forbid")

    origins: list[EmbedOriginItem] = Field(max_length=MAX_ORIGINS)


def _own_origins(container: Container) -> frozenset[str]:
    """The https origins of the platform's own apps and API."""
    urls = container.settings.urls.model_dump().values()
    hosts = {urlsplit(str(url)).hostname for url in urls}
    return frozenset(f"https://{host}" for host in hosts if host)


@router.get("", response_model=list[EmbedOriginResponse])
async def list_embed_origins(container: ContainerDep) -> list[EmbedOriginResponse]:
    """Return the built-in origins, then the ones administrators added."""
    items = await container.admin.embed_origins.all()
    return [EmbedOriginResponse.of(item) for item in items]


@router.put("", response_model=list[EmbedOriginResponse])
async def put_embed_origins(
    body: EmbedOriginsBody, container: ContainerDep, actor: EditorActor
) -> list[EmbedOriginResponse]:
    """Replace the added origins; returns the whole list (422 for a bad origin)."""
    service = container.admin.embed_origins
    await service.replace(
        actor,
        [(item.origin, item.label) for item in body.origins],
        _own_origins(container),
    )
    return [EmbedOriginResponse.of(item) for item in await service.all()]
