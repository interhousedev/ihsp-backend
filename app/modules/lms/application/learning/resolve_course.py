"""Use case: turn a course id or slug of a URL into the course id."""

from uuid import UUID

from app.modules.lms.application.learning.get_course_page import find_course
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.domain.learning.errors import CourseNotFoundError


class ResolveCourseId:
    """Resolve the `{course_id}` of a learner route, which the web sends as a slug."""

    def __init__(self, uow_factory: UowFactory) -> None:
        """Store the unit of work factory."""
        self.uow_factory = uow_factory

    async def execute(self, ref: UUID | str) -> UUID:
        """Return the course id for an id or slug; the gate runs in the caller."""
        async with self.uow_factory() as uow:
            course = await find_course(uow, ref)
        if course is None:
            raise CourseNotFoundError(params={"course_id": str(ref)})
        return course.id
