"""Use case: where the cover or banner of a course can be downloaded now."""

from uuid import UUID

from app.modules.lms.application.learning.step_context import staff_access
from app.modules.lms.application.learning.types import UowFactory
from app.modules.lms.application.media_urls import (
    MEDIA_URL_SECONDS,
    CourseMedia,
    media_urls,
)
from app.modules.lms.domain.learning.errors import CourseNotFoundError
from app.modules.lms.domain.learning.landing import landing_visible, publicly_viewable
from app.shared.actor import Actor
from app.shared.base_error import BaseError
from app.shared.contracts.files import FilesApi


class GetCourseMedia:
    """Presign the current cover or banner for someone who may see the course.

    Anyone may load the images of a publicly viewable course; otherwise the URL
    signature (issued by a view that already checked access) or a signed-in
    viewer who may open the landing page is needed. Everything else is a 404.
    """

    def __init__(self, uow_factory: UowFactory, files: FilesApi | None) -> None:
        """Store collaborators."""
        self.uow_factory = uow_factory
        self.files = files

    async def execute(
        self,
        actor: Actor | None,
        course_id: UUID,
        kind: CourseMedia,
        signature: str | None = None,
    ) -> str:
        """Return a presigned URL of the image, or raise `CourseNotFoundError`."""
        missing = CourseNotFoundError(params={"course_id": str(course_id)})
        async with self.uow_factory() as uow:
            course = await uow.courses.get(course_id)
            if course is None:
                raise missing
            file_id = course.cover_file_id if kind == "cover" else course.banner_file_id
            if file_id is None:
                raise missing
            allowed = publicly_viewable(course) or media_urls().valid(
                kind, course_id, file_id, signature
            )
            if not allowed and actor is not None:
                enrolled = await uow.enrollments.get(course_id, actor.user_id)
                staff = await staff_access(uow, actor, course_id)
                allowed = landing_visible(
                    course,
                    enrolled=enrolled is not None,
                    is_staff=staff.is_staff,
                    previewing=False,
                )
        if not allowed or self.files is None:
            raise missing
        try:
            return await self.files.download_url(
                file_id, inline=True, ttl_seconds=MEDIA_URL_SECONDS
            )
        except BaseError as exc:
            raise missing from exc
