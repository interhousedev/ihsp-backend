"""LMS Course tool `add_question_blocks_from_bank`.

Wraps the use case of POST /v1/lms/courses/{course_id}/steps/{step_id}/blocks:
from-questions: generated or bank questions become one test block of the step.
"""

from typing import Annotated, Any
from uuid import UUID

from app.interfaces.mcp.call_log import LogSpec
from app.interfaces.mcp.constants import WRITE_LIMIT
from app.interfaces.mcp.guard import current_actor
from app.interfaces.mcp.lms.course_scope import ensure_course
from app.interfaces.mcp.lms.durable_once import AuthoringKey, durable_once
from app.interfaces.mcp.lms.tools.upload_asset import authoring_services
from app.interfaces.mcp.toolkit import ToolKit
from app.shared.actor import Role
from app.shared.contracts.teacher_ai import QuestionItem
from app.shared.lms_scopes import MODULES_WRITE

from pydantic import BaseModel, Field

SCOPE = MODULES_WRITE
# The roles of the HTTP route.
AUTHOR_ROLES = (
    Role.TEACHER,
    Role.ADMIN,
    Role.LMS_ADMIN,
    Role.LMS_CREATOR,
    Role.LMS_PARTNER,
    Role.SU,
)


class BankQuestion(BaseModel):
    """One question of the bank or a generated set."""

    question: str = Field(min_length=1, description="The question text.")
    answer: str = Field(min_length=1, description="The correct answer.")
    options: list[str] = Field(
        default_factory=list,
        description="Answer options for a choice question; empty: a typed answer.",
    )
    explanation: str | None = Field(default=None, description="Shown after answering.")


def register(kit: ToolKit) -> None:
    """Register `add_question_blocks_from_bank`."""

    @kit.tool(
        SCOPE,
        read_only=False,
        idempotent=False,
        limit=WRITE_LIMIT,
        log=LogSpec(keep=("course_id", "step_id", "position")),
    )
    async def add_question_blocks_from_bank(
        course_id: Annotated[UUID, Field(description="Course id from list_courses.")],
        step_id: Annotated[UUID, Field(description="Step id from get_course.")],
        questions: Annotated[
            list[BankQuestion], Field(min_length=1, description="The questions.")
        ],
        position: Annotated[
            int | None,
            Field(ge=0, description="Index to insert at; omit to append."),
        ] = None,
        idempotency_key: AuthoringKey = None,
    ) -> dict[str, Any]:
        """Turn questions into ONE test block of a step draft, as the web editor does.

        Questions with options become choice questions, the others typed answers.
        Nothing is published. With `idempotency_key` a repeat adds nothing new.
        """
        actor = current_actor()
        items = [
            QuestionItem(q.question, q.answer, tuple(q.options), q.explanation)
            for q in questions
        ]

        async def authorize() -> None:
            actor.require(*AUTHOR_ROLES)
            await ensure_course(kit, actor, course_id)
            await kit.deps.lms_ops.settings(actor, course_id)  # needs edit access

        async def run() -> dict[str, Any]:
            block: dict[str, Any] = await authoring_services(
                kit
            ).question_blocks.add_blocks_from_questions(
                actor, course_id, step_id, items, position
            )
            return block

        arguments = {
            "course_id": course_id,
            "step_id": step_id,
            "questions": [q.model_dump() for q in questions],
            "position": position,
        }
        return await durable_once(
            kit,
            actor,
            "add_question_blocks_from_bank",
            idempotency_key,
            step_id,
            arguments,
            run,
            authorize=authorize,
        )
