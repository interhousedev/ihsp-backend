"""GET /v1/lms/courses/{id}/steps/{step_id}: a step as a student sees it."""

from typing import Annotated
from uuid import UUID

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.interfaces.http.v1.lms_learning.cache import PRIVATE_NO_STORE
from app.modules.lms.application.learning.views import LearningStepView
from app.shared.actor import Actor

from fastapi import Depends, Query, Response


async def get_step(
    course_id: UUID | str,
    step_id: UUID,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningStepView:
    """Return the live step in `lang` (source fallback), with the caller's state."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    resolved = await container.lms.learning.resolve_course_id.execute(course_id)
    view: LearningStepView = await container.lms.learning.get_step_view.execute(
        actor, resolved, step_id, lang
    )
    return view
