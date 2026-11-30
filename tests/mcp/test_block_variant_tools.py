"""get/save/delete/review_block_variant over the LMS MCP server."""

import dataclasses
from typing import Any
from uuid import UUID

from app.modules.lms.application.authoring.block_variants import (
    BlockVariantsView,
    BlockVariantView,
    normalize_variant,
)
from app.modules.lms.domain.authoring.errors import BlockVariantNotFoundError
from app.modules.lms.domain.block_variants import parse_block
from app.modules.lms.domain.step_content import Block
from app.shared.actor import Actor
from tests.mcp.conftest import World
from tests.mcp.helpers import call, data_of, text_of

import pytest

COURSE = UUID(int=0xC0)
STEP = UUID(int=0x5E)
SCOPES = ("lms.courses.read", "lms.courses.write")
SOURCE: Block = parse_block(
    {
        "id": "quiz",
        "type": "test",
        "questions": [
            {
                "id": "q1",
                "type": "single",
                "prompt": "Which one?",
                "options": [
                    {"id": "a", "text": "Alpha", "correct": True},
                    {"id": "b", "text": "Beta"},
                ],
            }
        ],
    }
)


class FakeVariants:
    """The four block variant use cases over a dict, in the real view shapes."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        self.reviews: dict[tuple[str, str], str] = {}
        self.calls: list[str] = []
        outer = self

        class Get:
            async def execute(
                self, actor: Actor, course_id: UUID, step_id: UUID, lang: str
            ) -> BlockVariantsView:
                outer.calls.append("get")
                return BlockVariantsView(
                    step_id=step_id,
                    source_lang="en",
                    lang=lang,
                    blocks=[outer.view(SOURCE.id, lang)],
                )

        class Save:
            async def execute(
                self,
                actor: Actor,
                course_id: UUID,
                step_id: UUID,
                block_id: str,
                lang: str,
                block: dict[str, Any],
            ) -> BlockVariantView:
                outer.calls.append("save")
                variant = normalize_variant(SOURCE, block)
                outer.rows[(block_id, lang)] = variant.model_dump(mode="json")
                outer.reviews[(block_id, lang)] = "reviewed"
                return outer.view(block_id, lang)

        class Delete:
            async def execute(
                self,
                actor: Actor,
                course_id: UUID,
                step_id: UUID,
                block_id: str,
                lang: str,
            ) -> None:
                outer.calls.append("delete")
                if outer.rows.pop((block_id, lang), None) is None:
                    raise BlockVariantNotFoundError(params={"block_id": block_id})

        class Review:
            async def execute(
                self,
                actor: Actor,
                course_id: UUID,
                step_id: UUID,
                block_id: str,
                lang: str,
            ) -> BlockVariantView:
                outer.calls.append("review")
                if (block_id, lang) not in outer.rows:
                    raise BlockVariantNotFoundError(params={"block_id": block_id})
                outer.reviews[(block_id, lang)] = "reviewed"
                return outer.view(block_id, lang)

        self.get_block_variants = Get()
        self.save_block_variant = Save()
        self.delete_block_variant = Delete()
        self.review_block_variant = Review()

    def view(self, block_id: str, lang: str) -> BlockVariantView:
        row = self.rows.get((block_id, lang))
        return BlockVariantView(
            block_id=block_id,
            block_type=SOURCE.type,
            lang=lang,
            source=SOURCE.model_dump(mode="json"),
            block=row,
            status="current" if row else "missing",
            review="reviewed" if (block_id, lang) in self.reviews else None,
            origin="human" if row else None,
        )


@pytest.fixture
def variants(world: World) -> FakeVariants:
    fake = FakeVariants()
    original = world.deps

    def deps(**kwargs: Any) -> Any:
        return dataclasses.replace(original(**kwargs), lms_translations=fake)

    world.deps = deps  # type: ignore[method-assign]
    return fake


def _russian() -> dict[str, Any]:
    return {
        "type": "test",
        "questions": [
            {
                "id": "q1",
                "type": "single",
                "prompt": "Какой?",
                "options": [
                    {"id": "a", "text": "Альфа"},
                    {"id": "b", "text": "Бета", "correct": True},
                ],
            }
        ],
    }


async def test_save_twice_get_review_delete(
    world: World, variants: FakeVariants
) -> None:
    token, _ = world.connector_token("lms", *SCOPES)
    ids = {"course_id": str(COURSE), "step_id": str(STEP)}
    async with world.session("lms", token) as session:
        for _ in range(2):
            saved = await call(
                session,
                "save_block_variant",
                **ids,
                block_id="quiz",
                lang="ru",
                block=_russian(),
            )
            assert not saved.isError, text_of(saved)
        got = data_of(await call(session, "get_block_variants", **ids, lang="ru"))
        reviewed = data_of(
            await call(
                session, "review_block_variant", **ids, block_id="quiz", lang="ru"
            )
        )
        deleted = data_of(
            await call(
                session, "delete_block_variant", **ids, block_id="quiz", lang="ru"
            )
        )
        again = await call(
            session, "delete_block_variant", **ids, block_id="quiz", lang="ru"
        )

    assert len(variants.rows) == 0 and variants.calls.count("save") == 2
    block = got["blocks"][0]
    assert block["status"] == "current"
    question = block["block"]["questions"][0]
    assert question["prompt"] == "Какой?"
    # The answer key stays the source's.
    assert [o["correct"] for o in question["options"]] == [True, False]
    assert reviewed["review"] == "reviewed"
    assert deleted == {"deleted": True, "block_id": "quiz", "lang": "ru"}
    assert again.isError


async def test_a_mismatched_variant_is_an_error(
    world: World, variants: FakeVariants
) -> None:
    token, _ = world.connector_token("lms", *SCOPES)
    async with world.session("lms", token) as session:
        result = await call(
            session,
            "save_block_variant",
            course_id=str(COURSE),
            step_id=str(STEP),
            block_id="quiz",
            lang="ru",
            block={"type": "text", "html": "x"},
        )

    assert result.isError
    assert variants.rows == {}


async def test_write_tools_need_the_write_scope(
    world: World, variants: FakeVariants
) -> None:
    token, _ = world.connector_token("lms", "lms.courses.read")
    async with world.session("lms", token) as session:
        result = await call(
            session,
            "save_block_variant",
            course_id=str(COURSE),
            step_id=str(STEP),
            block_id="quiz",
            lang="ru",
            block=_russian(),
        )

    assert result.isError
    assert "save" not in variants.calls
