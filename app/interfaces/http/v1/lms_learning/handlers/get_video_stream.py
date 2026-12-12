"""GET /v1/lms/courses/{id}/steps/{step_id}/blocks/{block_id}/video and /captions."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.modules.lms.application.learning.views import (
    VideoCaptionsView,
    VideoStreamView,
)
from app.shared.actor import Actor

from fastapi import Depends, Response


async def get_video_stream(
    course_id: UUID | str,
    step_id: UUID,
    block_id: str,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> VideoStreamView:
    """Return a presigned GET URL of an uploaded video (enrolled or staff)."""
    response.headers["Cache-Control"] = "no-store"
    resolved = await container.lms.learning.resolve_course_id.execute(course_id)
    view: VideoStreamView = await container.lms.learning.get_video_stream.execute(
        actor, resolved, step_id, block_id
    )
    return view


async def get_video_captions(
    course_id: UUID | str,
    step_id: UUID,
    block_id: str,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
) -> VideoCaptionsView:
    """Return presigned GET URLs of a video's WebVTT caption tracks."""
    response.headers["Cache-Control"] = "no-store"
    resolved = await container.lms.learning.resolve_course_id.execute(course_id)
    view: VideoCaptionsView = await container.lms.learning.get_video_captions.execute(
        actor, resolved, step_id, block_id
    )
    return view
