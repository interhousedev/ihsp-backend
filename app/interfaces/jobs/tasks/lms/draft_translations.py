"""Task `lms.draft_translations`: AI drafts of a course's missing and stale fields."""

from uuid import UUID

from app.interfaces.jobs.broker import broker
from app.interfaces.jobs.context import get_container

import structlog

log = structlog.get_logger(__name__)


@broker.task(task_name="lms.draft_translations")
async def draft_translations(
    course_id: str,
    lang: str,
    user_id: str,
    job_id: str,
    step_id: str | None = None,
) -> int:
    """Translate in batches with the model and store the drafts for review."""
    container = get_container()
    written: int = await container.lms_lesson_ai.draft_translations.execute(
        UUID(course_id), lang, UUID(step_id) if step_id else None, UUID(user_id)
    )
    log.info(
        "lms_translations_drafted",
        course_id=course_id,
        lang=lang,
        job_id=job_id,
        fields=written,
    )
    return written
