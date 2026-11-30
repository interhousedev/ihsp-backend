"""The routes that keep the resume position of an interactive video."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.interfaces.http.v1.lms_learning.cache import PRIVATE_NO_STORE
from app.modules.lms.application.learning.video_position import (
    LearningVideoPositionView,
)
from app.shared.actor import Actor

from fastapi import Depends, Response
from pydantic import BaseModel, Field


class LearningVideoPositionBody(BaseModel):
    """`PUT .../blocks/{block_id}/position`: the current time of the video."""

    position_sec: float = Field(ge=0, le=24 * 3600, allow_inf_nan=False)


# The player saves on a throttle and on pause; the bound stops a script.
POSITION_LIMIT = 120
POSITION_WINDOW_SECONDS = 60


async def get_video_position(
    step_id: UUID,
    block_id: str,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> LearningVideoPositionView:
    """Return where I stopped in an interactive video."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    view: LearningVideoPositionView = (
        await container.lms.learning.get_video_position.execute(
            actor, step_id, block_id
        )
    )
    return view


async def save_video_position(
    step_id: UUID,
    block_id: str,
    body: LearningVideoPositionBody,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> LearningVideoPositionView:
    """Remember where I stopped in an interactive video."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    await container.rate_limiter.hit(
        f"lms:video-position:{actor.user_id}",
        limit=POSITION_LIMIT,
        window_seconds=POSITION_WINDOW_SECONDS,
    )
    view: LearningVideoPositionView = (
        await container.lms.learning.save_video_position.execute(
            actor, step_id, block_id, body.position_sec
        )
    )
    return view
