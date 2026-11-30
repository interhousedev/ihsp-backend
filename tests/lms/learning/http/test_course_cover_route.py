"""`GET /v1/lms/courses/{id}/cover`: a redirect for those who may see the course."""

from types import SimpleNamespace
from uuid import UUID, uuid4

from app.interfaces.http.dependencies import get_optional_actor
from app.interfaces.http.v1.lms_learning import ROUTERS
from app.modules.lms.application.learning.get_course_media import GetCourseMedia
from app.modules.lms.application.media_urls import MEDIA_MAX_AGE, media_urls
from app.modules.lms.infrastructure.learning.uow import SqlLearningUnitOfWork
from app.modules.lms.infrastructure.orm.course import Course
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from app.shared.wiring import ModuleDeps
from tests.conftest import HttpClientFactory
from tests.fakes.certificates.world import FakeFiles
from tests.lms.learning.builders import SeededCourse, add_staff, seed_course

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


@pytest.fixture
def files() -> FakeFiles:
    """In-memory file storage holding one cover."""
    return FakeFiles()


@pytest.fixture
def viewer() -> dict[str, Actor | None]:
    """The optional caller: `viewer["actor"] = teacher`; None is anonymous."""
    return {"actor": None}


@pytest.fixture
async def cover_client(
    http_client: HttpClientFactory,
    learning: LearningServices,
    deps: ModuleDeps,
    files: FakeFiles,
    viewer: dict[str, Actor | None],
) -> AsyncClient:
    """The learning routes with the cover use case over the fake files."""

    def uow() -> SqlLearningUnitOfWork:
        return SqlLearningUnitOfWork(
            deps.sessionmaker,
            deps.outbox_writer,
            deps.audit_writer,
            deps.outbox_committed_hook,
        )

    services = SimpleNamespace(
        **{name: getattr(learning, name) for name in learning.__dataclass_fields__}
    )
    services.get_course_media = GetCourseMedia(uow, files)  # type: ignore[arg-type]
    client: AsyncClient = await http_client(
        ROUTERS,
        {get_optional_actor: lambda: viewer["actor"]},
        lms=SimpleNamespace(learning=services),
    )
    return client


async def _with_cover(
    maker: async_sessionmaker[AsyncSession],
    files: FakeFiles,
    *,
    visibility: str = "public",
    cover: bool = True,
) -> tuple[SeededCourse, UUID | None]:
    course = await seed_course(maker, visibility=visibility)
    file_id = uuid4() if cover else None
    if file_id is not None:
        files.files[file_id] = None  # type: ignore[assignment]  # presign only
    async with maker() as session:
        await session.execute(
            update(Course)
            .where(Course.id == course.id)
            .values(cover_file_id=file_id, publish_state="published")
        )
        await session.commit()
    return course, file_id


async def test_public_cover_redirects_anyone(
    cover_client: AsyncClient,
    maker: async_sessionmaker[AsyncSession],
    files: FakeFiles,
) -> None:
    """A public published course: 302 to the presigned URL without a token."""
    course, file_id = await _with_cover(maker, files)
    response = await cover_client.get(f"/v1/lms/courses/{course.id}/cover")
    assert response.status_code == 302
    assert response.headers["location"] == f"https://storage.test/{file_id}?sig=abc"
    assert response.headers["cache-control"] == f"private, max-age={MEDIA_MAX_AGE}"


async def test_private_cover_needs_access_or_signature(
    cover_client: AsyncClient,
    maker: async_sessionmaker[AsyncSession],
    files: FakeFiles,
    viewer: dict[str, Actor | None],
    teacher: Actor,
    student: Actor,
) -> None:
    """Invite-only: 404 anonymously, 302 for staff or with the view's URL."""
    course, file_id = await _with_cover(maker, files, visibility="invite")
    path = f"/v1/lms/courses/{course.id}/cover"
    assert (await cover_client.get(path)).status_code == 404
    assert (await cover_client.get(f"{path}?s=forged")).status_code == 404

    viewer["actor"] = student
    assert (await cover_client.get(path)).status_code == 404

    await add_staff(maker, course, teacher.user_id)
    viewer["actor"] = teacher
    assert (await cover_client.get(path)).status_code == 302

    viewer["actor"] = None
    signed = media_urls().course(course.id, "cover", file_id)
    assert signed is not None and f"v={file_id}" in signed
    assert (await cover_client.get(signed)).status_code == 302


async def test_no_cover_is_404(
    cover_client: AsyncClient,
    maker: async_sessionmaker[AsyncSession],
    files: FakeFiles,
) -> None:
    """A course without a cover answers 404."""
    course, _ = await _with_cover(maker, files, cover=False)
    response = await cover_client.get(f"/v1/lms/courses/{course.id}/cover")
    assert response.status_code == 404
