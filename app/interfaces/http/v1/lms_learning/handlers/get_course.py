"""GET /v1/lms/courses/{slug}: the course page."""

from typing import Annotated

from app.bootstrap.container import Container
from app.interfaces.http.dependencies import get_actor, get_container
from app.interfaces.http.v1.lms_learning.cache import PRIVATE_NO_STORE
from app.modules.lms.application.learning.views import LearningCoursePageView
from app.shared.actor import Actor

from fastapi import Depends, Query, Response


async def get_course(
    slug: str,
    response: Response,
    actor: Annotated[Actor, Depends(get_actor)],
    container: Annotated[Container, Depends(get_container)],
    lang: Annotated[str | None, Query(max_length=8)] = None,
) -> LearningCoursePageView:
    """Show the course in `lang`: description, staff, outline and my progress."""
    response.headers["Cache-Control"] = PRIVATE_NO_STORE
    page: LearningCoursePageView = await container.lms.learning.get_course_page.execute(
        actor, slug, lang
    )
    return page
