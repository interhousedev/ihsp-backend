"""Images uploaded into a text block reach the learner as short presigned URLs."""

from types import SimpleNamespace
from uuid import UUID, uuid4

from app.modules.lms.application.authoring.draft_writer import StepDraftWriter
from app.modules.lms.application.html_images import IMAGE_URL_SECONDS
from app.modules.lms.application.learning.views import LearningTextBlockView
from app.modules.lms.domain.authoring.errors import ContentInvalidError
from app.modules.lms.infrastructure.orm.step_revision import StepRevision
from app.modules.lms.wiring_learning import LearningServices, build_learning
from app.shared.actor import Actor
from app.shared.contracts.files import FilePurpose, FileRef, FileScope
from app.shared.wiring import ModuleDeps
from tests.lms.learning.builders import content, seed_course, text_block
from tests.lms.learning.fakes.identity import FakeIdentityDirectory
from tests.lms.learning.fakes.preview_revisions import FakePreviewRevisions

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

AUTHOR = uuid4()
STRANGER = uuid4()
OWN_IMAGE = uuid4()
FOREIGN_IMAGE = uuid4()
MISSING_IMAGE = uuid4()


def _ref(file_id: UUID, owner_id: UUID) -> FileRef:
    return FileRef(
        id=file_id,
        owner_id=owner_id,
        scope=FileScope.STAFF,
        purpose=FilePurpose.LINK,
        name="picture.png",
        content_type="image/png",
        byte_size=10,
        status="ready",
        text_bytes=None,
    )


class _Files:
    """Knows two images: one uploaded by the course author, one by a stranger."""

    def __init__(self) -> None:
        self.refs = {
            OWN_IMAGE: _ref(OWN_IMAGE, AUTHOR),
            FOREIGN_IMAGE: _ref(FOREIGN_IMAGE, STRANGER),
        }
        self.signed: list[tuple[UUID, bool | None, int | None]] = []

    async def get_many(self, file_ids: list[UUID]) -> dict[UUID, FileRef]:
        return {i: self.refs[i] for i in file_ids if i in self.refs}

    async def download_url(
        self,
        file_id: UUID,
        *,
        inline: bool | None = None,
        ttl_seconds: int | None = None,
    ) -> str:
        self.signed.append((file_id, inline, ttl_seconds))
        return f"https://s3.test/{file_id}?X-Amz-Expires={ttl_seconds}&a=1"


@pytest.fixture
def files() -> _Files:
    return _Files()


@pytest.fixture
def learning(
    deps: ModuleDeps,
    identity: FakeIdentityDirectory,
    previews: FakePreviewRevisions,
    files: _Files,
) -> LearningServices:
    return build_learning(
        deps,
        identity=identity,
        preview_revisions=previews,
        files=files,  # type: ignore[arg-type]
    )


async def _record(
    maker: async_sessionmaker[AsyncSession], revision_id: UUID, *ids: UUID
) -> None:
    """Set the revision's file_ids, as publishing does after the save check."""
    async with maker() as session:
        await session.execute(
            update(StepRevision)
            .where(StepRevision.id == revision_id)
            .values(file_ids=list(ids))
        )
        await session.commit()


HTML = (
    f'<p>Look:</p><p><img src="/files/{OWN_IMAGE}" alt="own">'
    f'<img src="/files/{FOREIGN_IMAGE}" alt="foreign">'
    f'<img src="/v1/files/{MISSING_IMAGE}" alt="missing">'
    '<img src="https://example.org/x.png" alt="web"></p>'
)


async def test_step_view_signs_course_images_and_drops_foreign_ones(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
    files: _Files,
) -> None:
    """Recorded upload: presigned inline URL; unrecorded or unknown file: removed."""
    course = await seed_course(
        maker, steps=[("t", content("Text", text_block(html=HTML)))]
    )
    await _record(maker, course.step("t").revision_id, OWN_IMAGE, MISSING_IMAGE)
    await learning.enroll_in_course.execute(student, course.id)

    view = await learning.get_step_view.execute(
        student, course.id, course.step("t").step_id
    )

    block = view.blocks[0]
    assert isinstance(block, LearningTextBlockView)
    assert (
        f'src="https://s3.test/{OWN_IMAGE}?X-Amz-Expires={IMAGE_URL_SECONDS}'
        '&amp;a=1"' in block.html
    )
    assert str(FOREIGN_IMAGE) not in block.html
    assert str(MISSING_IMAGE) not in block.html
    assert "/files/" not in block.html
    assert 'src="https://example.org/x.png"' in block.html
    assert files.signed == [(OWN_IMAGE, True, IMAGE_URL_SECONDS)]


async def test_signed_urls_are_not_cached_into_the_render(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
    files: _Files,
) -> None:
    """Each view signs again: the cached render keeps the stable `/files/` form."""
    course = await seed_course(
        maker, steps=[("t", content("Text", text_block(html=HTML)))]
    )
    await _record(maker, course.step("t").revision_id, OWN_IMAGE, MISSING_IMAGE)
    await learning.enroll_in_course.execute(student, course.id)
    step_id = course.step("t").step_id

    await learning.get_step_view.execute(student, course.id, step_id)
    await learning.get_step_view.execute(student, course.id, step_id)

    assert files.signed == [(OWN_IMAGE, True, IMAGE_URL_SECONDS)] * 2


async def test_saving_refuses_an_image_of_someone_outside_the_course(
    files: _Files,
) -> None:
    """The save gate: only images of allowed owners get into file_ids."""
    writer = StepDraftWriter(files)  # type: ignore[arg-type]

    async def staff(owner_id: UUID) -> bool:
        return owner_id == AUTHOR

    await writer.require_image_owners({OWN_IMAGE}, staff)
    with pytest.raises(ContentInvalidError):
        await writer.require_image_owners({OWN_IMAGE, FOREIGN_IMAGE}, staff)


async def test_saving_refuses_a_recorded_link_turned_into_a_foreign_image(
    files: _Files,
) -> None:
    """A file id recorded as a link is not a vetted image: it is checked again."""
    writer = StepDraftWriter(files)  # type: ignore[arg-type]
    link = f'<p><a href="/files/{FOREIGN_IMAGE}">notes</a></p>'
    image = f'<p><img src="/files/{FOREIGN_IMAGE}" alt="x"></p>'
    step = SimpleNamespace(
        id=uuid4(),
        course_id=uuid4(),
        draft=content("Step", text_block(html=link)).model_dump(mode="json"),
        file_ids=[FOREIGN_IMAGE],
    )

    class _Staff:
        async def get(self, course_id: UUID, user_id: UUID) -> object | None:
            return object() if user_id == AUTHOR else None

    class _Revisions:
        async def known_ids(self, step_id: UUID) -> set[str]:
            return set()

    uow = SimpleNamespace(staff=_Staff(), revisions=_Revisions())
    with pytest.raises(ContentInvalidError):
        await writer.prepare(
            uow,
            step,  # type: ignore[arg-type]
            content("Step", text_block(html=image)),
        )
