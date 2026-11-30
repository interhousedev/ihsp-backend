"""Learner drafts of code blocks: private, per block, only for enrolled students."""

from typing import Any

from app.modules.lms.application.learning.code_drafts import (
    LearningCodeDraftView,
    LearningCodeFilesView,
)
from app.modules.lms.domain.learning.errors import BlockNotFoundError, NotEnrolledError
from app.modules.lms.domain.step_content import CodeBlock, HtmlBlock
from app.modules.lms.wiring_learning import LearningServices
from app.shared.actor import Actor
from tests.lms.learning.builders import SeededCourse, content, seed_course

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


async def _course(maker: async_sessionmaker[AsyncSession]) -> SeededCourse:
    code: Any = CodeBlock(id="c", starter="print(1)")
    web: Any = CodeBlock(id="w", runtime="web")
    html: Any = HtmlBlock(id="h")
    return await seed_course(maker, steps=[("s", content("Code", code, web, html))])


async def test_draft_is_saved_replaced_and_private(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    student: Actor,
    other_student: Actor,
) -> None:
    course = await _course(maker)
    step_id = course.step("s").step_id
    drafts = learning.code_drafts
    with pytest.raises(NotEnrolledError):
        await drafts.get(student, step_id, "c")
    await learning.enroll_in_course.execute(student, course.id)
    await learning.enroll_in_course.execute(other_student, course.id)

    assert await drafts.get(student, step_id, "c") is None
    await drafts.save(
        student, step_id, "c", LearningCodeDraftView(source="a", stdin="1")
    )
    await drafts.save(
        student, step_id, "c", LearningCodeDraftView(source="b", stdin="2")
    )
    files = LearningCodeFilesView(html="<p>", css="p{}", js="1")
    await drafts.save(
        student, step_id, "w", LearningCodeDraftView(source="", files=files)
    )

    assert await drafts.get(student, step_id, "c") == LearningCodeDraftView(
        source="b", stdin="2"
    )
    web = await drafts.get(student, step_id, "w")
    assert web is not None and web.files == files
    assert await drafts.get(other_student, step_id, "c") is None
    with pytest.raises(BlockNotFoundError):
        await drafts.get(student, step_id, "h")
    with pytest.raises(BlockNotFoundError):
        await drafts.save(student, step_id, "missing", LearningCodeDraftView())


async def test_draft_routes(
    maker: async_sessionmaker[AsyncSession],
    learning: LearningServices,
    client: AsyncClient,
    caller: dict[str, Actor],
    student: Actor,
) -> None:
    course = await _course(maker)
    step_id = course.step("s").step_id
    url = f"/v1/lms/learning/steps/{step_id}/blocks/c/draft"
    caller["actor"] = student

    assert (await client.get(url)).status_code == 403
    await learning.enroll_in_course.execute(student, course.id)
    empty = await client.get(url)
    assert empty.status_code == 200
    assert empty.json() == {
        "source": "",
        "stdin": "",
        "files": None,
        "runtime": None,
        "sources": {},
    }
    assert "no-store" in empty.headers["cache-control"]

    body = {
        "source": "print(2)",
        "stdin": "x",
        "files": None,
        "runtime": None,
        "sources": {},
    }
    saved = await client.put(url, json=body)
    assert saved.status_code == 200 and saved.json() == body
    assert (await client.get(url)).json() == body
    too_big = await client.put(url, json={"source": "x" * 100_001, "stdin": ""})
    assert too_big.status_code == 422
    missing = f"/v1/lms/learning/steps/{step_id}/blocks/h/draft"
    assert (await client.get(missing)).status_code == 404
